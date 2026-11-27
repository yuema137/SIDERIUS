"""Bounded field-local recovery for malformed planner workload proposals."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from agent.schemas.ordering import OrderingValidationError


@dataclass(frozen=True)
class RecoveredPlanField:
    """Transient authored value and schema rule; execution is resolved later."""

    field_path: str
    proposed: Any
    rule: str


_WORKLOAD_FIELDS = frozenset(
    {
        "is_trial",
        "trial_strategy",
        "trial_portion",
        "target_files",
        "train_portion",
        "eval_strategy",
        "eval_portion",
        "train_validation_align",
        "order_strategy",
        "file_order",
    }
)
_ORDERING = frozenset({"order_strategy", "file_order"})


def recover_plan[Plan: BaseModel](
    model: type[Plan], raw: dict[str, Any]
) -> tuple[Plan, tuple[RecoveredPlanField, ...], str | None]:
    """Remove only invalid workload inputs and revalidate their dependencies.

    Config validation failures and unknown root constraints propagate. Each pass
    removes at least one supplied key, so retries are bounded by the input size.
    Ordering is one proposal, hence either invalid member resets the pair.
    """
    candidate = raw.copy()
    recovered: list[RecoveredPlanField] = []
    ordering_error: str | None = None
    while True:
        try:
            return model.model_validate(candidate), tuple(recovered), ordering_error
        except ValidationError as exc:
            removals: dict[str, str] = {}
            for error in exc.errors(include_url=False):
                location = error["loc"]
                if location and location[0] in _WORKLOAD_FIELDS:
                    field = str(location[0])
                    fields = _ORDERING if field in _ORDERING else {field}
                    rule = error["type"]
                elif not location and isinstance(
                    error.get("ctx", {}).get("error"), OrderingValidationError
                ):
                    fields = _ORDERING
                    rule = "ordering_shape"
                elif not location and error["type"] == "target_files_required":
                    fields = {"trial_strategy"}
                    rule = error["type"]
                else:
                    raise
                if fields == _ORDERING:
                    ordering_error = error["msg"]
                for field in sorted(fields):
                    if field in candidate:
                        removals[field] = rule
            if not removals:
                raise
            error_log = exc.json(include_input=False, include_context=False, include_url=False)
            if len(error_log) > 512:
                error_log = error_log[:509] + "..."
            print(
                "[ExperimentPlan] LLM returned invalid workload fields — "
                "falling back to defaults for invalid fields only. "
                f"Validation error: {error_log}"
            )
            for field, rule in removals.items():
                recovered.append(RecoveredPlanField(field, candidate.pop(field), rule))
