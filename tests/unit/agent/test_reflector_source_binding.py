"""Native reflector owners belong to the bounded rendering identity closure."""

from __future__ import annotations

import ast
import importlib
import inspect
import shutil
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from textwrap import dedent

import pytest
import yaml

from agent import llm_bridge, prompt_rendering
from agent.prompt_rendering import (
    PromptProfileIntegrityError,
    PromptRenderingProfile,
    bind_prompt_profile,
)
from core.run_invariants import (
    RunInvariants,
    RunInvariantsViolation,
    validate_run_invariants,
    write_run_invariants,
)
from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
from tests.helpers.tuner_prompt_fixtures import reflector_args, reflector_kwargs
from workflows import task_composition

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
NATIVE = frozenset(
    {
        "tuner.training_dynamics",
        "tuner.execution_provenance",
        "evaluation.spec",
        "constraints.disclosure",
    }
)
pytestmark = pytest.mark.usefixtures("synthetic_dataset_profile")


def _selected_native_sources() -> set[Path]:
    """Guard only the actual SYSTEM import and plain USER callback, not a graph."""
    reflect = llm_bridge.LLMBridge.reflect
    tree = ast.parse(dedent(inspect.getsource(reflect)))
    assignments = {
        target.id: node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    used = {
        node.id for node in ast.walk(assignments["system_prompt"]) if isinstance(node, ast.Name)
    }
    assert "REFLECTOR_PROMPT" in used, "Review the native reflector SYSTEM root"
    module_tree = ast.parse(inspect.getsource(llm_bridge))
    imports = [
        (node.module, alias.name)
        for node in module_tree.body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if (alias.asname or alias.name) == "REFLECTOR_PROMPT"
    ]
    ((module_name, symbol),) = imports
    assert module_name is not None
    module = importlib.import_module(module_name)
    owner = Path(inspect.getfile(module)).resolve()
    owner_tree = ast.parse(owner.read_text())
    assert any(
        isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == symbol for target in node.targets)
        for node in owner_tree.body
    ), "Review re-exported reflector SYSTEM ownership"
    call = assignments["user_prompt"]
    assert isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
    assert call.func.id == "get_reflector_user_prompt", "Review the native reflector USER root"
    callback = reflect.__globals__[call.func.id]
    callback_source = inspect.getsourcefile(inspect.unwrap(callback))
    assert callback_source is not None
    return {owner, Path(callback_source).resolve()}


def test_rendering_assembly_covers_actual_reflector_system_and_user_owners(monkeypatch):
    captured: list[Mapping[str, bytes]] = []
    original = prompt_rendering.source_fingerprint

    def recording(sources):
        captured.append(sources)
        return original(sources)

    monkeypatch.setattr(prompt_rendering, "source_fingerprint", recording)
    prompt_rendering.rendering_assembly_digest()
    (sources,) = captured
    hashed = {(SRC / label).resolve() for label in sources}
    assert _selected_native_sources() <= hashed


def _profile(tmp_path: Path) -> PromptRenderingProfile:
    source = tmp_path / "compatibility-provider.txt"
    source.write_text("Synthetic native reflector compatibility fixture v1\n")
    return PromptRenderingProfile("reflector-native-v1", "1", {}, NATIVE, {"provider": source})


def _capture():
    bridge = BoundaryRecorderBridge()
    bridge.reflect(*reflector_args(), **reflector_kwargs())
    assert len(bridge.captures) == 1
    return bridge.captures


def _changed_native_source(monkeypatch):
    owner = Path(llm_bridge.__file__).parent / "prompts.py"
    original = Path.read_bytes

    def changed(path):
        data = original(path)
        return data + b"\n# Changed native reflector text owner\n" if path == owner else data

    monkeypatch.setattr(Path, "read_bytes", changed)


def test_compatible_profile_qualifies_actual_reflect_and_rejects_native_source_drift(
    tmp_path, monkeypatch
):
    profile = _profile(tmp_path)
    old = profile.identity()
    native = _capture()
    with bind_prompt_profile(profile, expected=old):
        assert _capture() == native  # Full SYSTEM and USER, not appendix-only binding.
        _changed_native_source(monkeypatch)
        current = profile.identity()
        assert current.content_sha256 == old.content_sha256
        assert current.assembly_sha256 != old.assembly_sha256
        blocked = BoundaryRecorderBridge()
        with pytest.raises(PromptProfileIntegrityError, match="source changed"):
            blocked.reflect(*reflector_args(), **reflector_kwargs())
        assert blocked.captures == []
    with pytest.raises(PromptProfileIntegrityError, match="changed after composition"):
        with bind_prompt_profile(profile, expected=old):
            pytest.fail("changed native source must not reuse qualification")


def test_appendix_only_binding_is_not_reflector_qualification(tmp_path):
    profile = replace(_profile(tmp_path), native_boundaries=frozenset({"native_training.appendix"}))
    with (
        bind_prompt_profile(profile),
        pytest.raises(PromptProfileIntegrityError, match="does not declare"),
    ):
        _capture()


def test_profile_composed_lock_refuses_native_owner_change_without_rewriting_old_bytes(
    tmp_path, monkeypatch
):
    profile = _profile(tmp_path)
    target = tmp_path / "task"
    shutil.copytree(ROOT / "tests/fixtures/step10_p1/fourth_task", target)
    manifest = target / "composition.yaml"
    declaration = yaml.safe_load(manifest.read_text())
    declaration["prompt_renderer"] = profile.name
    manifest.write_text(yaml.safe_dump(declaration))
    monkeypatch.setattr(task_composition, "resolve_prompt_profile", lambda _: profile)
    old = task_composition.compose_run_task_bindings(str(manifest))
    with task_composition.bind_run_task_composition(old, physical_data_root=str(tmp_path)):
        _capture()  # A compatible profile is exercised through the real composition binding.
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
    _changed_native_source(monkeypatch)
    current = task_composition.compose_run_task_bindings(str(manifest))
    assert current.semantic_fingerprint != old.semantic_fingerprint
    with pytest.raises(PromptProfileIntegrityError, match="changed after composition"):
        with task_composition.bind_run_task_composition(old, physical_data_root=str(tmp_path)):
            pytest.fail("old composition must refuse changed native renderer")
    with pytest.raises(RunInvariantsViolation, match="task_composition_fingerprint"):
        validate_run_invariants(
            str(workspace),
            invariants.model_copy(
                update={"task_composition_fingerprint": current.semantic_fingerprint}
            ),
        )
    assert lock.read_bytes() == archived
