"""Bind probe-input projection and seed arithmetic to estimator identity (#1507).

Start at the production probe-data builder, follow tuner-local imports and the
seed-plan/derivation owners, then require every direct first-party dependency
of those modules to be hashed or explicitly excluded. Also derive input-builder,
shape and segmentation-helper roots from the wrapper's actual called functions;
follow their same-directory helpers and direct first-party imports.
External interface owners
(task-data transport, composition, evaluation binding and schemas) are one-hop
leaves. This is not a claim of complete estimator/transitive import coverage.
Unlike supervision's #1502 guard, seed derivation itself computes our probe's
sample selection, so core.seeding is traversed here.
"""

from __future__ import annotations

import ast
import inspect
from collections.abc import Mapping
from pathlib import Path

import pytest

from agent.skills.evaluate_vram_skill import wrapper
from core import preflight_estimation as providers
from nodes.ml_hyperparameter_tune_agent.probe_data import build_attempt_task_probe_data

SRC_ROOT = Path(providers.__file__).resolve().parents[1]
PROJECTION_SOURCE = inspect.getsourcefile(build_attempt_task_probe_data)
assert PROJECTION_SOURCE is not None
PROJECTION_ROOT = Path(PROJECTION_SOURCE).resolve()
SEED_OWNERS = {SRC_ROOT / "core/training_seeds.py", SRC_ROOT / "core/seeding.py"}
UNHASHED_IMPORTS = {
    # TrainingSeedPlan's sampling arithmetic does not publish seed records.
    "core/durable_io.py": "write-once seed-record publication, outside probe projection",
    "execute_tools/dataset_config.py": "TYPE_CHECKING annotation for training-time estimator",
    "execute_tools/workload_resolvers.py": "_total_train_steps, not segmentation resolution",
}


def _module_file(dotted: str) -> Path | None:
    stem = SRC_ROOT.joinpath(*dotted.split("."))
    for candidate in (stem.with_suffix(".py"), stem / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _imported_files(path: Path) -> set[Path]:
    package = path.relative_to(SRC_ROOT).parent.parts
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else ()
            module = ".".join((*base, *([node.module] if node.module else [])))
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return {file for name in names if (file := _module_file(name)) is not None}


def _input_preparation_roots() -> set[Path]:
    """Derive helper owners from the names actually called by the wrapper."""
    tree = ast.parse(Path(wrapper.__file__).read_text(encoding="utf-8"))
    calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    roots: set[Path] = set()
    for name in ("build_model_input", "realize_shape", "resolve_optional_segmentation_size"):
        assert name in calls, f"probe wrapper no longer calls {name}; review coverage roots"
        source = inspect.getsourcefile(getattr(wrapper, name))
        assert source is not None
        roots.add(Path(source).resolve())
    return roots


def _check_segmentation_exclusions() -> None:
    """An excluded training-time dependency must not enter the selected API."""
    resolver = wrapper.resolve_optional_segmentation_size
    source = inspect.getsourcefile(resolver)
    assert source is not None
    tree = ast.parse(Path(source).read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    excluded_names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module in {"execute_tools.dataset_config", "execute_tools.workload_resolvers"}
        for alias in node.names
    }
    seen: set[str] = set()
    pending = [resolver.__name__]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        function = functions[name]
        names = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
        used = names & excluded_names
        assert not used, f"segmentation resolution now uses excluded dependencies: {sorted(used)}"
        pending.extend(names & functions.keys())


def _projection_dependencies() -> set[str]:
    walked: set[Path] = set()
    dependencies: set[Path] = set()
    input_roots = _input_preparation_roots()
    pending = [PROJECTION_ROOT, *input_roots]
    while pending:
        path = pending.pop()
        if path in walked:
            continue
        walked.add(path)
        imports = _imported_files(path)
        dependencies.update(imports)
        pending.extend(
            imported
            for imported in imports
            if imported.is_relative_to(PROJECTION_ROOT.parent)
            or imported in SEED_OWNERS
            or any(imported.parent == root.parent for root in input_roots)
        )
    return {path.relative_to(SRC_ROOT).as_posix() for path in walked | dependencies}


def _hashed_files(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    captured: list[Mapping[str, bytes]] = []
    real = providers.source_fingerprint

    def recording(sources: Mapping[str, bytes]) -> str:
        captured.append(sources)
        return real(sources)

    monkeypatch.setattr(providers, "source_fingerprint", recording)
    providers.estimation_assembly_digest()
    (sources,) = captured
    return set(sources)


def test_estimation_identity_covers_probe_projection_imports(monkeypatch):
    """Removing a real dependency or extracting an unhashed helper must fail."""
    _check_segmentation_exclusions()
    dependencies = _projection_dependencies()
    assert "core/seeding.py" in dependencies
    stale = set(UNHASHED_IMPORTS) - dependencies
    assert not stale, f"probe projection exclusions no longer imported: {sorted(stale)}"
    missing = dependencies - set(UNHASHED_IMPORTS) - _hashed_files(monkeypatch)
    assert not missing, f"estimation_assembly_digest does not hash {sorted(missing)}"
