"""Pure construction of the tuner's caught attempt-failure record.

The caller owns classification, timestamp/traceback capture, runtime evidence
attachments and persistence. Keep raw parameter aliases and field order intact.
"""

from __future__ import annotations

from typing import Any, Protocol


class _FailureRecordDisposition(Protocol):
    """Only the already-classified facts construction consumes; no reverse import."""

    @property
    def status(self) -> str: ...

    @property
    def counts_toward_attempt_budget(self) -> bool: ...

    def memory_narrative(
        self, *, failure_stage: str, failure_reason: str, record_params: dict[str, Any]
    ) -> dict[str, str]: ...


def _build_attempt_failure_record(
    *,
    exp_id: str,
    model_type: str,
    timestamp: str,
    file_index: int,
    record_params: dict[str, Any],
    round_index: int,
    total_attempts: int,
    failure_stage: str,
    failure_type: str,
    failure_reason: str,
    traceback_summary: str,
    disposition: _FailureRecordDisposition,
    expert_advice_str: str,
    hypothesis: str,
    attempt_in_round: int,
) -> dict[str, Any]:
    """Assemble raw failure facts without validating, copying or emitting them."""
    return {
        "record_type": "attempt_failure",
        "exp_id": exp_id,
        "status": disposition.status,
        "model_type": model_type,
        "timestamp": timestamp,
        "file_index": file_index,
        "params": record_params,
        "logical_round": round_index,
        "attempt_index": total_attempts,
        "failure_stage": failure_stage,
        "failure_type": failure_type,
        "failure_reason": failure_reason,
        "proposed_config": record_params,
        "traceback_summary": traceback_summary,
        "counts_toward_completed_rounds": False,
        "counts_toward_attempt_budget": disposition.counts_toward_attempt_budget,
        "memory": {
            "expert_advice_followed": expert_advice_str,
            "hypothesis": hypothesis,
            **disposition.memory_narrative(
                failure_stage=failure_stage,
                failure_reason=failure_reason,
                record_params=record_params,
            ),
            "round_index": round_index,
            "attempt_in_round": attempt_in_round,
        },
    }
