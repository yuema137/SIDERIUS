"""Relocating canonical authority must not leave only its UTF-8 wrapper hashed."""

import inspect
import shutil
from pathlib import Path

import pytest
import yaml

from agent import prompt_rendering
from agent.prompt_rendering import PromptProfileIntegrityError, bind_prompt_profile
from core import canonical_json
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
    owner = Path(canonical_json.__file__).resolve()
    original = Path.read_bytes

    def changed(path):
        data = original(path)
        return (
            data + b"\n# Changed shared canonical mechanism\n" if path.resolve() == owner else data
        )

    monkeypatch.setattr(Path, "read_bytes", changed)


def test_rendering_source_payload_contains_the_shared_canonical_owner(monkeypatch):
    captured = []
    original = prompt_rendering.source_fingerprint

    def capture(sources):
        captured.append(sources)
        return original(sources)

    monkeypatch.setattr(prompt_rendering, "source_fingerprint", capture)
    prompt_rendering.rendering_assembly_digest()
    (sources,) = captured
    assert "core/canonical_json.py" in sources
    assert sources["core/canonical_json.py"] == Path(canonical_json.__file__).read_bytes()
    # Re-exports must not move any public mechanism root outside the binding.
    # This is deliberately three roots, not a recursive dependency graph.
    hashed = {(ROOT / "src" / label).resolve() for label in sources}
    for function in (
        canonical_json.canonical_json_bytes,
        canonical_json.canonical_sha256,
        canonical_json.replay_json_bytes,
    ):
        owner = inspect.getsourcefile(inspect.unwrap(function))
        assert owner is not None
        assert Path(owner).resolve() in hashed


def test_shared_owner_drift_refuses_profile_and_composed_lock_without_rewriting_archive(
    tmp_path, monkeypatch
):
    """Removing the new owner binding lets changed semantics reuse old qualification."""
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
