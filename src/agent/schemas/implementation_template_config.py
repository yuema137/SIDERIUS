"""Typed owner of baseline values interpolated into generated plugin templates.

This is a consumption projection: it never fills or rewrites baseline records.
Task-specific segmentation legality remains with the proposal's dataset check.
"""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class ImplementationTemplateConfig(BaseModel):
    """Effective template defaults, independent of model architecture fields."""

    model_config = ConfigDict(frozen=True)

    segmentation_size: Annotated[int, Field(strict=True, ge=1)] | None = None
    batch_size: int = Field(default=1, ge=1)

    @field_validator("segmentation_size", mode="before")
    @classmethod
    def validate_segmentation(cls, value: Any) -> Any:
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
        ):
            raise ValueError(f"must be a positive int, got {value!r}")
        return value

    @field_validator("batch_size", mode="before")
    @classmethod
    def reject_boolean_batch(cls, value: Any) -> Any:
        # Match TrainConfig's numeric compatibility, without its training cap.
        if isinstance(value, bool):
            raise ValueError("batch_size must not be a boolean")
        return value


def resolve_implementation_template_config(
    baseline: Mapping[str, Any],
) -> ImplementationTemplateConfig:
    """Resolve model-first fields, preserving legacy alias and null semantics.

    Presence selects precedence: model segmentation null suppresses the train
    alias and means no default. Batch null is invalid. Only effective values
    are checked here. Registered reuse skips generated batch/legacy alias
    semantics; model segmentation retains its existing global check.
    TrainConfig separately validates all supplied training
    fields at proposal admission. Omission keeps segmentation absent and batch 1.
    """
    sections: dict[str, dict[str, Any]] = {}
    for name in ("model_config", "train_config"):
        section = baseline.get(name, {})
        # Archived proposals and the old segmentation helper treated null model
        # sections as absent. Live generation's existing baseline guard refuses
        # them independently; do not make record reading more restrictive.
        if name == "model_config" and section is None:
            section = {}
        if not isinstance(section, dict):
            raise ValueError(f"baseline_config.{name} must be an object")
        sections[name] = section
    model = sections["model_config"]
    reuses_model = bool(model.get("model_name"))
    supplied: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for field in ("segmentation_size", "batch_size"):
        # Reuse never assembles a template: registered schemas own its batch
        # values, and the train segmentation alias is not consumed. Keep the
        # established global model-segmentation check on that route.
        if reuses_model and (field == "batch_size" or field not in model):
            continue
        section = "model_config" if field in model else "train_config"
        values = sections[section]
        if field in values:
            supplied[field] = values[field]
            sources[field] = f"baseline_config.{section}.{field}"
    try:
        return ImplementationTemplateConfig.model_validate(supplied)
    except ValidationError as exc:
        details = "; ".join(
            f"{sources[str(error['loc'][0])]}: {error['msg']}" for error in exc.errors()
        )
        raise ValueError(details) from exc
