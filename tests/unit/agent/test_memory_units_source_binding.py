"""The binary-unit presentation owner must stay bound in each consuming identity."""

import inspect
import shutil
from pathlib import Path

import pytest
import yaml

from agent import planner_strategy, prompt_rendering
from agent.prompt_rendering import PromptProfileIntegrityError, bind_prompt_profile
from core import memory_units, preflight_estimation
from core.run_invariants import (
    RunInvariants,
    RunInvariantsViolation,
    validate_run_invariants,
    write_run_invariants,
)
from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
from tests.helpers.tuner_prompt_fixtures import reflector_args, reflector_kwargs
from tests.unit.agent.test_reflector_source_binding import _capture, _profile
from workflows import task_composition

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.usefixtures("synthetic_dataset_profile")


def _change_shared_owner(monkeypatch):
    owner = Path(memory_units.__file__).resolve()
    original = Path.read_bytes

    def changed(path):
        data = original(path)
        return (
            data + b"\n# Changed shared binary-unit presentation\n"
            if path.resolve() == owner
            else data
        )

    monkeypatch.setattr(Path, "read_bytes", changed)


@pytest.mark.parametrize(
    ("module", "digest", "source_root"),
    [
        (prompt_rendering, prompt_rendering.rendering_assembly_digest, ROOT / "src"),
        (preflight_estimation, preflight_estimation.estimation_assembly_digest, ROOT / "src"),
        (
            planner_strategy,
            lambda: planner_strategy.resolve_planner_strategy("native-timing-v1"),
            ROOT / "src/agent",
        ),
    ],
    ids=["rendering", "estimation", "planner"],
)
def test_actual_format_definition_owner_is_in_each_source_payload(
    monkeypatch, module, digest, source_root
):
    captured = []
    original = module.source_fingerprint

    def capture(sources):
        captured.append(sources)
        return original(sources)

    monkeypatch.setattr(module, "source_fingerprint", capture)
    digest()
    owner = inspect.getsourcefile(inspect.unwrap(memory_units.format_gib))
    assert owner is not None
    path = Path(owner).resolve()
    hashed = {
        (source_root / label).resolve(): body
        for sources in captured
        for label, body in sources.items()
    }
    assert path in hashed
    assert hashed[path] == path.read_bytes()


def test_shared_owner_drift_refuses_profile_and_composed_lock_without_rewriting_archive(
    tmp_path, monkeypatch
):
    """Removing the new unit owner binding lets changed presentation reuse old qualification."""
    profile = _profile(tmp_path)
    identity = profile.identity()
    native = _capture()
    target = tmp_path / "task"
    shutil.copytree(ROOT / "tests/fixtures/step10_p1/fourth_task", target)
    manifest = target / "composition.yaml"
    declaration = yaml.safe_load(manifest.read_text())
    declaration["prompt_renderer"] = profile.name
    manifest.write_text(yaml.safe_dump(declaration))
    monkeypatch.setattr(task_composition, "resolve_prompt_profile", lambda _: profile)
    old = task_composition.compose_run_task_bindings(str(manifest))
    with task_composition.bind_run_task_composition(old, physical_data_root=str(tmp_path)):
        assert _capture() == native
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    invariants = RunInvariants(
        resolved_data_scope=[0],
        health_gate_enabled=False,
        health_config_sha256=None,
        task_composition_fingerprint=old.semantic_fingerprint,
    )
    lock = Path(write_run_invariants(str(workspace), invariants))
    archived = lock.read_bytes()
    with bind_prompt_profile(profile, expected=identity):
        _change_shared_owner(monkeypatch)
        blocked = BoundaryRecorderBridge()
        with pytest.raises(PromptProfileIntegrityError, match="source changed"):
            blocked.reflect(*reflector_args(), **reflector_kwargs())
        assert blocked.captures == []
    with pytest.raises(PromptProfileIntegrityError, match="changed after composition"):
        with task_composition.bind_run_task_composition(old, physical_data_root=str(tmp_path)):
            pytest.fail("old qualification must not admit a changed shared owner")
    current = task_composition.compose_run_task_bindings(str(manifest))
    assert current.semantic_fingerprint != old.semantic_fingerprint
    with pytest.raises(RunInvariantsViolation, match="task_composition_fingerprint"):
        validate_run_invariants(
            str(workspace),
            invariants.model_copy(
                update={"task_composition_fingerprint": current.semantic_fingerprint}
            ),
        )
    assert lock.read_bytes() == archived
    with task_composition.bind_run_task_composition(current, physical_data_root=str(tmp_path)):
        assert _capture() == native
