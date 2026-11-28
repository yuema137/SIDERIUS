"""Fixed admission categories reach real prephase and tuner consumers (#1238)."""

import httpx
import pytest
from openai import APITimeoutError

from core.runtime_control import prephase_admission
from core.runtime_control.admission import AdmissionDecision
from nodes.ml_hyperparameter_tune_agent.records import (
    _build_resource_admission_record,
    classify_attempt_failure_disposition,
)
from tests.unit.core.test_prephase_admission import _run, _snapshot


def _record(reason):
    return _build_resource_admission_record(
        reason_code=reason,
        resource_type="gpu_memory",
        detail="A typed admission refusal",
        exp_id="projection",
        model_type="synthetic",
        file_index=0,
        record_params={},
        expert_advice_str="",
        hypothesis="",
        round_index=1,
        attempt_in_round=1,
    )


@pytest.mark.parametrize(
    "reason,status,disposition",
    [
        ("insufficient_headroom", "skipped_resource_admission", "STOP_OVER_CAP"),
        (
            "measurement_unavailable",
            "skipped_infrastructure_failure",
            "STOP_MEASUREMENT_UNAVAILABLE",
        ),
        ("policy_unavailable", "skipped_infrastructure_failure", "STOP_MEASUREMENT_UNAVAILABLE"),
        (
            "environment_headroom_unproven",
            "skipped_infrastructure_failure",
            "STOP_MEASUREMENT_UNAVAILABLE",
        ),
    ],
)
def test_declared_reason_projects_to_existing_record_and_prephase_truth(
    monkeypatch, reason, status, disposition
):
    """The expected taxonomy is independently fixed, not read from the derived maps."""
    decision = AdmissionDecision(
        admitted=False, reason_code=reason, requirement_source="fixture", reason="Typed refusal"
    )
    seen = []

    def admission_callback(**kwargs):
        # Actual authoritative measurement construction must precede this seam.
        seen.append(kwargs)
        return decision

    monkeypatch.setattr(prephase_admission, "evaluate_gpu_admission", admission_callback)
    outcome = prephase_admission.decide_prephase_admission(
        _run(), snapshot=_snapshot(), mode="formal", ceiling_gib=24.0
    )
    assert len(seen) == 1 and seen[0]["requirement_mib"] > 0
    assert outcome.admission is decision
    assert outcome.disposition == disposition
    assert not outcome.proceeds and not outcome.records_completed_round
    record = _record(reason)
    assert record["status"] == status
    assert record["memory"]["reason_code"] == reason


@pytest.mark.parametrize("reason", ["unknown_reason", "llm_provider_unavailable"])
def test_non_admission_reasons_cannot_enter_resource_record_builder(reason):
    """Provider infrastructure shares a status, while retaining a distinct reason domain."""
    with pytest.raises(ValueError, match="unknown admission reason_code"):
        _record(reason)


def test_provider_failure_keeps_its_existing_status_and_budget_posture():
    error = APITimeoutError(request=httpx.Request("POST", "https://offline.invalid"))
    actual = classify_attempt_failure_disposition(error, failure_type="APITimeoutError")
    assert actual.status == "skipped_infrastructure_failure"
    assert actual.reason_code == "llm_provider_unavailable"
    assert actual.counts_toward_attempt_budget is False
