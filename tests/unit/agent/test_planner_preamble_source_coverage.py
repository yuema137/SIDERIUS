"""Bind the planner's appended constraint/evaluation rendering sources (#1220).

Derive the root from the appender actually called by LLMBridge.plan. Follow
imports within prompt_templates and require their direct first-party imports
as one-hop leaves in the actual planner assembly payload. Leaf dependencies
are not recursively followed: upstream task/schema/timing-fact production and
other planner rendering paths are outside this bounded guard.
"""

from __future__ import annotations

import ast
import inspect
from collections.abc import Mapping
from pathlib import Path
from textwrap import dedent

import pytest

from agent import llm_bridge, planner_strategy

AGENT_ROOT = Path(planner_strategy.__file__).resolve().parent
SRC_ROOT = AGENT_ROOT.parent
TEMPLATES = AGENT_ROOT / "prompt_templates"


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


def _preamble_dependencies() -> set[Path]:
    plan = ast.parse(dedent(inspect.getsource(llm_bridge.LLMBridge.plan)))
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "append_constraint_disclosure"
        for node in ast.walk(plan)
    ), "planner appender changed; review the source coverage root"
    source = inspect.getsourcefile(llm_bridge.append_constraint_disclosure)
    assert source is not None
    pending = [Path(source).resolve()]
    walked: set[Path] = set()
    dependencies: set[Path] = set()
    while pending:
        path = pending.pop()
        if path in walked:
            continue
        walked.add(path)
        imports = _imported_files(path)
        dependencies.update(imports)
        pending.extend(imported for imported in imports if imported.is_relative_to(TEMPLATES))
    return walked | dependencies


def test_planner_assembly_covers_appended_preamble_sources(monkeypatch: pytest.MonkeyPatch):
    """A removed member or unhashed template-helper extraction must fail."""
    captured: list[Mapping[str, bytes]] = []
    real = planner_strategy.source_fingerprint

    def recording(sources: Mapping[str, bytes]) -> str:
        captured.append(sources)
        return real(sources)

    monkeypatch.setattr(planner_strategy, "source_fingerprint", recording)
    planner_strategy.resolve_planner_strategy("native-timing-v1")
    _, assembly = captured
    assert "planner_strategy.py" in assembly
    hashed = {(AGENT_ROOT / label).resolve() for label in assembly}
    missing = _preamble_dependencies() - hashed
    assert not missing, (
        f"planner assembly does not hash {sorted(str(p.relative_to(SRC_ROOT)) for p in missing)}"
    )
