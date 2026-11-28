"""Issue #1472 — the reflector's Data Volume Context names the round's portion owner.

Rendered through the production path: ``invoke_reflection`` selects the
executed role from the retained timing facts built by the tuner's own
``build_timing_context``, and the prompt is captured at the no-network
``_chat_json`` boundary. Reverting the renderer to the historical
``trial_portion`` label and "Recommend increasing trial_portion" advice fails
the Formal cases.
"""

from types import SimpleNamespace

import pytest

from agent.schemas.execution_provenance import ExecutionProvenance
from agent.schemas.hyperparam_tuning import HyperparamTuningInput
from agent.schemas.storage import LocalStorageConfig, StorageConfig
from nodes.ml_hyperparameter_tune_agent.feedback import invoke_reflection
from nodes.ml_hyperparameter_tune_agent.timing_context import build_timing_context
from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
from tests.unit.agent.llm_bridge.test_step00_prompt_goldens import (
    reflect_fixture_args,
    reflect_fixture_kwargs,
)


def _reflection_messages(
    tmp_path, *, mode: str, scope_source: str, ceiling: float | None = None
) -> tuple[str, str]:
    inp = HyperparamTuningInput(
        model_type="punet",
        file_index=0,
        storage=StorageConfig(
            backend="local", local=LocalStorageConfig(workspace=str(tmp_path), run_name="volume")
        ),
        formal_training_scope_source=scope_source,
        is_trial=mode != "single_file",
        validation_max_portion=ceiling,
    )
    timing = build_timing_context(
        inp,
        trial_allowed=mode != "single_file",
        is_formal_round=mode == "formal",
        current_round=1,
        trial_winner=None,
        memory_history=[],
        scope_is_partial=False,
    )
    prepared = SimpleNamespace(
        hypothesis="More data helps.",
        execution_provenance=ExecutionProvenance(),
        timing_context=timing,
        trial_config=SimpleNamespace(mode=mode),
        # Retain planning's before/after pair for the real clamp projection.
        _planned_portions={
            "trial_portion": 0.05 if ceiling is None else 0.5,
            "train_portion": 1.0,
            "eval_portion": 0.1,
        },
        cfg_trial_portion=0.05,
        cfg_train_portion=1.0 if ceiling is None else ceiling,
        cfg_eval_portion=0.1 if ceiling is None else ceiling,
    )
    bridge = BoundaryRecorderBridge()
    exp_id, _, results, reflection_context = reflect_fixture_args()
    reflection_context = dict(reflection_context)
    if mode == "single_file":
        reflection_context.update(trial_portion=None, eval_portion=None)
    elif ceiling is not None:
        reflection_context.update(trial_portion=0.05, eval_portion=ceiling)
    invoke_reflection(
        bridge,
        exp_id=exp_id,
        prepared=prepared,
        reflect_results=results,
        reflection_context=reflection_context,
        task_render=None,
        **reflect_fixture_kwargs(),
    )
    assert len(bridge.captures) == 1
    return bridge.captures[0][2], bridge.captures[0][3]


def _data_volume_block(tmp_path, *, mode: str, scope_source: str) -> str:
    _, user = _reflection_messages(tmp_path, mode=mode, scope_source=scope_source)
    return user.split("### Data Volume Context:", 1)[1].split("### INSTRUCTIONS:", 1)[0]


@pytest.mark.parametrize(
    "mode,scope_source",
    [
        ("trial", "operator"),
        ("formal", "operator"),
        ("formal", "agent"),
        ("single_file", "operator"),
    ],
)
def test_shared_reflector_guidance_requires_executed_control_ownership(
    tmp_path, mode, scope_source
):
    """The actual SYSTEM must not override mode-aware USER facts with a false knob.

    Reverting either unconditional recommendation fails its corresponding
    boundary assertion, including the less obvious score-reliability paragraph.
    """
    system, user = _reflection_messages(tmp_path, mode=mode, scope_source=scope_source)
    assert "Data Volume Context's executed workload and control ownership" in system
    assert "only when that portion controls the executed mode" in system
    assert "name the applicable control and respect any binding validation ceiling" in system
    assert "For selected-file workloads or unknown portion ownership" in system
    assert "instead of proposing a fractional control" in system
    assert "increasing trial_portion from 0.05 to 0.2" not in system
    reliability = system.split("### CRITICAL — SCORE RELIABILITY:", 1)[1]
    assert reliability.startswith(
        "\nApply the following trial_portion reliability guidance only when the Data Volume Context\n"
        "identifies trial_portion as an executed training fraction, not a configured but unused\n"
        "portion or an unknown executed scope.\n"
    )
    assert "At trial_portion < 0.1, score differences of < ±5%" in reliability
    assert f"round_mode            : {mode}" in user


def test_low_executed_fraction_keeps_reliability_diagnosis_under_binding_ceiling(tmp_path):
    """A cap prevents raising volume, not diagnosing the observed low volume."""
    system, user = _reflection_messages(
        tmp_path, mode="trial", scope_source="operator", ceiling=0.05
    )
    assert "validation_max_portion capped trial_portion at 0.05" in user
    assert (
        "trial_portion         : 0.05  (training portion; planner-set plan.trial_portion)" in user
    )
    reliability = system.split("### CRITICAL — SCORE RELIABILITY:", 1)[1]
    applicability, diagnosis = reliability.split("- At trial_portion", 1)
    assert "executed training fraction" in applicability
    assert "ceiling" not in applicability
    assert diagnosis.startswith(" < 0.1, score differences of < ±5% are **noise**, not signal.")
    assert (
        "with higher trial_portion only when that control is adjustable and no validation ceiling\n"
        "  prevents increasing it. Otherwise follow the executed-coverage guidance above."
    ) in diagnosis


def test_formal_round_names_operator_formal_portion_not_trial_portion(tmp_path):
    block = _data_volume_block(tmp_path, mode="formal", scope_source="operator")
    assert "  round_mode            : formal\n" in block
    assert (
        "  formal_portion        : 0.05  (training portion; operator-set formal_portion)" in block
    )
    assert (
        "  formal_eval_portion   : 0.1  (evaluation portion; operator-set formal_eval_portion)"
        in (block)
    )
    assert "trial_portion         :" not in block
    assert "Recommend increasing trial_portion" not in block
    assert "operator-set (formal_portion / formal_train_portion)" in block


def test_agent_scoped_formal_round_attributes_training_portion_to_the_plan(tmp_path):
    block = _data_volume_block(tmp_path, mode="formal", scope_source="agent")
    assert "  trial_portion         : 0.05  (training portion; planner-set plan.trial_portion)" in (
        block
    )
    # Formal evaluation stays operator-owned even when the plan sets training.
    assert (
        "  formal_eval_portion   : 0.1  (evaluation portion; operator-set formal_eval_portion)"
        in (block)
    )
    assert "formal_training_scope_source='agent'" in block
    assert "Recommend increasing\n     trial_portion" in block


@pytest.mark.parametrize("scope_source", ["operator", "agent"])
def test_trial_round_keeps_planner_trial_portion_advice(tmp_path, scope_source):
    block = _data_volume_block(tmp_path, mode="trial", scope_source=scope_source)
    assert "  round_mode            : trial\n" in block
    assert "  trial_portion         : 0.05  (training portion; planner-set plan.trial_portion)" in (
        block
    )
    assert "  eval_portion          : 0.1  (evaluation portion; planner-set plan.eval_portion)" in (
        block
    )
    assert "NOT bad hyperparameters. Recommend increasing trial_portion.\n" in block
