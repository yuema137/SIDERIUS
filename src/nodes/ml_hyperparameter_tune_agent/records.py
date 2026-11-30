"""Tuner RECORDS — construction, classification and the one persist seam.

Step 07 PR 07b, C7 (operator scope amendment): moved VERBATIM out of
``ml_hyperparameter_tune_agent.py``. Zero behaviour change; the REC goldens and
the differential oracle are the evidence.

What belongs here: every ``ExperimentRecord`` a round can produce — success,
skip, resource-admission refusal, execution failure, scoring refusal — plus the
status vocabulary they share, the failure classification that chooses between
them, and the single ``_emit_record`` validate/persist seam.
The pure caught-failure builder is delegated to ``attempt_failure_record``.

One seam, deliberately: a second record builder that "just differs slightly at
this call site" is how status vocabularies drift apart, and the resume path
reads exactly what this module wrote.
"""

import hashlib
import os
import time
from typing import Any

from pydantic import BaseModel, ConfigDict

from agent.llm_bridge import LLM_PROVIDER_TRANSPORT_ERRORS
from agent.schemas.hyperparam_tuning import (
    ExperimentRecord,
    HyperparamTuningOutput,
)
from agent.schemas.ordering import OrderingObservation, ResolvedOrdering
from agent.skills.evaluate_time_skill.wrapper import _aggregate_inference_file_timings
from agent.skills.evaluate_vram_skill.evidence import preflight_memory_fields
from core.checkpoint_selection import CheckpointSelection
from core.durable_io import publish_json_atomically
from core.record_encoding import encoded_record, model_record_value
from core.record_role import AttemptRole
from core.run_invariants import (
    RunInvariants,
    ensure_run_invariants,
    validate_stamped_invariants,
)
from core.runtime_control.admission import ADMISSION_REASONS, RESOURCE_REJECTIONS
from core.runtime_control.failure_attribution import may_recommend_resource_reduction
from core.scientific_authority import ScientificAuthority
from core.target_standardization import TargetStandardization
from execute_tools.deliverable_spec import (
    DeliverableNaming,
    default_deliverable_naming,
)
from execute_tools.evaluation_aggregation import is_measured_infeasibility
from execute_tools.evaluation_child import evaluation_record_fields
from execute_tools.evaluation_metric import (
    NotScoreableError,
)
from execute_tools.health_checks.candidate_eligibility import formal_validity_of
from execute_tools.trained_model_artifact import (
    TrainedModelEmissionContext,
    TrainingArtifactCandidate,
    emit_trained_model_artifact,
)
from execute_tools.training_history import (
    TrainingResults,
    TrainingResultsContractError,
    interpret_training_results,
)

# --- node-local, one-way (Step 07 PR 07b, C7d) -------------------------------
from nodes.ml_hyperparameter_tune_agent.attempt_failure_record import (
    _build_attempt_failure_record as _build_attempt_failure_record,
)

# `finalize_run_output` below assembles the run's output, so it consumes the
# policy that selects the best records and the feedback the next agent reads.
# records -> policy, feedback (both leaves); runtime -> records. Still acyclic,
# and enforced by tests/unit/nodes/test_node_public_boundary.py.
from nodes.ml_hyperparameter_tune_agent.contracts import (
    INFEASIBLE_FAILURE_TYPE,
    AdmissionOutcome,
    AttemptExecution,
    AttemptIdentity,
    PreparedAttempt,
    RunBindings,
    RunExitSnapshot,
    TrainingOutcome,
    completes_round,
    is_infeasible_outcome,
    next_infeasible_streak,
)
from nodes.ml_hyperparameter_tune_agent.feedback import (
    _build_formal_validity_feedback,
    _build_gate_exhaustion,
    _build_trial_validity_feedback,
    _render_gate_exhaustion_log_line,
)
from nodes.ml_hyperparameter_tune_agent.parameter_rule_receipts import (
    attach_attempt_receipts,
)
from nodes.ml_hyperparameter_tune_agent.policy import (
    _compute_termination_state,
    _json_safe_reference,
    _select_best_records,
)
from workflows.evaluation_selection import selection_metric
from workflows.task_composition import active_composition_fingerprint


def _trained_model_artifact_ref(
    bindings: RunBindings,
    prepared: PreparedAttempt,
    trained: TrainingOutcome,
):
    """Emit the standard artifact when the run declared complete inference semantics."""

    model_io = bindings.run_model_io
    if model_io is None or model_io.inference is None:
        return None
    composition_fingerprint = active_composition_fingerprint()
    task_data_path = bindings.run_task_data_path
    forward_contract = bindings.run_forward_contract
    if composition_fingerprint is None or task_data_path is None or forward_contract is None:
        raise ValueError(
            "standard trained-model emission requires composed task, data-path, and forward authorities"
        )
    raw_candidate = (trained.train_status or {}).get("trained_model_candidate")
    if raw_candidate is None:
        raise ValueError(
            "training declared historical-inference semantics but produced no certified model candidate"
        )
    candidate = TrainingArtifactCandidate.model_validate(raw_candidate)
    from execute_tools.task_data_path import content_identity, registered_content_identity
    from ml_models.plugin_binding import active_run_model_plugins

    task_content_identity = registered_content_identity(
        task_data_path.task_data_path_id
    ) or content_identity(task_data_path)
    # ``content_identity`` is the task-data-path authority's host-independent
    # qualified identity, not a bare digest.  The model artifact needs a fixed
    # SHA-256 field, so hash that complete authoritative value instead of
    # parsing its implementation-specific spelling or rereading source here.
    task_content = hashlib.sha256(task_content_identity.encode("utf-8")).hexdigest()
    configured_ref = "run-scoped-model-plugin"
    binding = active_run_model_plugins()
    if binding is not None:
        matched = next(
            (
                plugin
                for plugin in binding.plugins
                if plugin.model_type == candidate.model_type
                and plugin.content_sha256 == candidate.model_plugin_sha256
            ),
            None,
        )
        if matched is not None:
            configured_ref = matched.configured_ref
    return emit_trained_model_artifact(
        candidate,
        TrainedModelEmissionContext(
            workspace=bindings.workspace,
            run_name=bindings.run_name,
            # The tuner input exposes the upstream candidate identity but not
            # a separate workflow-iteration ID.  Keep those semantics distinct
            # instead of duplicating candidate_id under two field names.
            iteration_id=f"tuner-run:{bindings.run_name}",
            candidate_id=bindings.agent_input.candidate_id,
            experiment_id=prepared.exp_id,
            model_io_contract=model_io,
            forward_contract=forward_contract,
            dataset_profile=bindings.run_profile.to_wire(),
            task_data_path_id=task_data_path.task_data_path_id,
            task_data_path_content_sha256=task_content,
            task_composition_fingerprint=composition_fingerprint,
            plugin_configured_ref=configured_ref,
        ),
    )


def _may_advise_resource_reduction(status: dict) -> bool:
    """Whether a failed phase's attribution authorises shrink advice.

    The task layer decides what the authority *says*; the generic runtime
    layer decides whether there is any. This reads the second, so a
    contention-caused OOM cannot reach the planner as a reason to shrink
    a candidate that was the right size — the V19 failure.

    Absent attribution means ``unknown``: every record written before
    B-C3b, and any failure the runtime declined to classify. The default
    is therefore False. A missing verdict costs one piece of feedback; a
    wrong one costs a scientific conclusion.

    Authority is read through ``may_recommend_resource_reduction`` rather
    than by testing the attribution string, so an outcome added to the
    vocabulary later cannot silently inherit it here.
    """
    attribution = (status.get("failure_attribution") or {}).get("attribution")
    return may_recommend_resource_reduction(attribution or "unknown")


#: The sandbox's HOST-RAM exhaustion status (Step 11 C2, F-11-1).
#:
#: Produced at three sites in ``core/sandbox_executor.py`` — training
#: (:1654), inference (:1923) and scoring (:2116) — whenever a child's
#: ``CalledProcessError`` matches ``_is_oom_failure``. Named here so the
#: consumer side has ONE authority to agree with the producer on, rather
#: than a fourth string literal.
HOST_RAM_OOM_STATUS = "oom_host_ram"


def _validation_time_s(training_results: TrainingResults | None) -> float | None:
    """The validation seconds folded inside ``train_time_s``, or ``None``.

    F-SCANE-3. ``train_engine_sandbox`` has always summed
    ``validation_seconds`` per epoch and subtracted it from the training
    ACTUAL, but the split reached only the calibration store: no LLM-facing
    surface carried it, and ``training_history`` — where it lives — is
    planner-hidden. This lifts the SUM out of that container so the record's
    ``timing`` block, which the planner does read, carries the term.

    ``None`` rather than ``0.0`` when the producer recorded no split. The two
    are different facts: "this attempt ran no validation pass / predates the
    field" versus "the pass took no measurable time", and collapsing them
    would let a legacy record read as a zero-cost validation.
    """
    if training_results is None:
        return None
    history = training_results.history
    if history is None or history.validation_seconds is None:
        return None
    return round(sum(history.validation_seconds), 1)


def is_execution_failure(status: dict) -> bool:
    """Did a GPU phase's subprocess FAIL? (Step 11 C2, F-11-1.)

    The tuner used to ask ``status.get("status") == "error"`` directly, so
    a host-RAM OOM — a DIFFERENT status the sandbox has produced since the
    2026-04-20 incident — fell through every failure branch and was
    treated as a normal outcome. Nothing read it: repo-wide, every other
    occurrence of the string was the message text or a comment.

    This is deliberately a two-member predicate and NOT a new taxonomy.
    ``F-11-9`` records five OOM matchers with different vocabularies;
    consolidating them is an explicit Step-11 non-goal.

    **Why the resulting record carries no ``_oom`` suffix, by design**
    (Q-11-3 = A). The failure record's status is chosen by
    :func:`_is_cuda_oom` over the message, which is DEVICE-OOM only, so a
    host OOM produces ``error_training`` / ``error_inference``. The
    planner's "OUT-OF-MEMORY NOT ATTRIBUTED" note is gated on
    ``str(status).endswith("_oom")`` (`agent/prompts.py:1265-1270`), so it
    does not render and **planner-facing prompt bytes do not change**. A
    host-RAM ceiling is not evidence about model capacity; routing it into
    that note is arguably better science and is recorded as named debt
    that is explicitly not Step 11's.
    """
    return status.get("status") in ("error", HOST_RAM_OOM_STATUS)


#: Per-phase wording that is NOT shared. Everything else about a training
#: and an inference failure record is the same algorithm; these three
#: strings are the only real difference, and keeping them in one table
#: is what makes the shared builder honest rather than a near-miss.
_PHASE_FAILURE_TEXT: dict[str, dict[str, str]] = {
    "training": {
        "label": "Training",
        "status_ok": "error_training",
        "status_oom": "error_training_oom",
        "plain_memory": "Fix the error before retrying this config.",
    },
    "inference": {
        "label": "Inference",
        "status_ok": "error_inference",
        "status_oom": "error_inference_oom",
        "plain_memory": "Fix the inference error before retrying.",
    },
}


def _build_execution_failure_record(
    status: dict,
    *,
    phase: str,
    exp_id: str,
    model_type: str,
    file_index: Any,
    record_params: dict,
    expert_advice_str: str,
    hypothesis: str,
    round_index: int,
    attempt_in_round: int,
) -> dict:
    """The record written when a GPU phase's subprocess fails (B-C4a0 E1).

    One builder for training and inference. They were two copies of the
    same algorithm — read the message, classify the OOM, truncate to 500
    characters, ask `_oom_memory_wording` whether the failure may be
    blamed on the candidate, assemble the same eight keys — and the
    copies had already drifted: the OOM test existed in two spellings
    until B-C3b's pyright repair.

    `phase` selects the wording and the status pair, and enables the
    inference-only silent-training-crash re-route. It is deliberately a
    parameter rather than two functions, because the thing worth having
    in one place is the *shared* algorithm, not the differences.

    Pure: builds and returns a dict. Validation, evidence stamping and
    persistence belong to `_emit_record`.
    """
    text = _PHASE_FAILURE_TEXT[phase]
    error_msg = status.get("message", f"Unknown {phase} error")
    is_oom = _is_cuda_oom(error_msg)
    # Truncate long tracebacks — keep last 500 chars for the LLM
    short_msg = error_msg[-500:] if len(error_msg) > 500 else error_msg

    # Phase 6.7 Fix 3 — an inference subprocess that fails because the
    # trainer-side sentinel was missing carries the ``error_training:``
    # prefix (raised by ``inference_single._assert_training_sentinel``).
    # That is a *training* failure surfaced through the inference
    # subprocess, so the category is re-routed and the planner sees the
    # real cause instead of "inference crashed for mysterious reasons".
    # ``execute_training``'s silent-crash check catches the same
    # condition upstream when the process exited 0.
    if phase == "inference" and "error_training:" in error_msg:
        status_tag = "error_training"
        conclusion = f"Training crashed silently (detected at inference preflight): {short_msg}"
        discovery = (
            f"Training subprocess returned 0 but produced no checkpoint sentinel: {short_msg}"
        )
        memory_update = (
            "Silent training crash — investigate the trainer logs for a "
            "post-save segfault, OOM-kill, or GPU watchdog. Do not retry "
            "blindly until the root cause is identified."
        )
    elif is_oom:
        status_tag = text["status_oom"]
        conclusion = f"{text['label']} failed: {short_msg}"
        # B-C3b: only a MEASURED candidate-capacity verdict may ask for a
        # smaller config.
        discovery, memory_update = _oom_memory_wording(status, phase=phase)
    else:
        status_tag = text["status_ok"]
        conclusion = f"{text['label']} failed: {short_msg}"
        discovery = f"{text['label']} crashed: {short_msg}"
        memory_update = text["plain_memory"]

    return {
        "exp_id": exp_id,
        "status": status_tag,
        "model_type": model_type,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "file_index": file_index,
        "params": record_params,
        "denoising_score": None,
        "memory": {
            "expert_advice_followed": expert_advice_str,
            "hypothesis": hypothesis,
            "conclusion": conclusion,
            "discovery": discovery,
            "memory_update": memory_update,
            "round_index": round_index,
            "attempt_in_round": attempt_in_round,
        },
    }


def _is_cuda_oom(message: str) -> bool:
    """The tuner's own device-OOM test, kept in one place."""
    return "CUDA out of memory" in message or "OutOfMemoryError" in message


def _interpret_training_status(
    train_status: dict,
    *,
    expected_validation: bool,
    expected_checkpoint_selection: CheckpointSelection | None = None,
    expected_target_standardization: TargetStandardization | None = None,
) -> tuple[dict, TrainingResults]:
    """Step 07a — the tuner's typed training-results boundary (design §3.4a, §3.5).

    Applies :func:`interpret_training_results` — the ONE validation site of the
    trainer→tuner contract — to a SUCCESSFUL training status, where the
    expectation is known: ``expected_validation`` is ``eval_sample_set is not
    None`` for the attempt. A contract violation (schema-invalid
    ``training_history``, R2 ≠ ``loss_history``, ``final_loss`` ≠ last R2, or
    an EXPECTED R3 that did not arrive) is converted into the EXISTING
    training-failure status shape (``status="error"``, an ``error_training:``
    message) so the orchestrator's pre-existing ``error`` branch records it
    through :func:`_build_execution_failure_record` (phase ``training`` →
    ``error_training``) — never a success record with
    ``validation_state="absent"``. ``run()`` gains a sequencing call, not a
    branch.

    A non-success status passes through untouched with the honest
    "no results" interpretation (``legacy_payload={}``, ``history=None``,
    ``history_state="absent"``) — exactly what ``train_status.get("results",
    {})`` meant before 07a on those paths (they never consume it).

    Returns:
        ``(train_status, results)`` — the (possibly rewritten) status and the
        typed results whose ``legacy_payload`` is EXACTLY the legacy keys that
        feed the reflect merge and the record.
    """
    if train_status.get("status") != "success":
        return train_status, TrainingResults(
            legacy_payload={}, history=None, history_state="absent"
        )
    try:
        results = interpret_training_results(
            train_status.get("results", {}),
            expected_validation=expected_validation,
            expected_checkpoint_selection=expected_checkpoint_selection,
            expected_target_standardization=expected_target_standardization,
        )
    except TrainingResultsContractError as exc:
        rewritten = {
            **train_status,
            "status": "error",
            "error_type": "training_results_contract",
            "message": f"error_training: training results contract violated: {exc}",
        }
        print(f"--- Training results contract violated ---\n{exc}")
        return rewritten, TrainingResults(legacy_payload={}, history=None, history_state="absent")
    return train_status, results


#: Frozen B-C4a0 C3 vocabulary. `skipped_resource_admission` means the
#: ENVIRONMENT did not permit starting the phase. It is deliberately not
#: `skipped_time_risk`, which already carries three distinct meanings
#: (guardrail, in-subprocess rejection, time gate) and feeds five
#: time-factor consumers — a fourth producer would pollute statistics
#: that mean something else. Like `gpu_contention` in §B-C3, it says
#: nothing about the candidate and carries no authority to shrink it.
RESOURCE_ADMISSION_STATUS = "skipped_resource_admission"
#: An INFRASTRUCTURE condition, not a resource verdict (V20 attempt 2).
#:
#: The status used to be `skipped_resource_admission` for all three reasons
#: below. `reason_code` did distinguish them, but the top-level status read
#: as "the candidate was refused for resources" — and V20 attempt 2 wrote
#: 15 such records while the GPU sat at 1.6 of 32.6 GiB, because the
#: measurement WORKER had failed. An auditor reading those records would
#: conclude the campaign hit resource limits.
#:
#: Deliberately one extra status, not a new taxonomy: the reason vocabulary
#: is unchanged and still carries the detail.
INFRASTRUCTURE_FAILURE_STATUS = "skipped_infrastructure_failure"
RESOURCE_ADMISSION_REASONS = ADMISSION_REASONS
#: F-SCANF-2 — the LLM PROVIDER channel failed: an API/network/timeout error
#: reaching the planner or the reflector. NOT an admission reason (it is
#: deliberately absent from ``RESOURCE_ADMISSION_REASONS`` above, so
#: ``_build_resource_admission_record`` still refuses it), but it resolves
#: through the SAME reason -> status map, because "which statuses mean
#: infrastructure" must have one answer.
LLM_PROVIDER_FAILURE_REASON = "llm_provider_unavailable"
#: reason_code -> top-level status. Only a genuine headroom verdict may
#: claim a resource refusal; everything else is infrastructure.
_STATUS_FOR_REASON = {
    reason: (
        RESOURCE_ADMISSION_STATUS
        if reason in RESOURCE_REJECTIONS
        else INFRASTRUCTURE_FAILURE_STATUS
    )
    for reason in ADMISSION_REASONS
}
_STATUS_FOR_REASON[LLM_PROVIDER_FAILURE_REASON] = INFRASTRUCTURE_FAILURE_STATUS


class AttemptFailureDisposition(BaseModel):
    """Whose failure a caught attempt exception is (F-SCANF-2).

    ``INFRASTRUCTURE_FAILURE_STATUS`` and its reason vocabulary existed and
    were correctly designed, but the map only covered resource-admission
    reasons, and its only callers were the admission path. A grep of this
    module for ``LLMError``, ``llm_error``, ``APIError`` or ``provider``
    returned ZERO matches — so an LLM or provider outage was recorded with
    ``status: "error"``, ``counts_toward_attempt_budget: True``, and a memory
    narrative instructing the planner "Do not repeat the failing configuration
    unchanged". A provider timeout reached the model as a verdict on the
    candidate. That violates frozen ``D-FAIL-1``/``D-FAIL-5``: an
    infrastructure failure must not consume scientific opportunity, and this
    is the REPORTING half of that rule.

    Scope, stated so it is not over-read: this decides the RECORD — its
    status, its budget accounting and the narrative the next planner reads.
    It does not change the attempt loop's control flow. Whether a provider
    outage should also be RETRIED into the same scientific opportunity is
    ``D-FAIL-2``'s accounting half, which lives in ``run()``'s retry
    structure and is not settled here.

    Attributes:
        status: The record's top-level status.
        failure_type: The typed classification, from the existing
            ``_classify_attempt_failure`` authority — never re-derived here.
        reason_code: The infrastructure reason, or ``None`` for a genuine
            candidate failure.
        counts_toward_attempt_budget: Whether this attempt spent scientific
            opportunity.
    """

    model_config = ConfigDict(frozen=True)

    status: str
    failure_type: str
    reason_code: str | None
    counts_toward_attempt_budget: bool

    def memory_narrative(
        self, *, failure_stage: str, failure_reason: str, record_params: dict
    ) -> dict[str, str]:
        """The conclusion / discovery / memory_update the next planner reads.

        The candidate-failure wording is UNCHANGED, byte for byte: a real
        code bug, schema violation or OOM must still teach exactly what it
        taught before. Only the infrastructure branch is new, and it says
        what the resource-admission builder's wording says one channel over —
        that nothing about the candidate was established.

        Returns the three keys in their existing order, so the record's
        ``memory`` key order is unchanged; the infrastructure branch appends
        ``reason_code``, mirroring where ``_build_skip_record`` places its
        ``memory_extra``.
        """
        if self.reason_code is None:
            return {
                "conclusion": f"Attempt failed during {failure_stage}: {failure_reason}",
                "discovery": (
                    f"{self.failure_type} in {failure_stage}; proposed_config={record_params}"
                ),
                "memory_update": (
                    "Do not repeat the failing configuration unchanged. "
                    f"Correct the {failure_stage} failure before retrying."
                ),
            }
        return {
            "conclusion": (
                f"Not started or not completed: the LLM PROVIDER call failed during "
                f"{failure_stage} ({self.failure_type}: {failure_reason}). This is an "
                f"infrastructure condition and says NOTHING about the candidate — it "
                f"was never judged."
            ),
            "discovery": (
                f"{self.failure_type} in {failure_stage} — a provider-channel failure, "
                f"NOT evidence about proposed_config={record_params}."
            ),
            "memory_update": (
                "Do NOT change the configuration in response to this. The provider "
                "call failed; no scientific conclusion may be drawn from this attempt."
            ),
            "reason_code": self.reason_code,
        }


def classify_attempt_failure_disposition(
    exc: BaseException, *, failure_type: str
) -> AttemptFailureDisposition:
    """Decide whether ``exc`` is the candidate's failure or the environment's.

    ``failure_type`` is passed in rather than computed, because the
    classifier that produces it lives in ``runtime``, which imports THIS
    module — deriving it here would close the one-way module graph into a
    cycle. The status vocabulary and the reason -> status map live here, so
    the DISPOSITION does too.

    Args:
        exc: The exception the attempt loop caught.
        failure_type: The existing ``_classify_attempt_failure`` verdict.

    Returns:
        The typed disposition. Anything that is not a declared provider
        transport failure keeps the pre-existing candidate-failure posture
        exactly: ``status="error"``, budget consumed.
    """
    if isinstance(exc, LLM_PROVIDER_TRANSPORT_ERRORS):
        return AttemptFailureDisposition(
            status=_STATUS_FOR_REASON[LLM_PROVIDER_FAILURE_REASON],
            failure_type=failure_type,
            reason_code=LLM_PROVIDER_FAILURE_REASON,
            counts_toward_attempt_budget=False,
        )
    return AttemptFailureDisposition(
        status="error",
        failure_type=failure_type,
        reason_code=None,
        counts_toward_attempt_budget=True,
    )


def _build_skip_record(
    *,
    status: str,
    exp_id: str,
    model_type: str,
    file_index: Any,
    record_params: dict,
    expert_advice_str: str,
    hypothesis: str,
    round_index: int,
    attempt_in_round: int,
    conclusion: str,
    discovery: str,
    memory_update: str,
    memory_extra: dict[str, Any] | None = None,
) -> dict:
    """A record for an attempt that was skipped before it ran (B-C4a0 E2).

    The three inline skip paths — schema violation, VRAM gate, time gate
    — were the same eight-key shape over the same nine-field identity
    block, differing only in three strings and a few optional memory
    fields. `memory_extra` is applied before the position stamps so the
    resulting key order matches what each site produced inline.

    Pure. Persistence is `_emit_record`'s job.
    """
    memory: dict[str, Any] = {
        "expert_advice_followed": expert_advice_str,
        "hypothesis": hypothesis,
        "conclusion": conclusion,
        "discovery": discovery,
        "memory_update": memory_update,
    }
    if memory_extra:
        memory.update(memory_extra)
    memory["round_index"] = round_index
    memory["attempt_in_round"] = attempt_in_round
    return {
        "exp_id": exp_id,
        "status": status,
        "model_type": model_type,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "file_index": file_index,
        "params": record_params,
        "denoising_score": None,
        "memory": memory,
    }


def _build_resource_admission_record(
    *,
    resource_type: str,
    reason_code: str,
    detail: str,
    exp_id: str,
    model_type: str,
    file_index: Any,
    record_params: dict,
    expert_advice_str: str,
    hypothesis: str,
    round_index: int,
    attempt_in_round: int,
    admission_evidence: dict | None = None,
) -> dict:
    """The record for a phase the environment would not admit (B-C4a0 C3).

    **No production caller yet — emitting this is B-C4.** The typed
    surface exists now so the boundary is in place before the decision
    that uses it, rather than being invented alongside it.

    The wording states what it is *not*: a refusal here is an
    infrastructure condition, and reading it as evidence about the
    candidate is the V19 mistake in a different coordinate.
    """
    if reason_code not in RESOURCE_ADMISSION_REASONS:
        raise ValueError(
            f"unknown admission reason_code {reason_code!r}; "
            f"expected one of {RESOURCE_ADMISSION_REASONS}"
        )
    record = _build_skip_record(
        status=_STATUS_FOR_REASON[reason_code],
        exp_id=exp_id,
        model_type=model_type,
        file_index=file_index,
        record_params=record_params,
        expert_advice_str=expert_advice_str,
        hypothesis=hypothesis,
        round_index=round_index,
        attempt_in_round=attempt_in_round,
        conclusion=(
            f"Not started: the environment could not demonstrate headroom for this {resource_type} phase. {detail}"
            if reason_code == "environment_headroom_unproven"
            else (
                f"Not started: the {resource_type} MEASUREMENT could not be "
                f"established ({reason_code}), so no admission decision was "
                f"possible. This is an infrastructure condition and says "
                f"nothing about the candidate's size, speed or capacity. "
                f"{detail}"
            )
            if reason_code != "insufficient_headroom"
            else (
                f"Skipped before starting: the environment did not permit this "
                f"{resource_type} phase ({reason_code}). {detail}"
            )
        ),
        discovery=(
            "This is a statement about the machine at this moment, NOT about "
            "the candidate. It is not evidence that the model was too large."
        ),
        memory_update=(
            "Resource admission refused the phase. Do NOT reduce model "
            "capacity, batch size or segmentation size in response to it."
        ),
        memory_extra={
            "resource_type": resource_type,
            "reason_code": reason_code,
            "admission_evidence": admission_evidence or {},
        },
    )
    # B-C4c budget rule (operator, 2026-08-02): planning, pre-flight and
    # admission really ran, so the attempt slot really was used. Not
    # consuming it risks an unbounded retry loop while the device stays
    # busy. Consuming a control-flow budget is NOT blaming the
    # candidate — the same decoupling `gpu_contention` relies on — so
    # this is deliberately not a completed round and not a failure.
    record["counts_toward_attempt_budget"] = True
    record["counts_toward_completed_rounds"] = False
    return record


def _attach_ordering(record: dict, ordering: ResolvedOrdering) -> None:
    """Map selected attempt configuration to its nine existing record fields."""
    record["proposed_order_strategy"] = ordering.proposed_strategy
    record["proposed_file_order"] = ordering.proposed_file_order
    record["ordering_proposal_rejected"] = ordering.proposal_rejected
    record["ordering_proposal_rejection_reason"] = ordering.proposal_rejection_reason
    record["override_order_strategy"] = ordering.override_strategy
    record["override_file_order"] = ordering.override_file_order
    record["resolved_order_strategy"] = ordering.resolved_strategy
    record["resolved_file_order"] = ordering.resolved_file_order
    record["ordering_resolution_source"] = ordering.resolution_source


def _emit_record(
    sandbox,
    record: dict,
    *,
    status: dict | None = None,
    candidate_id: str | None = None,
    experiment_arm: str | None = None,
    ordering: ResolvedOrdering | None = None,
    ordering_observation: OrderingObservation | None = None,
    attempt_role: AttemptRole | None = None,
) -> None:
    """Stamp evidence, validate, persist — in that order (B-C4a0 E3/E4).

    Every `save_record` in this module must be preceded by
    `ExperimentRecord.model_validate` on the same dict: one unvalidated
    write makes the whole iteration unresumable (`core/resume.py`
    rejects the run_output it cannot parse). That pairing was a
    convention repeated at nine sites; here it is structural.

    `status` is the executor's result dict when there is one. It is the
    single seam through which runtime evidence reaches a record, so a
    later admission refusal has exactly one place to attach its own.
    Passing `None` — the default, and what every non-executor path does
    today — stamps nothing, which is what those paths do now.

    Current producers supply attempt-local selection and an explicit observation,
    including refusals. Older direct callers may omit both. This seam neither
    resolves selection nor interprets a missing argument as current absence.
    """
    if attempt_role is not None:
        record["attempt_role"] = attempt_role
        if attempt_role != "unresolved":
            record["is_trial"] = attempt_role == "trial"
    state = getattr(sandbox, "gpu_execution", None)
    if state is not None and state.receipts:
        record["gpu_execution"] = [receipt.model_dump(mode="json") for receipt in state.receipts]
    if status is not None:
        _attach_runtime_evidence(record, status)
    if ordering is not None:
        _attach_ordering(record, ordering)
    if ordering_observation is not None:
        record["ordering_observation"] = ordering_observation.model_dump()
    # V21 PR E: the candidate's observational identity is stamped at this
    # single validate-and-persist seam so no record-construction site can
    # forget it. None stays None — never synthesised (O-E-4/O-E-5).
    record["candidate_id"] = candidate_id
    # Step 11 C8 / R-11-9 — the composed run's identity, stamped HERE for
    # exactly the reason above: nine construction sites, one place that
    # cannot be bypassed. `None` for an un-composed run, which leaves every
    # legacy record byte-identical, and is precisely the state the ingress
    # validator refuses to treat as agreement for a COMPOSED run.
    record["task_composition_fingerprint"] = active_composition_fingerprint()
    # arXiv U1 (#254) — the experiment-arm label, at the same seam and for
    # the same reason. Unlike the two stamps above it is written ONLY when
    # the run is labelled: an unlabelled run's on-disk record then carries no
    # key at all (byte-identical to pre-U1), which is exactly the state the
    # ingress validator reads as "unstamped" — readable by an unlabelled
    # run, refused by a labelled one. Every emission site passes the value
    # explicitly (the candidate_id precedent); a site that omits it would
    # emit a record its own labelled run refuses at the next resume.
    if experiment_arm is not None:
        record["experiment_arm"] = experiment_arm
    attach_attempt_receipts(record)
    ExperimentRecord.model_validate(record)
    sandbox.save_record(record)


def _attach_runtime_evidence(record: dict, status: dict) -> None:
    """Carry the executor's bounded evidence and its verdict onto a record.

    Both keys are optional: absent evidence means it was not captured,
    never that the device was idle, and an absent verdict means
    ``unknown``, never that the candidate was at fault.

    One helper owns evidence attachment for both failure sites and keeps
    those branches out of ``run()``. This preserves a reviewable boundary;
    Pyright's complexity limits apply in basic as well as strict mode.
    """
    for key in ("gpu_evidence", "failure_attribution"):
        value = status.get(key)
        if value is not None:
            record[key] = value


def _oom_memory_wording(status: dict, *, phase: str) -> tuple[str, str]:
    """``(discovery, memory_update)`` for a MEASURED out-of-memory.

    One place decides what an OOM tells the planner, for both the
    training and the inference site, so the two cannot drift apart and
    the rule can be tested without standing up a whole agent run.

    Authority comes from the runtime's verdict. Only a measured
    candidate-capacity failure — one that would not have fitted with the
    whole device to itself — may ask for a smaller config. Everything
    else says so explicitly rather than staying silent: the agent can
    still SEE the OOM in memory, and silence lets it infer the shrink
    instruction the measurement refused to support.
    """
    if _may_advise_resource_reduction(status):
        if phase == "inference":
            return (
                "CUDA OOM during inference — reduce batch_size or model size.",
                "Inference OOM — the model trained but can't infer. Try smaller batch.",
            )
        return (
            "CUDA OOM — reduce model size, batch_size, or segmentation_size.",
            "This config exceeds GPU memory. Try smaller architecture.",
        )
    where = " during inference" if phase == "inference" else ""
    return (
        f"CUDA OOM{where}, but the measurement does NOT attribute it to this config "
        f"({_attribution_reason(status)}). This is not evidence that the model was "
        "too large.",
        "OOM not attributed to this config. Do NOT reduce model capacity, batch "
        "size or segmentation size in response to it.",
    )


def _attribution_reason(status: dict) -> str:
    """The runtime's own sentence for why, for the planner to read."""
    payload = status.get("failure_attribution") or {}
    outcome = payload.get("attribution") or "unknown"
    reason = payload.get("reason") or "no attribution was recorded for this failure"
    return f"{outcome}: {reason}"


def _build_denoised_filename(
    *,
    model_type: str,
    run_name: str,
    exp_id: str,
    input_identity: int,
    base_dir: str,
    naming: DeliverableNaming | None = None,
) -> str:
    """Construct the absolute path to a denoised HDF5 artefact.

    Introduced by Bug A fix (PR #101 Gate 2 forensic, 2026-07-15). The
    inline closure at the round-scoring site previously returned a bare
    filename; downstream consumers that use the string verbatim
    (``HealthCheckContext.get_denoised_path`` per the peek helper's path
    contract in ``execute_tools/health_checks/_peek.py:20-24``) then
    failed to open the file at CWD. Extracting the construction to a
    module-level helper makes it unit-testable in isolation without
    standing up the full tuner loop.

    Args:
        model_type: Plugin model identifier (e.g. ``wavenet``).
        run_name: Chain-level run name (pins the workspace scope).
        exp_id: Per-round experiment id.
        input_identity: Opaque integer identity of the input this deliverable
            answers (0-19 for TIDMAD's validation files). Named for what the
            framework holds, not for how the naming capability renders it —
            Step 12 / PR-12d seam E.
        base_dir: Sandbox output directory (usually
            ``TidmadSandbox.base_dir`` — the abspath of the run
            workspace). ``os.path.join(base_dir, absolute_filename)`` is
            safe because ``os.path.join`` discards the base when the
            right-hand side is absolute, so upstream code paths that
            still prepend ``data_dir`` are unaffected.
        naming: Step 05c — the run's deliverable naming authority. The
            production caller threads the run's spec; ``None`` resolves the
            shipped TIDMAD default, which is what every legacy caller and
            every existing test gets. Optional rather than required
            precisely so this function's keyword-only contract is unchanged
            for them.

    Returns:
        Absolute path to the denoised HDF5 file, joinable and openable
        by any caller that receives it verbatim.
    """
    resolved = naming if naming is not None else default_deliverable_naming()
    filename = resolved.name(
        model_type=model_type,
        run_name=run_name,
        exp_id=exp_id,
        input_identity=input_identity,
    )
    return os.path.join(base_dir, filename)


def _build_scoring_failure_record(
    exc: Exception,
    *,
    exp_id: str,
    model_type: str,
    file_index: int,
    record_params: dict[str, Any],
    timing: dict[str, Any],
    expert_advice_str: str,
    hypothesis: str,
    round_index: int,
    attempt_in_round: int,
) -> dict[str, Any]:
    """The ``error_scoring`` record for a scoring-phase failure (V8 Domain 2a).

    Extracted from ``run()``'s scoring ``except`` (Step 06 C2) so that the
    ONE new scoring outcome — a deliverable REFUSED by the metric's
    scoreability contract, carried as :class:`NotScoreableError` — can be
    described honestly without adding a branch to ``run()``, which sits at
    pyright's complexity ceiling (see the ``PlanOverridesError`` note in the
    outer handler). Behaviour for every other exception is byte-identical to
    the inlined dict it replaces.

    Both outcomes share ``status="error_scoring"``: no score was produced and
    the attempt terminated before any gate evidence (the status's documented
    meaning, ``health_feedback.PRE_GATE_ERROR_STATUSES``). They differ in what
    the planner is told: a crash inside the scorer versus a deliverable that
    never reached the scorer, named requirement by requirement.

    #1527: a refusal whose only failures are measured constraint violations
    (``is_measured_infeasibility``) carries ``failure_type="infeasible"``. It
    is a judged outcome, so the attempt loop completes the round on it instead
    of retrying (``AttemptSignal.COMPLETE_ROUND``).
    """
    evidence = getattr(exc, "evaluation_result", None)
    infeasible = evidence is not None and is_measured_infeasibility(evidence)
    if isinstance(exc, NotScoreableError):
        failures = exc.result.verdict.failures
        named = "; ".join(
            f"{f.requirement}"
            + (f"[file {f.input_identity}]" if f.input_identity is not None else "")
            + f": {f.detail}"
            for f in failures
        )
        short_named = named[-500:] if len(named) > 500 else named
        conclusion = (
            f"Deliverable not scoreable under {exc.result.verdict.contract_id!r} "
            f"(metric {exc.result.metric_id!r}); scoring did not run: {short_named}"
        )
        discovery = (
            "Training and inference completed but the produced deliverable failed the "
            f"metric's scoreability contract ({len(failures)} requirement(s) violated). "
            "No scorer arithmetic was reached."
        )
        memory_update = (
            "Not-scoreable deliverable — the checkpoint trained, but its output does not "
            "satisfy what the metric requires (missing file, channel, attrs or wrong "
            "storage dtype). Inspect the inference/output path before retrying this config."
        )
        failure_type = "not_scoreable"
        if infeasible:
            # #1295/#1527: every declared constraint was measured and at least
            # one was violated. The candidate is infeasible, not broken; it is
            # never selected, and the round ends on this judged outcome.
            discovery = (
                "Training, inference and scoring completed, but the result violates "
                "declared task constraints, so it is infeasible and cannot be selected."
            )
            memory_update = (
                "Infeasible candidate — it violates the task's declared constraints "
                "(see the conclusion). Change the configuration toward satisfying "
                "every constraint before optimizing the objective further."
            )
            failure_type = INFEASIBLE_FAILURE_TYPE
        elif any(f.requirement.startswith("constraint:") for f in failures):
            # A constraint could not be judged (no finite value, a failed
            # measurement) or another requirement failed beside it. That is
            # missing evidence, not infeasibility; the attempt is retried.
            discovery = (
                "Training and inference completed, but the evaluation could not judge "
                "every declared task constraint (see the conclusion), so the result is "
                "not scoreable and cannot be selected."
            )
            memory_update = (
                "Not-scoreable evaluation — a declared constraint had no finite measured "
                "value or another evaluation requirement failed. Inspect the measurement "
                "and evaluation path before retrying this config."
            )
    else:
        error_msg = f"{type(exc).__name__}: {exc}"
        short_msg = error_msg[-500:] if len(error_msg) > 500 else error_msg
        conclusion = f"Scoring crashed: {short_msg}"
        discovery = (
            f"Training and inference completed but scoring raised {type(exc).__name__}: {short_msg}"
        )
        memory_update = (
            "Scoring crash — training succeeded so the "
            "checkpoint may be reusable. Investigate the "
            "scoring path (anchor map, sample_set, file "
            "vector shape) before retrying this config."
        )
        failure_type = None
    record: dict[str, Any] = {
        "exp_id": exp_id,
        "status": "error_scoring",
        "model_type": model_type,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "file_index": file_index,
        "params": record_params,
        "denoising_score": None,
        "timing": timing,
        "memory": {
            "expert_advice_followed": expert_advice_str,
            "hypothesis": hypothesis,
            "conclusion": conclusion,
            "discovery": discovery,
            "memory_update": memory_update,
            "round_index": round_index,
            "attempt_in_round": attempt_in_round,
        },
    }
    if failure_type is not None:
        record["failure_stage"] = "scoring"
        record["failure_type"] = failure_type
    if isinstance(exc, NotScoreableError):
        # Step 06 C4 — the structured refusal, on the record (additive).
        record["metric_refusal"] = exc.result.model_dump(mode="json")
        if evidence is not None:
            record["evaluation_result"] = evidence.model_dump(mode="json")
        measurements = getattr(exc, "measurement_results", ())
        if measurements:
            record["measurement_results"] = [m.model_dump(mode="json") for m in measurements]
    return record


def _copy_seed_plugin(src: str, dst_dir: str) -> str:
    """Copy the seed plugin file into the run's plugin directory.

    The schema validator (``HyperparamTuningInput._validate_seed_plugin_path``)
    already checked that ``src`` exists and declares a matching
    ``PLUGIN_MODEL_TYPE`` — this helper just performs the file copy.

    When ``src`` and the destination resolve to the same file, the copy is
    skipped (avoids ``shutil.SameFileError``). Otherwise the destination is
    overwritten — when ``run_name`` is reused, the most recent caller's
    seed wins.

    See docs/run_scoped_plugins.md (Phase 3).
    """
    import shutil

    dst = os.path.join(dst_dir, os.path.basename(src))
    if os.path.abspath(src) == os.path.abspath(dst):
        return dst
    shutil.copy2(src, dst)
    return dst


def _validate_history_and_lock(
    workspace: str,
    run_invariants: RunInvariants,
    existing_history: list[dict[str, Any]],
    lock_was_present: bool,
    *,
    partition_count: int,
) -> None:
    """DS6b — ingress validation + deferred lock creation.

    On a lock-less workspace, every restored FINAL record's invariant stamps
    are checked BEFORE the lock is stamped (error records deliberately carry
    no stamps — DS5b — and are skipped), so a legacy workspace is never
    silently locked. A lock-present workspace was already validated at
    startup; its records were produced under that lock.

    Args:
        dataset: The run's dataset topology, from the run-bound
            ``DatasetProfile``. Step 05a: an unstamped legacy record is
            assumed to have been produced under the FULL scope, and "full"
            is only meaningful relative to *this run's* file count — reading
            it from the ambient TIDMAD singleton would validate a bound
            task's history against TIDMAD's twenty files. Required, not
            defaulted: a default here would silently restore that.
    """
    if not lock_was_present:
        for rec in existing_history:
            if rec.get("status") in {"success", "failed_mode_collapse"}:
                validate_stamped_invariants(
                    rec,
                    run_invariants,
                    full_scope=list(range(partition_count)),
                    source=f"workspace summary record {rec.get('exp_id') or '(no exp_id)'}",
                )
    ensure_run_invariants(workspace, run_invariants)


def _resume_progress(
    existing_history: list[dict[str, Any]],
    *,
    model_type: str,
    run_name: str,
) -> tuple[int, int]:
    """Return completed round count and the highest run-local attempt suffix.

    Baseline records can share the same summary history as tuner records. Their
    timestamp-like suffixes must not be interpreted as tuner attempt counters.
    """
    completed_round_indices = {
        (record.get("memory") or {}).get("round_index")
        for record in existing_history
        if completes_round(record) and (record.get("memory") or {}).get("round_index") is not None
    }
    attempt_prefix = f"{model_type}_{run_name}_"
    attempt_suffixes: list[int] = []
    for record in existing_history:
        exp_id = str(record.get("exp_id") or "")
        if not exp_id.startswith(attempt_prefix):
            continue
        suffix = exp_id.removeprefix(attempt_prefix)
        if suffix.isdigit():
            attempt_suffixes.append(int(suffix))
    return len(completed_round_indices), max(attempt_suffixes, default=0)


def _resume_infeasible_streak(
    existing_history: list[dict[str, Any]],
    *,
    max_rounds: int,
    attempts_per_round: int,
    attempts_per_formal_round: int,
) -> int:
    """Rebuild the #1527 consecutive measured-infeasible round count from records.

    A resumed run must brake where an uninterrupted one would. Tuner records
    carry ``memory.round_index`` and ``memory.attempt_in_round``; in history
    order, a new round starts when the index changes or the attempt number
    does not increase (a failed round is retried at the same index, and so is
    a round interrupted by the restart being resumed). Each round then:

    * holds a completing record: advance the streak by that outcome;
    * reached its attempt budget without one, or ended on a
      ``skipped_infrastructure_failure`` record (the live loop ends a round
      early on a terminal pre-phase infrastructure failure): it failed, which
      resets. An interrupted round that happens to end on such a record is
      also read as failed; that can only delay the brake, never advance it;
    * neither: it was interrupted, so the live loop never counted it and the
      streak is unchanged.

    The budget is ``attempts_per_formal_round`` for round index ``max_rounds``
    (the formal round) and ``attempts_per_round`` otherwise, as in ``run()``.
    """
    rounds: list[list[dict[str, Any]]] = []
    previous: tuple[int, int] | None = None
    for record in existing_history:
        memory = record.get("memory") or {}
        index, attempt = memory.get("round_index"), memory.get("attempt_in_round")
        if not isinstance(index, int) or not isinstance(attempt, int):
            continue
        if previous is None or index != previous[0] or attempt <= previous[1]:
            rounds.append([])
        rounds[-1].append(record)
        previous = (index, attempt)

    streak = 0
    for records in rounds:
        completing = [r for r in records if completes_round(r)]
        index = records[0]["memory"]["round_index"]
        budget = attempts_per_formal_round if index == max_rounds else attempts_per_round
        attempts = max(r["memory"]["attempt_in_round"] for r in records)
        if completing:
            streak = next_infeasible_streak(
                streak, round_infeasible=is_infeasible_outcome(completing[-1])
            )
        elif attempts >= budget or records[-1].get("status") == INFRASTRUCTURE_FAILURE_STATUS:
            streak = next_infeasible_streak(streak, round_infeasible=False)
    return streak


def publish_run_output(output_path: str, agent_output: HyperparamTuningOutput) -> None:
    """Persist ``run_output`` through the storage owner.

    Preserve non-finite evidence through the shared versioned strict JSON
    owner. Typed float paths distinguish it from missing values and strings.
    S2 / U5: serialise-first + atomic replace. ``run_output`` is the artifact
    the iteration manifest hashes, so a crash mid-write must leave either the
    previous file or the complete new one, never a truncated one that the next
    iteration's replay check then reports as a tamper.
    """
    safe_output = encoded_record(model_record_value(agent_output))
    publish_json_atomically(output_path, safe_output, indent=4)


def finalize_run_output(
    bindings: RunBindings,
    exit_snapshot: RunExitSnapshot,
) -> Any:
    """Build, validate and persist the run's output after the loop has ended.

    Moved VERBATIM out of ``run()``. It is the one phase with no loop-control
    exits at all — nothing here can ``break`` a round or ``continue`` an
    attempt — which is exactly why it extracts cleanly while the execution
    phases do not.

    Everything it reads is either a run-scoped binding or one of the nine
    end-of-loop facts in :class:`RunExitSnapshot`; the local names below are
    rebound so the moved body reads as it did inside ``run()``.
    """
    agent_input = bindings.agent_input
    sandbox = bindings.sandbox
    run_order = bindings.run_order
    run_name = bindings.run_name
    workspace = bindings.workspace
    file_index = bindings.file_index
    max_rounds = bindings.max_rounds
    model_type_setting = bindings.model_type_setting
    resolved_data_scope = bindings.resolved_data_scope
    trial_vram_budget = bindings.trial_vram_budget
    formal_vram_budget = bindings.formal_vram_budget
    trial_time_budget = bindings.trial_time_budget
    formal_time_budget = bindings.formal_time_budget
    started_at = bindings.started_at
    attempts_per_round_setting = bindings.attempts_per_round_setting
    attempts_per_formal_round_setting = bindings.attempts_per_formal_round_setting
    max_fail_rounds_setting = bindings.max_fail_rounds_setting
    formal_reference_score = bindings.formal_reference_score
    formal_reference_source = bindings.formal_reference_source
    resolved_skip_formal_threshold = bindings.resolved_skip_formal_threshold
    resolved_bypass_formal_threshold = bindings.resolved_bypass_formal_threshold
    health_checks_config_source = bindings.health_checks_config_source
    health_config_sha256 = bindings.health_config_sha256
    # Step 11 C8 — read from the SAME run-scoped authority the per-record
    # stamp uses, NOT from `bindings`. Gate 2 caught the difference: the
    # tuner's own sub-workspace lock does not carry the composition (carried
    # Step-10 debt F-P56-3, "composition kwargs reach only the chain-level
    # invariants lock"), so `bindings.task_composition_fingerprint` was None
    # for a genuinely composed run while every RECORD was correctly stamped.
    # A composed 2-iteration chain would then have refused its own iteration-1
    # OUTPUT at ingress under R-11-9 case 3. One authority removes the
    # possibility of the two stamps disagreeing at all.
    task_composition_fingerprint = active_composition_fingerprint()
    completed_rounds = exit_snapshot.completed_rounds
    total_attempts = exit_snapshot.total_attempts
    consecutive_fails = exit_snapshot.consecutive_fails
    consecutive_infeasible = exit_snapshot.consecutive_infeasible_rounds
    _scope_violation_reason = exit_snapshot.scope_violation_reason
    _evidence_channel_failure = exit_snapshot.evidence_channel_failure
    _skipped_formal_for_no_valid_winner = exit_snapshot.skipped_formal_for_no_valid_winner
    physical_rejections_buffer = exit_snapshot.physical_rejections_buffer
    plan = exit_snapshot.last_plan

    finished_at = time.strftime("%Y-%m-%d %H:%M:%S")
    # Phase L (§11) — termination_reason captures *why* the outer
    # loop exited. Precedence: the fail-round brake wins over the
    # max_rounds completion check (the gate-driven SKIP_ITER abort was
    # retired, F-SCANC-1). See _compute_termination_state.
    run_status, termination_reason = _compute_termination_state(
        completed_rounds=completed_rounds,
        max_rounds=max_rounds,
        consecutive_fails=consecutive_fails,
        max_fail_rounds=max_fail_rounds_setting,
        scope_violation_reason=_scope_violation_reason,
        evidence_channel_failure=_evidence_channel_failure,
        consecutive_infeasible_rounds=consecutive_infeasible,
    )
    all_records = sandbox.get_summary()
    # F-12d-30 — the RUN's own scientific gate set, not the process default.
    # Taken from the RUN-SCOPED binding, never from the input projection:
    # PR-12a C2 pins that this module reads run-scoped authorities, because a
    # stamp that read the projection instead is exactly what made a composed
    # chain refuse its own output (F-11-C10-a). The resolution itself happens
    # once, at run scope, through the W6 authority.
    _best_tracks = _select_best_records(
        all_records,
        order=run_order,
        required_gate_ids=bindings.run_scientific_gate_ids,
    )
    top_record = _best_tracks.top
    formal_top_record = _best_tracks.formal
    valid_top_record = _best_tracks.valid
    valid_formal_top_record = _best_tracks.valid_formal
    valid_trial_top_record = _best_tracks.valid_trial

    # Phase K.7 — gate-exhaustion feedback for the next iteration's
    # proposer (§10.13). active_mode comes from the most recent plan;
    # the helper returns None unless the trigger criterion fires.
    gate_active_mode = "trial" if (plan is not None and plan.is_trial) else "formal"
    gate_vram_budget = trial_vram_budget if gate_active_mode == "trial" else formal_vram_budget
    gate_time_budget = trial_time_budget if gate_active_mode == "trial" else formal_time_budget
    gate_exhaustion = _build_gate_exhaustion(
        records=all_records,
        active_mode=gate_active_mode,
        vram_budget_gb=gate_vram_budget,
        time_budget_minutes=gate_time_budget,
        consecutive_fail_rounds_at_exit=consecutive_fails,
        max_fail_rounds=max_fail_rounds_setting,
        completed_rounds=completed_rounds,
    )
    # V20 PR D (D-C6): the OTHER failure mode — trials ran, succeeded,
    # and then failed their scientific gates. Distinct carrier because
    # gate_exhaustion's triggers require budget-gated records and would
    # stay None here. `_skipped_formal_for_no_valid_winner` is set at
    # the skip gate itself, so the report states WHY formal did not run
    # rather than inferring it from the absence of a formal record.
    trial_validity_feedback = _build_trial_validity_feedback(
        all_records,
        formal_skipped_for_no_valid_winner=_skipped_formal_for_no_valid_winner,
        healthgate_mode=agent_input.healthgate_mode,
        required_gate_ids=bindings.run_scientific_gate_ids,
        stopped_by_infeasible_rounds=termination_reason == "aborted_infeasible_rounds",
    )
    if trial_validity_feedback is not None:
        print(
            f"[trial-validity] no HealthGate-valid trial winner: "
            f"{trial_validity_feedback.invalid_count} gate-invalid, "
            f"{trial_validity_feedback.unknown_validity_count} validity-unknown, "
            f"{trial_validity_feedback.execution_failure_count} execution failures "
            + (
                f"and {trial_validity_feedback.infeasible_count} infeasible "
                if trial_validity_feedback.infeasible_count
                else ""
            )
            + f"of {trial_validity_feedback.trial_records_considered} trial(s). "
            f"Surfacing to next proposer.",
            flush=True,
        )

    if gate_exhaustion is not None:
        # F-C12P-OBS-1: the trigger predicate is "no record reached
        # status == 'success'", not "training never ran" — and Trigger B
        # requires a successful round outright. The line is rendered by the
        # feedback module so the claim is testable on its own.
        print(_render_gate_exhaustion_log_line(gate_exhaustion, all_records))

    agent_output_dict = {
        "run_name": run_name,
        "model_type": model_type_setting,
        "file_index": file_index,
        "health_checks_config": agent_input.health_checks_config,
        # DataScope + HealthGate subsystem stamps (DS5).
        "resolved_data_scope": resolved_data_scope,
        "health_gate_enabled": agent_input.health_gate_enabled,
        # V20 PR D (D-C1a): declared enforcement/authority axes,
        # echoed from the input so provenance and output cannot
        # disagree with what the run was launched under.
        "healthgate_mode": agent_input.healthgate_mode,
        "result_authority": agent_input.result_authority,
        # V21 PR E — run-level candidate label, echoed like the two above.
        "candidate_id": agent_input.candidate_id,
        # arXiv U1 (#254) — the arm label, echoed from the input like the
        # candidate label above so output and launch cannot disagree.
        "experiment_arm": agent_input.experiment_arm,
        "health_checks_config_source": health_checks_config_source,
        "health_config_sha256": health_config_sha256,
        # Step 11 C8 / R-11-9 — the run's composition identity on its OUTPUT,
        # so a later resume can certify the records it restores.
        "task_composition_fingerprint": task_composition_fingerprint,
        "formal_reference_score": _json_safe_reference(formal_reference_score),
        "formal_comparison_reference_source": formal_reference_source,
        "resolved_skip_formal_threshold": _json_safe_reference(resolved_skip_formal_threshold),
        "resolved_bypass_formal_threshold": _json_safe_reference(resolved_bypass_formal_threshold),
        "status": run_status,
        "completed_rounds": completed_rounds,
        "total_attempts": total_attempts,
        "best_exp_id": top_record.get("exp_id") if top_record else None,
        "best_denoising_score": top_record.get("denoising_score") if top_record else None,
        "best_formal_denoising_score": formal_top_record.get("denoising_score")
        if formal_top_record
        else None,
        "best_valid_exp_id": valid_top_record.get("exp_id") if valid_top_record else None,
        "best_valid_denoising_score": valid_top_record.get("denoising_score")
        if valid_top_record
        else None,
        "best_valid_formal_exp_id": valid_formal_top_record.get("exp_id")
        if valid_formal_top_record
        else None,
        "best_valid_formal_denoising_score": valid_formal_top_record.get("denoising_score")
        if valid_formal_top_record
        else None,
        "best_valid_trial_exp_id": valid_trial_top_record.get("exp_id")
        if valid_trial_top_record
        else None,
        "best_valid_trial_denoising_score": valid_trial_top_record.get("denoising_score")
        if valid_trial_top_record
        else None,
        "best_valid_config": valid_top_record.get("params") if valid_top_record else None,
        "best_valid_file_vector": valid_top_record.get("file_vector") if valid_top_record else None,
        "best_valid_score_table": valid_top_record.get("score_table") if valid_top_record else None,
        "best_valid_formal_score_table": valid_formal_top_record.get("score_table")
        if valid_formal_top_record
        else None,
        "best_config": top_record.get("params") if top_record else None,
        "best_file_vector": top_record.get("file_vector") if top_record else None,
        "best_score_table": top_record.get("score_table") if top_record else None,
        "formal_score_table": formal_top_record.get("score_table") if formal_top_record else None,
        "all_records": all_records,
        "started_at": started_at,
        "finished_at": finished_at,
        "gate_exhaustion": gate_exhaustion,
        "trial_validity_feedback": trial_validity_feedback,
        "formal_validity_feedback": _build_formal_validity_feedback(
            all_records,
            model_type=agent_input.model_type,
            healthgate_mode=agent_input.healthgate_mode,
            required_gate_ids=bindings.run_scientific_gate_ids,
            stopped_by_infeasible_rounds=termination_reason == "aborted_infeasible_rounds",
        ),
        # Phase 6.6 WS-B B.3 — flush per-attempt VRAM-gate rejections.
        # Empty list when every attempt was feasible. Orchestrator
        # aggregates (worst-offender per architecture) before rendering
        # into the next Proposer's previous_failures.
        "physical_rejections": physical_rejections_buffer,
        # Phase L (§11) — echo budget settings + termination metadata.
        "attempts_per_round": attempts_per_round_setting,
        "attempts_per_formal_round": attempts_per_formal_round_setting,
        "max_fail_rounds": max_fail_rounds_setting,
        "consecutive_fail_rounds_at_exit": consecutive_fails,
        "termination_reason": termination_reason,
        "environment_admission_refusal": exit_snapshot.environment_admission_refusal,
        # Step 09a C2 — the ONE writer of the run's bound MetricSpec. The
        # tuner already resolved it (`ml_hyperparameter_tune_agent.py:541`);
        # this transports THAT value so the interpreter never derives a
        # second one. Passed as the instance: the field's validator accepts
        # a MetricSpec unchanged and rebinds only a mapping.
        "metric_spec": selection_metric(bindings, bindings.run_metric.spec),
        # Step 10 / P2b — the run's DECLARED secondary set, stamped from the
        # same bound authorities and by the same single writer as `metric_spec`
        # above. This is what lets the interpreter report a declared secondary
        # that produced nothing as a NAMED ABSENCE rather than silently
        # omitting it. `None` when the run declared none, which reads
        # identically to a legacy output that has no stamp at all.
        "secondary_metric_specs": (
            [metric.spec for metric in bindings.run_secondary_metrics]
            if bindings.run_secondary_metrics
            else None
        ),
    }

    output_path = os.path.join(workspace, f"run_output_{run_name}.json")
    # V8 hardening Domain 2c — wrap final output validation + write so
    # a partial file lands on disk even if Pydantic validation or JSON
    # serialization raises. Without this, a malformed all_records entry
    # left no run_output_*.json at all, and core.resume.restore_prior_state
    # halted the entire chain on "run_output file missing". The fallback
    # writes a minimal status="failed" record carrying just the chain-
    # restoration essentials so the next iter can keep going.
    # See docs/V8_Gap_Report.md Domain 2c.
    try:
        agent_output = HyperparamTuningOutput.model_validate(agent_output_dict)
        publish_run_output(output_path, agent_output)
        print(f"Output validated and saved -> {output_path}")
    except Exception as e:
        print(
            f"  [DEGRADED] HyperparamTuningOutput serialization failed: "
            f"{type(e).__name__}: {e}. Writing best-effort partial output."
        )
        partial_dict = {
            "run_name": run_name,
            "model_type": model_type_setting,
            "file_index": file_index,
            "status": "failed",
            # V20 PR D — the DECLARATION is a launch fact, validated at
            # the D-C1b boundary before any work began. It does not stop
            # existing because the tuner later failed, so every
            # post-launch branch carries it. Sourced from the validated
            # input, never echoed back from a healthy output that may
            # not exist. (Gate 2 attempt 1 found this: a real run
            # launched with --healthgate_mode blocking wrote
            # healthgate_mode: null because it failed.)
            "healthgate_mode": agent_input.healthgate_mode,
            "result_authority": agent_input.result_authority,
            # V21 PR E — the degraded exit keeps the label too; losing it
            # here would make crashed candidates silently unjoinable.
            "candidate_id": agent_input.candidate_id,
            # arXiv U1 — the degraded exit keeps the arm label too, so a
            # crashed labelled run stays attributable to its arm.
            "experiment_arm": agent_input.experiment_arm,
            "completed_rounds": completed_rounds,
            "total_attempts": total_attempts,
            "formal_reference_score": _json_safe_reference(formal_reference_score),
            "formal_comparison_reference_source": formal_reference_source,
            "resolved_skip_formal_threshold": _json_safe_reference(resolved_skip_formal_threshold),
            "resolved_bypass_formal_threshold": _json_safe_reference(
                resolved_bypass_formal_threshold
            ),
            "started_at": started_at,
            "finished_at": finished_at,
            "termination_reason": termination_reason,
            "environment_admission_refusal": (
                exit_snapshot.environment_admission_refusal.model_dump(mode="json")
                if exit_snapshot.environment_admission_refusal is not None
                else None
            ),
            # Step 09a C2 — the same rule the healthgate_mode comment above
            # states: the run's metric binding is a LAUNCH fact and does not
            # stop existing because the tuner later failed. Dumped rather
            # than passed as an instance because this dict is written with
            # `json.dump(..., default=str)`, which would stringify the model.
            "metric_spec": selection_metric(
                bindings,
                bindings.run_metric.spec,
            ).model_dump(),
            # Step 10 / P2b — the same rule, for the same reason: which
            # secondaries this run DECLARED is a launch fact and does not stop
            # existing because the tuner later failed. Dumped rather than
            # passed as instances because this dict is written with
            # `json.dump(..., default=str)`, which would stringify the models.
            "secondary_metric_specs": (
                [metric.spec.model_dump() for metric in bindings.run_secondary_metrics]
                if bindings.run_secondary_metrics
                else None
            ),
            "_partial_reason": f"{type(e).__name__}: {e}",
        }
        publish_json_atomically(output_path, partial_dict, indent=4, default=str)
        print(f"  [DEGRADED] Partial output written -> {output_path}")
        # Also build a minimal-but-valid in-memory output so callers
        # downstream (run_one_iteration manifest writer) don't crash on
        # a None reference. This second validate is on a strictly
        # smaller payload — re-raising here means a true bug.
        agent_output = HyperparamTuningOutput.model_validate(partial_dict)

    if termination_reason == "completed":
        print(f"\nCompleted {completed_rounds} tuning rounds. Loop terminated.")
    elif termination_reason == "aborted_fail_rounds":
        print(
            f"\nAborted after {consecutive_fails} consecutive fail-rounds "
            f"(max_fail_rounds={max_fail_rounds_setting}); "
            f"{completed_rounds}/{max_rounds} rounds completed across "
            f"{total_attempts} total attempts."
        )
    elif termination_reason == "aborted_infeasible_rounds":
        print(
            f"\nAborted after {consecutive_infeasible} consecutive infeasible rounds "
            f"(max_fail_rounds={max_fail_rounds_setting}): the declared constraints "
            f"were not met; {completed_rounds}/{max_rounds} rounds completed across "
            f"{total_attempts} total attempts."
        )
    else:
        print(
            f"\nLoop ended with status={run_status}; "
            f"{completed_rounds}/{max_rounds} rounds completed across "
            f"{total_attempts} total attempts."
        )

    return agent_output


def build_attempt_record(
    bindings: RunBindings,
    prepared: PreparedAttempt,
    identity: AttemptIdentity,
    admission: AdmissionOutcome,
    trained: TrainingOutcome,
    executed: AttemptExecution,
    *,
    reflection: Any,
) -> dict:
    """Build the successful attempt's record, attach its evidence, emit it.

    Step 07 PR 07b, C7d. Moved VERBATIM out of ``run()``: 32 statements that
    assemble one dict, decorate it with the round's runtime, ordering, scope
    and validation evidence, and hand it to the sandbox. Record CONSTRUCTION
    is this module's stated responsibility, which is why it lands here rather
    than in a phase module.

    It BUILDS and returns the record; it does not emit it. ``run()`` still
    performs the emission and the runtime-observation append, because those
    live in ``runtime.py`` — which imports this module. Pulling them in here
    would rebuild the records <-> runtime cycle C7 removed, and the record
    dict is exactly the seam where the two responsibilities part.
    """
    agent_input = bindings.agent_input
    expert_advice_str = bindings.expert_advice_str
    file_index = bindings.file_index
    resolved_data_scope = bindings.resolved_data_scope
    _planned_portions = prepared._planned_portions
    cfg_eval_portion = prepared.cfg_eval_portion
    cfg_train_portion = prepared.cfg_train_portion
    # Lane F / F14 — record-key semantics, stated once and CORRECTED by the
    # independent review (B2): the top-level record key ``trial_portion``
    # is written ONLY for TRIAL rounds — the stamp at the "Trial context"
    # block below sits inside ``if trial_config.is_trial:``, and the
    # existing authority already says so (``BestTracks``: "Formal records
    # have no ``is_trial`` key … absence == formal"). A FORMAL round's
    # resolved workload is visible instead at
    # ``validation_workload_ceiling.resolved.trial_portion`` (below), in
    # the reflector context (``actual_results["trial_portion"]``,
    # policy.py) and in the planning printout. Reading a portion value
    # off ANY of those without checking the round's mode is how the F14
    # witness mis-attributed a formal default. Key names are FROZEN
    # (downstream consumers + resume); do not rename.
    cfg_trial_portion = prepared.cfg_trial_portion
    eval_psd_segments = prepared.eval_psd_segments
    exp_id = prepared.exp_id
    hypothesis = prepared.hypothesis
    model_type = prepared.model_type
    ordering = prepared.ordering
    plan = prepared.plan
    planned_eval_strategy = prepared.planned_eval_strategy
    planned_trial_strategy = prepared.planned_trial_strategy
    record_params = prepared.record_params
    strategy_normalization_reason = prepared.strategy_normalization_reason
    train_psd_segments = prepared.train_psd_segments
    trial_config = prepared.trial_config
    attempt_in_round = identity.attempt_in_round
    round_index = identity.round_index
    chosen_vram_budget = admission.chosen_vram_budget
    resource_check = admission.resource_check
    time_check = admission.time_check
    train_status = trained.train_status
    train_time = trained.train_time
    training_results = trained.training_results
    failure_reason = executed.failure_reason
    inf_status = executed.inf_status
    inference_time = executed.inference_time
    is_degenerate = executed.is_degenerate
    metric_payload = executed.metric_payload
    secondary_metric_results = executed.secondary_metric_results
    secondary_metric_refusals = executed.secondary_metric_refusals
    secondary_metric_errors = executed.secondary_metric_errors
    score_results = executed.score_results
    score_table = executed.score_table
    scoring_time = executed.scoring_time
    train_results = executed.train_results
    training_diagnosis = executed.training_diagnosis

    final_record = {
        "exp_id": exp_id,
        # Collapse is a completed result in both trial and formal modes.
        "status": "failed_mode_collapse" if is_degenerate else "success",
        "model_type": model_type,
        # Resume provenance reads only the persisted top-level logical round;
        # the memory copy below is for planner context, not identity recovery.
        "logical_round": round_index,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "file_index": file_index,
        "params": record_params,
        # Training results
        "final_loss": train_results.get("final_loss"),
        "loss_history": train_results.get("loss_history"),
        "model_params": train_results.get("model_params"),
        # Step 07a — persisted evidence, hidden from both LLM-facing
        # renders (planner hidden-key set; reflector gets
        # train_results only). Additive; None on legacy producers.
        "training_history": training_results.history_payload(),
        "training_diagnosis": training_diagnosis.model_dump(),
        # Scoring results
        "denoising_score": score_results.get("denoising_score"),
        "file_vector": score_results.get("file_vector"),
        # Per-file comparison table enrichment. Stored as a
        # plain dict on the record (ExperimentRecord.model_validate
        # coerces it back to ScoreComparisonTable below). None
        # when scoring failed or no scalar was produced.
        "score_table": score_table.model_dump() if score_table else None,
        # Step 06 — the metric's identity/direction/value, machine-
        # readable (additive; None where scoring did not go through
        # the handle, e.g. a legacy child that predates C3).
        "metric_result": metric_payload,
        **evaluation_record_fields(score_results),
        # Health-check failure reason from tuner-side gate
        # evaluation (commit-5b). Written unconditionally when
        # non-None — a failed trial-round gate also propagates its
        # reason string so the next planner iteration sees the
        # diagnostic even though _apply_degeneracy_reaction
        # preserves the trial score (audit Gap #1 fix,
        # follow-up to commit-5b).
        "failure_reason": failure_reason,
        # Resolved gate action string from tuner-side gate
        # evaluation. "continue" on healthy rounds where gates
        # ran; "invalidate_round" on failed blocking gates (the
        # skip actions were retired, F-SCANC-1); None on error
        # paths and single-file legacy mode where scoring didn't
        # run through the gate path (audit Gap #2 fix, follow-up
        # to commit-5b).
        "gate_action": score_results.get("gate_action"),
        "health_gate_results": score_results.get("health_gate_results", []),
        # Data volume
        "training_psd_segments": train_psd_segments,
        "eval_psd_segments": eval_psd_segments,
        "timing": {
            "train_time_s": train_time,
            # F-SCANE-3 — the validation term, lifted out of the container the
            # planner is not allowed to see. `train_time_s` is unchanged (the
            # budget is measured against the whole subprocess), but the split
            # the subprocess already computes now travels beside it instead of
            # reaching only the calibration store. `None` where the producer
            # recorded no split, never 0.0 — see `validation_seconds_total`.
            "validation_time_s": _validation_time_s(training_results),
            "inference_time_s": inference_time,
            "scoring_time_s": scoring_time,
        },
        "memory": {
            "expert_advice_followed": expert_advice_str,
            "hypothesis": hypothesis,
            "conclusion": reflection.get("conclusion"),
            "key_factor": reflection.get("key_factor"),
            "discovery": reflection.get("discovery"),
            "memory_update": reflection.get("memory_update"),
        },
    }
    trained_model_ref = _trained_model_artifact_ref(bindings, prepared, trained)
    if executed.external_evaluation is not None:
        final_record["external_evaluation"] = executed.external_evaluation.model_dump(mode="json")
    if trained_model_ref is not None:
        final_record["trained_model_artifact_ref"] = trained_model_ref.model_dump(mode="json")
    # Step 10 / P2b — the observational secondaries' three outcomes, written
    # only when non-empty. This builder controls the record dict key-by-key
    # (`LocalRecorder.save_record` is a pass-through), so a run that declared
    # no secondary produces a record byte-identical to its pre-P2b self rather
    # than three empty containers. Where they ARE written they are dumped in
    # json mode, exactly as `metric_result` above is, so the persisted record
    # re-validates. `per_sample` is NOT excluded here as it is for the primary:
    # a secondary has no `file_vector` twin on the record to point at, so
    # dropping it would lose the evidence outright instead of deduplicating it.
    if secondary_metric_results:
        final_record["secondary_metric_results"] = [
            result.model_dump(mode="json") for result in secondary_metric_results
        ]
    if secondary_metric_refusals:
        final_record["secondary_metric_refusals"] = [
            refusal.model_dump(mode="json") for refusal in secondary_metric_refusals
        ]
    if secondary_metric_errors:
        final_record["secondary_metric_errors"] = dict(secondary_metric_errors)
    # `R-OBS-1` level 4, static leg — the same conditional-key rule as the
    # three secondaries above, for the same reason: a run that declared no
    # static observable writes NO key, so its persisted record is byte-
    # identical to the one it wrote before this family existed. The DYNAMIC
    # leg needs nothing here — it already rides `training_history`.
    if training_results.static_observations:
        final_record["static_observations"] = dict(training_results.static_observations)
    # Phase J — surface pre-flight time-estimator context to the
    # planner via the next round's experiment_history. Only added
    # when the gate actually ran (chosen_time_budget was set);
    # the keys are absent on records produced with the gate
    # disabled, so the reflector doesn't have to filter None.
    # See docs/resource_estimator_implement.md §J.1.
    if time_check is not None:
        final_record["memory"]["time_estimate_minutes"] = time_check.get("estimated_minutes")
        final_record["memory"]["time_budget_minutes"] = time_check.get("limit_minutes")
        final_record["memory"]["time_mode"] = "trial" if plan.is_trial else "formal"
        # refine_inference_time_estimator.md Commit D — record
        # which branch of the 3-way inference-ms derivation
        # the gate took. Audit logs distinguish a measured
        # ``trial_inference_warmup`` verdict from the legacy
        # ``training_warmup_x2.7_fallback`` and the
        # ``static_formula`` paths. Source is None on records
        # where the breakdown didn't carry it (defensive).
        final_record["memory"]["inference_ms_source"] = (time_check.get("breakdown") or {}).get(
            "inference_ms_source"
        )
        # RT3 — planner-visible training-estimate provenance:
        # which §3 branch produced the pre-flight training
        # ms/step (real_dataset_warmup | store |
        # static_uncalibrated) and whether the store-reuse
        # policy fired.
        final_record["memory"]["training_ms_source"] = (time_check.get("breakdown") or {}).get(
            "source"
        )
        if (time_check.get("breakdown") or {}).get("store_reuse"):
            final_record["memory"]["time_store_reuse"] = True
    # Phase K — surface pre-flight VRAM-estimator context to the
    # planner the same way Phase J surfaces time context. Only
    # added when the gate ran with a budget (chosen_vram_budget
    # was set); omitted when running without an operator ceiling.
    # Mode is inferred from `time_mode` above when present.
    # See docs/resource_estimator_implement.md §10.4.
    final_record["memory"].update(preflight_memory_fields(resource_check))
    if chosen_vram_budget is not None:
        final_record["memory"]["vram_estimate_gb"] = resource_check.get("estimated_gb")
        final_record["memory"]["vram_budget_gb"] = resource_check.get("limit_gb")
    # K.2.5-8 — soft-fallback flag from the inference estimator.
    # Independent of vram_budget being set; recorded whenever
    # the gate reported a substitution so post-hoc audit can
    # identify success rounds that ran against a guessed batch.
    if resource_check.get("inference_batch_uncalibrated"):
        final_record["memory"]["inference_batch_uncalibrated"] = True
    # refine_inference_time_estimator.md Commit C — persist the
    # measured per-PSD-segment inference cost into the round's
    # memory whenever the trial-mode subprocess emitted a
    # populated sidecar. Commit D will read this value back via
    # ``_latest_trial_inference_marginal`` to feed the formal
    # round's time gate as a hint, replacing the hand-calibrated
    # × 2.7 ratio that drove V9 §8 over-prediction. The fields
    # are written even when the aggregator returns ``None`` —
    # an absent sidecar (legacy / OOM-killed trial / non-trial
    # round) falls through to ``inf_status.get(...)`` returning
    # an empty list, the aggregator returning ``None``, and the
    # measurement keys staying ``None``. The schema accepts None
    # for all six (Optional[T] = None), so nothing breaks for
    # legacy or fallback rounds.
    inf_per_file = inf_status.get("per_file_timings_ms", []) or []
    inf_per_psd_seg_ms, inf_breakdown = _aggregate_inference_file_timings(inf_per_file)
    final_record["memory"]["inference_per_psd_seg_ms_measured"] = inf_per_psd_seg_ms
    final_record["memory"]["inference_warmup_aggregator"] = inf_breakdown.get("aggregator")
    final_record["memory"]["inference_n_timed_files"] = inf_breakdown.get("n_timed_files")
    final_record["memory"]["inference_warmup_fraction"] = inf_breakdown.get("warmup_fraction")
    final_record["memory"]["inference_process_startup_ms"] = inf_status.get("process_startup_ms")
    # Phase L — round bookkeeping for the per-round budget audit.
    final_record["memory"]["round_index"] = round_index
    final_record["memory"]["attempt_in_round"] = attempt_in_round
    # DataScope DS5 — run-invariant stamps (scope-homogeneity
    # ingress checks + self-describing disabled-mode records
    # for candidate eligibility) and strategy-normalization
    # provenance. The existing trial_strategy / eval_strategy
    # fields below hold the EFFECTIVE strategies.
    final_record["resolved_data_scope"] = resolved_data_scope
    final_record["health_gate_enabled"] = agent_input.health_gate_enabled
    # FU-D-12 — workload-ceiling provenance. Recorded on EVERY
    # round so a Gate can PROVE the workload was bounded rather
    # than merely that a CLI flag was accepted. Carries the
    # planned values as well as the resolved ones: without the
    # before/after pair, a clamp that silently stopped firing
    # would be indistinguishable from a planner that happened
    # to choose small values.
    final_record["validation_workload_ceiling"] = {
        "enabled": agent_input.validation_max_portion is not None,
        "configured_ceiling": agent_input.validation_max_portion,
        "planned": _planned_portions,
        "resolved": {
            "trial_portion": cfg_trial_portion,
            "train_portion": cfg_train_portion,
            "eval_portion": cfg_eval_portion,
        },
    }
    # V19 PR 2 — data-ordering provenance. Stamped for EVERY
    # round (trial and formal alike), unlike the trial-only
    # block below: ordering applies to all training. Only the
    # resolved_* pair describes selected settings; proposed/override
    # explain why, and a rejected proposal is recorded AS
    # rejected so it is never read as agent silence.
    _attach_ordering(final_record, ordering)
    # --- V20 PR D (D-C2b): formal authority verdict -----
    # Attached to EVERY formal record — valid, invalid,
    # diagnostic and validity-unknown alike — because the
    # question "may this inform science?" has an answer in
    # all four cases, and a field present only on successes
    # would make absence ambiguous.
    #
    # Trial records get NO block at all. Writing
    # `authoritative: False` on a trial would conflate
    # "formal authority does not apply here" with "this
    # formal result was judged untrustworthy".
    #
    # The verdict comes ONLY from `from_context`; this site
    # never assembles `authoritative` / `primary_basis` /
    # `blocking_reasons` itself. Validity comes from THIS
    # record's own role-aware gate results — never from the
    # trial winner, a trial count, the score, the
    # skip/bypass decision or `force_formal_round`.
    if not trial_config.is_trial:
        final_record["scientific_authority"] = ScientificAuthority.from_context(
            healthgate_mode=agent_input.healthgate_mode,
            declared_result_authority=agent_input.result_authority,
            formal_validity=formal_validity_of(
                final_record,
                config_path=agent_input.health_checks_config,
            ),
        ).model_dump()

    # Trial context
    if trial_config.is_trial:
        final_record["is_trial"] = True
        final_record["trial_strategy"] = trial_config.trial_strategy
        final_record["trial_portion"] = trial_config.trial_portion
        final_record["eval_strategy"] = trial_config.eval_strategy
        final_record["eval_portion"] = trial_config.eval_portion
        final_record["train_portion"] = trial_config.train_portion
        final_record["planned_trial_strategy"] = planned_trial_strategy
        final_record["planned_eval_strategy"] = planned_eval_strategy
        final_record["strategy_normalization_reason"] = strategy_normalization_reason
        if trial_config.trial_strategy == "target":
            final_record["target_files"] = trial_config.target_files

    _attach_completed_execution_evidence(final_record, training_results, train_status, inf_status)
    return final_record


def _attach_completed_execution_evidence(
    record: dict,
    training_results: TrainingResults,
    train_status: dict,
    inf_status: dict | None,
) -> None:
    """Attach validated training allocation and the most complete runtime receipt."""
    # RT2-G (§7.3 additive): the attempt's runtime observation.
    # The inference-side block is the most complete (it RESUMED
    # the training subprocess's observation — RT2-D); fall back
    # to the training-side block; explicit None otherwise.
    record["runtime_verification"] = (
        (inf_status or {}).get("runtime_verification")
        or train_status.get("runtime_verification")
        or None
    )
    if training_results.training_budget is not None:
        record["training_budget"] = training_results.training_budget.model_dump()
    if training_results.selected_checkpoint is not None:
        record["selected_checkpoint"] = training_results.selected_checkpoint.model_dump()
    if training_results.target_standardization is not None:
        record["target_standardization"] = training_results.target_standardization.model_dump()
