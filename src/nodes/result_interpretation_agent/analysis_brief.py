"""Optional, isolated second stage for Interpreter-owned AnalysisBrief output."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import Field, ValidationError

from agent.llm_settings import resolve_main_transport
from agent.prompt_templates.constraints import append_constraint_disclosure
from agent.schemas.analysis_brief_generation import AnalysisBriefGenerationReceipt
from agent.schemas.data_analysis.common import (
    FrozenModel,
    NonEmptyStr,
    canonical_json_bytes,
    canonical_sha256,
    utc_now,
)
from agent.schemas.data_analysis.context import AnalysisBrief, AnalysisQuestion
from agent.schemas.hyperparam_tuning import serialize_expert_advice
from agent.schemas.interpretation import InterpretationInput, InterpretationOutput
from core.durable_io import publish_bytes_write_once
from core.execution_deadline import active_deadline, stopped_by
from core.generated_artifact_name import validate_generated_artifact_name
from core.record_encoding import ENCODING_VERSION, EncodingVersion, model_record_value


class _AnalysisQuestionDraft(FrozenModel):
    question: NonEmptyStr
    priority: int = Field(default=3, ge=1, le=5)
    suspected_failure_modes: tuple[NonEmptyStr, ...] = ()
    observations_to_verify: tuple[NonEmptyStr, ...] = ()
    completion_criterion: str | None = None


class _AnalysisBriefDraft(FrozenModel):
    questions: tuple[_AnalysisQuestionDraft, ...] = Field(min_length=1, max_length=8)
    optional_scope_note: str | None = None


class _AnalysisBriefGenerationRecord(FrozenModel):
    receipt: AnalysisBriefGenerationReceipt
    brief: AnalysisBrief | None = None

    def model_post_init(self, _context) -> None:
        if (self.receipt.status == "generated") != (self.brief is not None):
            raise ValueError("generated receipt and persisted brief must be present together")
        if self.brief is not None:
            if self.receipt.brief_id != self.brief.brief_id:
                raise ValueError("persisted brief ID does not match its receipt")
            if self.receipt.brief_sha256 != canonical_sha256(self.brief):
                raise ValueError("persisted brief digest does not match its receipt")


class _PrimaryInterpretationRecord(FrozenModel):
    input_encoding_version: EncodingVersion | None = None
    input_sha256: str
    output_sha256: str
    output: InterpretationOutput


class AnalysisBriefResumeMismatchError(ValueError):
    """A persisted brief belongs to a different semantic generation request."""


def _prompt(
    inp: InterpretationInput,
    interpretation: InterpretationOutput,
) -> tuple[str, str]:
    system = """You are the optional AnalysisBrief stage of a scientific result Interpreter.
Return strict JSON matching the supplied schema. Identify WHAT scientific questions are worth
investigating; do not choose assets, fields, skills, parameters, sampling, preprocessing, model
architectures, training changes, or downstream decisions. For a cold start, formulate bounded
data-characterization questions from task semantics only and never invent prior experiments,
residuals, failures, regressions, or observations. When an analysis access policy is supplied,
ask questions answerable from its permitted evidence classes. Task semantics may describe
targets without making them accessible: do not request target, prediction, residual, or
metadata evidence that the policy withholds. Do not infer clean-signal properties from raw
inputs alone. Questions and advice never override the policy; unknown availability is not
permission. Keep questions at the scientific level rather than selecting assets or skills.
When an analysis resource envelope is supplied, prioritize a small, useful set of questions
whose breadth is proportionate to it. Planning, code generation, execution, and synthesis
share that wall-time budget; do not request an exhaustive catalogue of diagnostics merely
because the response schema permits more questions."""
    if interpretation.cold_start:
        evidence = {
            "cold_start": True,
            "statement": "No prior experimental evidence exists.",
        }
    else:
        evidence = {
            "cold_start": False,
            "key_findings": interpretation.key_findings,
            "bottlenecks": interpretation.bottlenecks,
            "take_home_message": interpretation.take_home_message,
        }
    if inp.recent_formal_validity:
        evidence["failed_formal_attempts"] = [
            item.model_dump(mode="json") for item in inp.recent_formal_validity
        ]
        if interpretation.cold_start:
            evidence["statement"] = (
                "No valid incumbent exists; failed Formal attempts are evidence."
            )
        system += (
            " Explicit failed Formal attempts are real negative evidence even without a valid "
            "incumbent. Use their recorded facts, not invented outcomes; access policy still "
            "limits what follow-up analysis can inspect."
        )
    user = json.dumps(
        {
            "task_description": inp.task_description,
            "metric_spec": (
                None if inp.metric_spec is None else inp.metric_spec.model_dump(mode="json")
            ),
            "interpretation_evidence": evidence,
            "expert_advice": serialize_expert_advice(inp.expert_advice),
            "human_advice": inp.human_advice,
            "analysis_access_policy": (
                None
                if inp.analysis_access_policy is None
                else inp.analysis_access_policy.model_dump(mode="json")
            ),
            "analysis_resource_envelope": (
                None
                if inp.analysis_resource_envelope is None
                else inp.analysis_resource_envelope.model_dump(mode="json")
            ),
            "response_schema": _AnalysisBriefDraft.model_json_schema(),
        },
        sort_keys=True,
        indent=2,
    )
    return system, user


def _record_path(inp: InterpretationInput) -> Path | None:
    if inp.storage.backend != "local" or inp.storage.local is None:
        return None
    return Path(inp.storage.local.workspace) / (
        f"analysis_brief_generation_{inp.storage.local.run_name}.json"
    )


def _primary_record_path(inp: InterpretationInput) -> Path | None:
    if inp.storage.backend != "local" or inp.storage.local is None:
        return None
    return Path(inp.storage.local.workspace) / (
        f"interpretation_primary_{inp.storage.local.run_name}.json"
    )


def persist_or_resume_primary_interpretation(
    inp: InterpretationInput,
    interpretation: InterpretationOutput,
) -> InterpretationOutput:
    """Reuse the exact primary interpretation behind a persisted brief.

    Primary interpretation is LLM-generated and need not be byte-identical on
    retry. Persist it before the optional brief so a process crash after brief
    generation cannot change that brief's request fingerprint on resume.
    """
    if inp.storage.backend == "local" and inp.storage.local is not None:
        validate_generated_artifact_name(inp.storage.local.run_name, field="storage.local.run_name")
    path = _primary_record_path(inp)
    if path is None:
        return interpretation
    input_digest = canonical_sha256(model_record_value(inp))
    if path.exists():
        record = _PrimaryInterpretationRecord.model_validate_json(path.read_bytes())
        if record.input_encoding_version is None:
            legacy_digest = canonical_sha256(inp.model_dump(mode="json"))
            if legacy_digest != input_digest:
                raise AnalysisBriefResumeMismatchError(
                    "legacy primary interpretation cannot verify a lossless non-finite input"
                )
        if record.input_sha256 != input_digest:
            raise AnalysisBriefResumeMismatchError(
                "persisted primary interpretation belongs to a different input"
            )
        primary = record.output
        if record.output_sha256 != canonical_sha256(primary):
            raise AnalysisBriefResumeMismatchError(
                "persisted primary interpretation digest is invalid"
            )
        return primary
    record = _PrimaryInterpretationRecord(
        input_encoding_version=ENCODING_VERSION,
        input_sha256=input_digest,
        output_sha256=canonical_sha256(interpretation),
        output=interpretation,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    publish_bytes_write_once(str(path), canonical_json_bytes(record))
    return interpretation


def _load_record(path: Path) -> _AnalysisBriefGenerationRecord:
    return _AnalysisBriefGenerationRecord.model_validate_json(path.read_bytes())


def _brief_route(bridge, provider: str, model_id: str | None) -> tuple[str, str]:
    """Prefer execution metadata; minimal injected bridges use declared routing."""
    provider = getattr(bridge, "provider", provider)
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("AnalysisBrief requires a non-empty bridge provider")
    if hasattr(bridge, "model_name"):
        model_id = bridge.model_name
    else:
        model_id = resolve_main_transport(provider=provider, model_id=model_id).model_id
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError(
            "AnalysisBrief requires a resolved model identity; set model_id explicitly"
        )
    return provider, model_id


def _raise_if_worker_stopped(exc: Exception) -> None:
    """Re-raise a refusal by the enclosing deadline instead of recording the brief.

    The brief keeps its own ``timed_out`` record for a provider timeout or a
    refusal by a shorter nested allocation: the interpretation continues
    without it. A refusal by the deadline bound around this call (the
    candidate worker's remaining budget, #1590) refuses every later step too,
    so it must reach the worker's classification. It is raised before any
    record is persisted, so a resumed run asks for the brief again (#1603).
    With no deadline bound nothing changes.
    """
    enclosing = active_deadline()
    if enclosing is not None and stopped_by(exc, enclosing):
        raise exc


def generate_or_resume_analysis_brief(
    *,
    bridge,
    inp: InterpretationInput,
    interpretation: InterpretationOutput,
    provider: str,
    model_id: str | None,
) -> tuple[AnalysisBrief | None, AnalysisBriefGenerationReceipt]:
    """Generate or reuse the optional brief without affecting primary interpretation."""

    if not inp.analysis_brief_requested:
        raise ValueError("brief generation may only run when explicitly requested")
    if inp.storage.backend == "local" and inp.storage.local is not None:
        validate_generated_artifact_name(inp.storage.local.run_name, field="storage.local.run_name")
    provider, model_id = _brief_route(bridge, provider, model_id)
    system, user = _prompt(inp, interpretation)
    user = append_constraint_disclosure(user, inp.constraint_context)
    prompt_digest = canonical_sha256({"system": system, "user": user})
    schema_digest = canonical_sha256(_AnalysisBriefDraft.model_json_schema())
    advice_digest = canonical_sha256(
        {
            "expert_advice": serialize_expert_advice(inp.expert_advice),
            "human_advice": inp.human_advice,
        }
    )
    path = _record_path(inp)
    if path is not None and path.exists():
        record = _load_record(path)
        receipt = record.receipt
        if (
            receipt.prompt_sha256 != prompt_digest
            or receipt.response_schema_sha256 != schema_digest
            or receipt.advice_sha256 != advice_digest
            or receipt.provider != provider
            or receipt.model_id != model_id
        ):
            raise AnalysisBriefResumeMismatchError(
                "persisted AnalysisBrief receipt is incompatible with this request"
            )
        return record.brief, receipt

    try:
        response = bridge.generate(system, user, label="interpretation.analysis_brief")
        draft = _AnalysisBriefDraft.model_validate(response)
        draft_digest = canonical_sha256(draft)
        brief = AnalysisBrief(
            brief_id=f"analysis-brief-{draft_digest[:16]}",
            questions=tuple(
                AnalysisQuestion(
                    question_id=f"analysis-question-{index:02d}",
                    question=item.question,
                    priority=item.priority,
                    suspected_failure_modes=item.suspected_failure_modes,
                    observations_to_verify=item.observations_to_verify,
                    completion_criterion=item.completion_criterion,
                )
                for index, item in enumerate(draft.questions, start=1)
            ),
            optional_scope_note=draft.optional_scope_note,
            source="interpreter",
            source_ref=(
                f"interpretation:{inp.storage.local.run_name}:iteration:{inp.iteration}"
                if inp.storage.local is not None
                else f"interpretation:iteration:{inp.iteration}"
            ),
        )
        receipt = AnalysisBriefGenerationReceipt(
            status="generated",
            brief_id=brief.brief_id,
            brief_sha256=canonical_sha256(brief),
            prompt_sha256=prompt_digest,
            response_schema_sha256=schema_digest,
            advice_sha256=advice_digest,
            provider=provider,
            model_id=model_id,
            generated_at=utc_now(),
        )
        record = _AnalysisBriefGenerationRecord(receipt=receipt, brief=brief)
    except Exception as exc:
        _raise_if_worker_stopped(exc)
        status = "timed_out" if isinstance(exc, TimeoutError) else "failed"
        failure_code = (
            "invalid_analysis_brief"
            if isinstance(exc, ValidationError)
            else "brief_generation_error"
        )
        receipt = AnalysisBriefGenerationReceipt(
            status=status,
            failure_code=failure_code,
            failure_message=f"{type(exc).__name__}: {exc}",
            prompt_sha256=prompt_digest,
            response_schema_sha256=schema_digest,
            advice_sha256=advice_digest,
            provider=provider,
            model_id=model_id,
            generated_at=utc_now(),
        )
        record = _AnalysisBriefGenerationRecord(receipt=receipt)

    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            publish_bytes_write_once(str(path), canonical_json_bytes(record))
        except FileExistsError:
            persisted = _load_record(path)
            if persisted != record:
                raise ValueError(
                    "concurrent AnalysisBrief generation produced a different record"
                ) from None
            record = persisted
    return record.brief, record.receipt
