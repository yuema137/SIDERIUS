"""Strategy discovery must never silently select a different experiment policy."""

import pytest

from agent import planner_strategy as strategies


def test_manual_provider_reaches_request_without_mutating_execution_schema(monkeypatch):
    """A bypassed renderer or a shared mutable input must fail at the bridge boundary."""
    from dataclasses import replace

    from agent import llm_bridge
    from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
    from tests.helpers.tuner_prompt_fixtures import planner_kwargs

    manual = {"properties": {"current_field": {"type": "integer"}}}

    def render(value):
        value.clear()
        return "Explicit experiment manual."

    selected = replace(
        strategies.resolve_planner_strategy("native-timing-v1"),
        config_manual_renderer=render,
    )
    monkeypatch.setattr(llm_bridge, "resolve_planner_strategy", lambda *a, **k: selected)
    bridge = BoundaryRecorderBridge()
    bridge.plan(**(planner_kwargs() | {"config_manual": manual}))
    assert "Explicit experiment manual." in bridge.captures[0][3]
    assert manual == {"properties": {"current_field": {"type": "integer"}}}
    selected = replace(selected, config_manual_renderer=None)
    bridge.plan(**(planner_kwargs() | {"config_manual": manual}))
    assert '"current_field"' in bridge.captures[1][3]
    assert "Explicit experiment manual." not in bridge.captures[1][3]


def test_absent_and_ambiguous_install_defaults_refuse(monkeypatch):
    for installed in ([], [object(), object()]):
        monkeypatch.setattr(
            strategies, "entry_points", lambda installed=installed, **kwargs: installed
        )
        with pytest.raises(ValueError, match="Expected one declared"):
            strategies.resolve_planner_strategy(None)


def test_explicit_selection_does_not_load_install_default(monkeypatch):
    calls = []

    def discover(**kwargs):
        calls.append(kwargs["group"])
        return []

    monkeypatch.setattr(strategies, "entry_points", discover)
    with pytest.raises(ValueError, match="missing-v3"):
        strategies.resolve_planner_strategy("missing-v3")
    assert calls == ["siderius.planner_strategies"]


def test_native_selection_is_explicit_and_never_loads_plugins(monkeypatch):
    def unexpected(**kwargs):
        pytest.fail("explicit native selection must not execute an installed plugin")

    monkeypatch.setattr(strategies, "entry_points", unexpected)
    selected = strategies.resolve_planner_strategy("native-timing-v1")
    assert selected.uses_timing_context
    assert selected.identity.name == "native-timing-v1"


def test_workspace_refuses_strategy_change_and_unverified_legacy_pin(tmp_path):
    """Missing pins must not be silently backfilled; changed providers cannot resume."""
    from core.run_invariants import RunInvariants, RunInvariantsViolation, ensure_run_invariants

    legacy = RunInvariants(
        resolved_data_scope=[0], health_gate_enabled=False, health_config_sha256=None
    )
    ensure_run_invariants(str(tmp_path), legacy)
    identity = strategies.resolve_planner_strategy("native-timing-v1").identity
    pinned = legacy.model_copy(update={"planner_strategy_identity": identity})
    original = (tmp_path / "run_invariants_lock.json").read_bytes()
    with pytest.raises(RunInvariantsViolation, match="planner_strategy_identity"):
        ensure_run_invariants(str(tmp_path), pinned)
    assert (tmp_path / "run_invariants_lock.json").read_bytes() == original
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    ensure_run_invariants(str(fresh), pinned)
    assert ensure_run_invariants(str(fresh), pinned) == "validated"
    changed = pinned.model_copy(
        update={
            "planner_strategy_identity": identity.model_copy(update={"content_sha256": "f" * 64})
        }
    )
    with pytest.raises(RunInvariantsViolation, match="planner_strategy_identity"):
        ensure_run_invariants(str(fresh), changed)


def test_changed_strategy_is_refused_before_provider_call():
    """Preflight identity must reach the bridge and gate its actual provider boundary."""
    from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
    from tests.helpers.tuner_prompt_fixtures import planner_kwargs

    identity = strategies.resolve_planner_strategy("native-timing-v1").identity
    bridge = BoundaryRecorderBridge()
    with pytest.raises(ValueError, match="changed after run preflight"):
        bridge.plan(
            **(
                planner_kwargs()
                | {
                    "planner_strategy": "native-timing-v1",
                    "expected_planner_strategy": identity.model_copy(
                        update={"content_sha256": "f" * 64}
                    ),
                }
            )
        )
    assert bridge.captures == []


def test_source_digest_covers_helpers_and_ignores_insertion_order():
    """A helper edit must change identity even if its top-level template is unchanged."""
    from core.planner_strategy_identity import source_fingerprint

    old = source_fingerprint({"template": b"prompt", "helper": b"old"})
    assert old == source_fingerprint({"helper": b"old", "template": b"prompt"})
    assert old != source_fingerprint({"template": b"prompt", "helper": b"new"})


@pytest.mark.parametrize(
    "relative", ["llm_settings.py", "llm_transport/runtime.py", "llm_transport/providers.py"]
)
def test_changed_transport_owner_refuses_preflight_identity_before_request(monkeypatch, relative):
    """Moving request logic out of the bridge must not remove it from its identity."""
    from pathlib import Path

    from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
    from tests.helpers.tuner_prompt_fixtures import planner_kwargs

    identity = strategies.resolve_planner_strategy("native-timing-v1").identity
    assert (
        strategies.resolve_planner_strategy("native-timing-v1", expected=identity).identity
        == identity
    )
    target = Path(strategies.__file__).parent / relative
    original_read = Path.read_bytes

    def changed_read(path):
        original = original_read(path)
        return original + b"\n# changed transport implementation\n" if path == target else original

    monkeypatch.setattr(Path, "read_bytes", changed_read)
    bridge = BoundaryRecorderBridge()
    with pytest.raises(ValueError, match="changed after run preflight"):
        bridge.plan(
            **(
                planner_kwargs()
                | {
                    "planner_strategy": "native-timing-v1",
                    "expected_planner_strategy": identity,
                }
            )
        )
    assert bridge.captures == []


@pytest.mark.parametrize("selection", ["native-timing-v1", "installed-fixture-v1"])
@pytest.mark.parametrize(
    "relative",
    [
        "prompt_templates/constraints.py",
        "prompt_templates/evaluation.py",
        "prompt_rendering.py",
        "schemas/constraint_disclosure.py",
        "evaluation_context.py",
        "../execute_tools/evaluation_component_rendering.py",
        "../execute_tools/evaluation_metric.py",
        "../execute_tools/evaluation_spec.py",
        "../execute_tools/evaluation_validation.py",
        "../execute_tools/metric_order.py",
        "prompt_templates/numeric.py",
        "prompt_templates/proposal/__init__.py",
        "../core/memory_units.py",
    ],
)
def test_render_source_change_refuses_pinned_planner_replay_and_resume(
    tmp_path, monkeypatch, relative, selection
):
    """Real source drift must stop native/installed pinned calls before generate."""
    from dataclasses import replace
    from pathlib import Path
    from types import SimpleNamespace

    from core.run_invariants import RunInvariants, RunInvariantsViolation, ensure_run_invariants
    from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
    from tests.helpers.tuner_prompt_fixtures import planner_kwargs

    native = strategies.resolve_planner_strategy("native-timing-v1")
    installed = replace(native, identity=native.identity.model_copy(update={"name": selection}))
    entry = SimpleNamespace(name=selection, load=lambda: lambda: installed)
    monkeypatch.setattr(strategies, "entry_points", lambda **kwargs: [entry])
    before = strategies.resolve_planner_strategy(selection).identity
    assert strategies.resolve_planner_strategy(selection, expected=before).identity == before
    locked = RunInvariants(
        resolved_data_scope=[0],
        health_gate_enabled=False,
        health_config_sha256=None,
        planner_strategy_identity=before,
    )
    assert ensure_run_invariants(str(tmp_path), locked) == "created"
    lock_path = tmp_path / "run_invariants_lock.json"
    original_lock = lock_path.read_bytes()
    target = (Path(strategies.__file__).parent / relative).resolve()
    original_read = Path.read_bytes

    def changed_read(path):
        content = original_read(path)
        return (
            content + b"\n# changed appended preamble source\n"
            if path.resolve() == target
            else content
        )

    monkeypatch.setattr(Path, "read_bytes", changed_read)
    after = strategies.resolve_planner_strategy(selection).identity
    assert after.assembly_sha256 != before.assembly_sha256
    assert after.model_dump(exclude={"assembly_sha256"}) == before.model_dump(
        exclude={"assembly_sha256"}
    )
    bridge = BoundaryRecorderBridge()
    with pytest.raises(ValueError, match="changed after run preflight"):
        bridge.plan(
            **(
                planner_kwargs()
                | {"planner_strategy": selection, "expected_planner_strategy": before}
            )
        )
    assert bridge.captures == []
    with pytest.raises(RunInvariantsViolation, match="planner_strategy_identity"):
        ensure_run_invariants(
            str(tmp_path), locked.model_copy(update={"planner_strategy_identity": after})
        )
    assert lock_path.read_bytes() == original_lock


def test_conditional_provider_system_text_reaches_final_request(monkeypatch):
    """Bypassing the provider hook must lose its task-dependent text and fail."""
    from dataclasses import replace

    from agent import llm_bridge
    from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
    from tests.helpers.tuner_prompt_fixtures import planner_kwargs

    def render(template, task):
        return template.replace("{STRATEGY}", "Recorded scope: " + task.score_field_noun)

    selected = replace(
        strategies.resolve_planner_strategy("native-timing-v1"),
        system_template="{STRATEGY}\n{TASK_DESCRIPTION}",
        system_renderer=render,
    )
    monkeypatch.setattr(llm_bridge, "resolve_planner_strategy", lambda *a, **k: selected)
    bridge = BoundaryRecorderBridge()
    arguments = planner_kwargs() | {"task_description": "Declared fixture task."}
    bridge.plan(**arguments)
    assert len(bridge.captures) == 1
    assert bridge.captures[0][2] == "Recorded scope: metric\nDeclared fixture task."

    selected = replace(selected, system_renderer=lambda template, task: None)
    with pytest.raises(TypeError, match="string system template"):
        bridge.plan(**arguments)
    assert len(bridge.captures) == 1


# Captured from origin/master 9ab94c28 (issue #1034). Workspaces pinned to the
# native planner record this identity in run_invariants_lock.json and refuse
# resume when it changes, so an edit to any fingerprinted planner/bridge source
# must be a deliberate, reviewed identity change that updates this pin.
# Deliberately moved by B3-4b (#1078): llm_bridge.py stamps each token row with
# the bound parallel unit (agent.token_unit). Serial rows are byte-identical, but
# the bridge source is part of the planner assembly, so workspace resume across
# this change is refused (previous assembly 7bc6513b...).
# Deliberately moved by #1111: prompt entry points decode persisted history.
# Finite text is unchanged; non-finite evidence no longer leaks storage strings.
# Combined with #1314's retention of inactive-rule receipts in condensed history.
# Deliberately moved by #1322: planner history retains resolution_events and
# labels a superseded proposal (previous content b11d3c2f..., assembly 79bb612d...).
# Deliberately moved by #910 / PR #1457: bridge single-tool admission and its
# shared transport owner change assembly bytes, not planner content_sha256.
# Resume with the previous 2c170d92... assembly remains refused; freeze batches
# must requalify the new assembly instead of rewriting archived workspace pins.
# Deliberately moved by #1289: the planner's mode-choice step names the run's
# configured Formal scopes instead of "a full formal evaluation" (previous
# content ec2b0c06..., assembly 19e97084...).
# Deliberately moved by #1403: StubLLMBridge derives pseudo proposal semantics
# from the bound contract through agent.stub_model; planner content is
# unchanged (previous assembly bb5eaf83...).
# Deliberately moved by #1472: the reflector's Data Volume Context (prompts.py)
# names the round mode and the knob that set each executed portion, so a Formal
# round no longer shows formal_portion as trial_portion (previous content
# 8e373ea3..., assembly 35069313...).
# Deliberately moved by #1496: the reflector's Data Volume Context (prompts.py,
# llm_bridge.py) discloses portions validation_max_portion capped below their
# source and names it as the binding knob; planner prompt bytes are unchanged
# (previous content 4f99e7be..., assembly 55576b32...).
# Deliberately moved by #1533: opt-in OpenAI background completion windows add
# llm_transport/background.py and bridge call-site glue; planner prompt bytes are
# unchanged (previous assembly d512b294...).
# Deliberately moved by #1549: a transport error that carries provider-measured
# usage is recorded once by the bridge retry owner (llm_transport/runtime.py,
# accounting.py, contracts.py, llm_bridge.py); planner prompt bytes are unchanged
# (previous assembly ab5ef5aa...).
# Deliberately moved by #1220: append constraint/evaluation rendering sources
# and their direct first-party interface owners are now hashed. Prompt text and
# native content_sha256 are unchanged; old expected identities and workspace
# planner pins refuse the new assembly (previous assembly 8fa5dc47...).
# Deliberately moved by #1627: numeric and selected custom-loss inventory
# renderer source owners now participate. Whole proposal-module hashing is
# conservative; its other edits also invalidate planner pins. Native content
# and legal request bytes are unchanged (previous assembly d23a83a0...).
# Deliberately moved by #1464: transport normalization retains the first refusal
# and shares finish/count owners. Native content and accepted request bytes stay
# unchanged; old expected/workspace planner identities refuse the new assembly.
# Deliberately moved by #1647: rendering identity now binds the native reflector
# SYSTEM/USER owner. Prompt bytes and native content stay unchanged.
NATIVE_PLANNER_IDENTITY_PIN = {
    "name": "native-timing-v1",
    "version": "1",
    # #1350 corrects binary VRAM quantity labels in the planner USER producer.
    "content_sha256": "77aae392d7ed50626e0d437f4f6df866ca821299aca9b659800502f865943f0a",
    # #1350 binds the shared binary-unit formatter in this independent assembly.
    "assembly_sha256": "a8b0f866a85660edd3af0bd3abb348769226ccd7530a97424436ef2e6eb80eeb",
}


def test_native_planner_identity_is_pinned_for_workspace_resume():
    """An incidental edit to a fingerprinted source would strand pinned workspaces."""
    identity = strategies.resolve_planner_strategy("native-timing-v1").identity
    assert identity.model_dump(mode="json") == NATIVE_PLANNER_IDENTITY_PIN
