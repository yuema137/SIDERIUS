"""Issue 1513: a rejected field must not erase usable authored workload."""

import pytest

from agent.schemas.hyperparam_tuning import ExperimentPlan
from nodes.ml_hyperparameter_tune_agent.provenance import ResolutionTracker


def test_one_invalid_fraction_preserves_formal_workload_and_alias_configs():
    plan, rejected = ExperimentPlan.parse_with_fallback(
        {
            "is_trial": False,
            "trial_strategy": "anchors",
            "train_portion": 0.02,
            "eval_portion": 0.002,
            "train_validation_align": False,
            "model_cfg": {"width": 12},
            "train_cfg": {"epochs": 3},
            "loss_cfg": {"loss_type": "mse"},
            "order_strategy": "sequential",
            "file_order": [2, 1],
        }
    )
    assert plan.train_portion == 0.02
    assert plan.is_trial is False
    assert plan.trial_strategy == "anchors"
    assert plan.train_validation_align is False
    assert plan.model_cfg == {"width": 12}
    assert plan.train_cfg == {"epochs": 3}
    assert plan.loss_cfg == {"loss_type": "mse"}
    assert plan.order_strategy == "sequential" and plan.file_order == [2, 1]
    assert rejected is None
    assert plan.eval_portion == 0.02


def test_recovery_tracker_retains_authored_value_until_final_override():
    plan, _ = ExperimentPlan.parse_with_fallback({"eval_portion": 0.002, "train_portion": 0.02})
    tracker = ResolutionTracker(plan)
    plan.eval_portion = 0.4
    tracker.record(plan, "operator_plan_overrides")
    events = tracker.finish(plan).events
    assert len(events) == 1
    assert events[0].field_path == "eval_portion"
    assert events[0].proposed == "0.002"
    assert events[0].executed == "0.4"
    assert "greater_than_equal" in events[0].authority


def test_invalid_targets_recover_dependency_without_resetting_other_workload():
    plan, _ = ExperimentPlan.parse_with_fallback(
        {
            "trial_strategy": "target",
            "target_files": ["invalid"],
            "train_portion": 0.03,
            "eval_strategy": "anchors",
            "eval_portion": 2,
        }
    )
    assert plan.trial_strategy == "snapshot" and plan.target_files == []
    assert plan.train_portion == 0.03 and plan.eval_strategy == "anchors"
    events = {e.field_path: e for e in ResolutionTracker(plan).finish(plan).events}
    assert set(events) == {"trial_strategy", "target_files", "eval_portion"}
    assert events["trial_strategy"].proposed == "'target'"


def test_non_validation_failure_propagates(monkeypatch):
    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("program defect")

    monkeypatch.setattr(ExperimentPlan, "model_validate", broken)
    with pytest.raises(RuntimeError, match="program defect"):
        ExperimentPlan.parse_with_fallback({})
    assert len(calls) == 1


def test_valid_alias_priority_and_serialization_survive_unrelated_recovery():
    raw = {
        "model_config": {"width": 8},
        "model_cfg": {"width": 12},
        "is_trial": False,
        "trial_strategy": "target",
    }
    valid = ExperimentPlan.model_validate(raw)
    recovered, _ = ExperimentPlan.parse_with_fallback(raw | {"eval_portion": 0.002})
    assert recovered.model_cfg == valid.model_cfg == {"width": 8}
    assert recovered.trial_strategy == "target" and recovered.is_trial is False
    assert recovered.model_dump() == valid.model_dump()
    assert recovered.model_dump_json() == valid.model_dump_json()


def test_ordering_recovery_preserves_unrelated_fields():
    plan, rejected = ExperimentPlan.parse_with_fallback(
        {
            "order_strategy": "sequential",
            "file_order": [2, 2],
            "is_trial": False,
            "train_portion": 0.03,
            "trial_strategy": "anchors",
        }
    )
    assert rejected is not None and "duplicate" in rejected.reason
    assert plan.order_strategy is None and plan.file_order is None
    assert plan.is_trial is False and plan.train_portion == 0.03
    assert plan.trial_strategy == "anchors"


def test_non_workload_validation_failure_is_not_defaulted():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ExperimentPlan.parse_with_fallback({"model_config": "invalid", "eval_portion": 0.002})


def test_unknown_root_validation_failure_propagates():
    from pydantic import ValidationError, model_validator

    class FuturePlan(ExperimentPlan):
        @model_validator(mode="after")
        def unsupported_constraint(self):
            raise ValueError("future constraint")

    with pytest.raises(ValidationError, match="future constraint"):
        FuturePlan.parse_with_fallback({"train_portion": 0.03})
