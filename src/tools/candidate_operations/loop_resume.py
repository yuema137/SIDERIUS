"""Operation admission for clean authored checkpoints, never fixed-chain recovery."""

import hashlib
import os
import re
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Literal
from uuid import UUID

from core.control_json import encode_control
from core.durable_io import publish_bytes_write_once
from tools.candidate_worker.loop_models import LoopContinuation, LoopPause
from tools.candidate_worker.loop_resume import (
    launch_continuation,
    read_continuation,
    require_clean,
    segment_control,
)
from tools.candidate_worker.models import CandidateRunReceipt, CandidateRunRequest
from tools.candidate_worker.parallel_models import HostGrant
from tools.candidate_worker.preflight import require_credentials
from tools.candidate_worker.records import verify_candidate_records
from tools.workspace_sandbox.runner import CancelProbe, SpawnObserver

from .files import directory, read_bytes, read_model
from .models import (
    CandidateLoopResumeOperation,
    CandidateOperation,
    Completion,
    OperationFailure,
    OperationRecord,
    OperationSnapshot,
    OperationStoreConfig,
)
from .process import runtime_identity
from .seed_admission import require_recorded_seed, require_root_seed
from .store import (
    is_authored_loop,
    load_record,
    locked_store,
    native_directory,
    operation_path,
    validate_config,
)


def loop_chain(record: OperationRecord) -> tuple[OperationRecord, ...]:
    """``record`` and each predecessor record up to its authored-loop root, newest first."""
    chain = [record]
    seen = set()
    while (selected := chain[-1]).submission.kind == "candidate_loop_resume":
        identity = selected.submission.request_id
        if identity in seen:
            raise OperationFailure("integrity", "loop operation cycle")
        seen.add(identity)
        chain.append(
            load_record(record.config, selected.submission.request.predecessor_operation_id)
        )
    if not is_authored_loop(chain[-1]):
        raise OperationFailure("kind", "operation is not an authored loop")
    return tuple(chain)


def root_record(record: OperationRecord) -> OperationRecord:
    return loop_chain(record)[-1]


def loop_root_operation(
    config: OperationStoreConfig, operation_id: UUID
) -> CandidateOperation | None:
    """Read-only: the admitted root candidate of an authored-loop operation or segment.

    Returns ``None`` for any operation that is not an authored loop. A resume segment
    whose root is not an authored loop raises ``OperationFailure`` with kind ``"kind"``
    (reachable only with tampered records). Only immutable operation records are followed
    (``predecessor_operation_id``); no native file, process or credential is read, so
    callers may use it before the worker claims its workspace (declared bound, credential
    names, results root). Predecessor-link cycles raise ``OperationFailure`` with kind
    ``"integrity"``.
    """
    record = load_record(validate_config(config), operation_id)
    if not is_authored_loop(record):
        return None
    root = root_record(record)
    if root.submission.kind != "candidate":
        raise OperationFailure("integrity", "loop root submission is not a candidate")
    return root.submission


def loop_segment_advice(config: OperationStoreConfig, operation_id: UUID) -> str | None:
    """Read-only: the operator advice this operation's Resume admitted, if any.

    Read from the immutable operation record (a root candidate has none); the native
    binding's copy is compared with it by ``read_segment`` on every readback.
    """
    record = load_record(validate_config(config), operation_id)
    if record.submission.kind != "candidate_loop_resume":
        return None
    return record.submission.request.operator_advice


def loop_control_requests(config: OperationStoreConfig, operation_id: UUID) -> tuple[bool, bool]:
    """Read-only ``(stop_requested, pause_requested)`` from the durable worker markers.

    Stop is run-scoped (``candidate_run/stop.json``); Pause is scoped to this operation's
    own segment, exactly as the worker consumes them (``tools.candidate_worker.loop``).
    Before the root worker claims its workspace no request can have been recorded, so
    both are ``False``. This is a display read: a malformed, unreadable or foreign marker
    reads as no request recorded (``False``) instead of failing the status route; the
    worker's own consumption of the markers stays fail-closed.
    """
    from tools.candidate_worker.loop import pause_requested, stop_requested

    record = load_record(validate_config(config), operation_id)
    if not is_authored_loop(record):
        return False, False
    try:
        root, _, initial = root_inputs(record)
    except FileNotFoundError:
        return False, False
    segment_id = None if record == root else record.submission.request_id

    def recorded(read: Callable[[], bool]) -> bool:
        try:
            return read()
        except (OSError, ValueError):
            return False

    return (
        recorded(lambda: stop_requested(initial)),
        recorded(lambda: pause_requested(initial, segment_id)),
    )


def _read_root_controls(
    root: OperationRecord,
) -> tuple[CandidateRunRequest, CandidateRunReceipt]:
    if root.submission.kind != "candidate":
        raise OperationFailure("integrity", "loop root submission is not a candidate")
    control = native_directory(root.submission)
    saved = read_model(control / "request.json", CandidateRunRequest)
    initial = read_model(control / "launch.json", CandidateRunReceipt)
    return saved, initial


def _verified_root_inputs(
    record: OperationRecord,
    root: OperationRecord,
    saved: CandidateRunRequest,
    initial: CandidateRunReceipt,
) -> tuple[OperationRecord, CandidateRunRequest, CandidateRunReceipt]:
    assert root.submission.kind == "candidate"  # established by _read_root_controls
    control = native_directory(root.submission)
    verify_candidate_records(
        saved,
        initial,
        expected_request=root.submission.request,
        expected_run_id=root.native_id.hex,
        workspace=control.parent,
    )
    if record.runtime != root.runtime or record.inputs != root.inputs:
        raise OperationFailure("integrity", "loop continuation runtime or inputs changed")
    require_recorded_seed(root, initial.seed_binding())
    if record.run_seed != root.run_seed:
        raise OperationFailure("integrity", "loop continuation run seed changed")
    return root, saved, initial


def root_inputs(record: OperationRecord):
    root = root_record(record)
    saved, initial = _read_root_controls(root)
    return _verified_root_inputs(record, root, saved, initial)


def _missing_root_controls(root: OperationRecord) -> None:
    """Reject contradictory terminal evidence; absence never proves readiness."""
    from .read import bound, optional

    try:
        path = operation_path(root.config, root.submission.request_id)
    except FileNotFoundError as error:
        raise OperationFailure("integrity", "root operation state is unavailable") from error
    completion = optional(path / "completion.json", Completion)
    if completion is None:
        return
    bound(root, completion)
    if completion.outcome != "native" or completion.receipt_digest is None:
        return
    if re.fullmatch(r"[0-9a-f]{64}", completion.receipt_digest) is None:
        raise OperationFailure("integrity", "native completion digest is invalid")
    raise OperationFailure("integrity", "completed root controls are unavailable")


def _required_root_record(record: OperationRecord) -> OperationRecord:
    try:
        return root_record(record)
    except FileNotFoundError as error:
        raise OperationFailure("integrity", "loop operation ancestry is unavailable") from error


def claimed_inputs(record: OperationRecord):
    """Read required root inputs, preserving unproven startup versus contradiction."""
    root = _required_root_record(record)
    try:
        saved, initial = _read_root_controls(root)
    except FileNotFoundError as error:
        _missing_root_controls(root)
        raise OperationFailure(
            "not_ready",
            "candidate loop root inputs are unavailable; inspect status and evidence before retrying",
        ) from error
    return _verified_root_inputs(record, root, saved, initial)


def selected_control(record: OperationRecord) -> Path:
    root, _, initial = root_inputs(record)
    return segment_control(initial, None if record == root else record.submission.request_id)


def read_segment(record: OperationRecord) -> tuple[CandidateRunReceipt, str] | None:
    try:
        root, saved, initial = root_inputs(record)
    except FileNotFoundError:
        if record.submission.kind == "candidate":
            return None
        raise
    segment_id = None if record == root else record.submission.request_id
    control = segment_control(initial, segment_id)
    if segment_id is not None:
        binding = read_continuation(initial, segment_id)
        assert record.submission.kind == "candidate_loop_resume"
        previous = load_record(record.config, record.submission.request.predecessor_operation_id)
        expected_segment = (
            None if previous.submission.kind == "candidate" else previous.submission.request_id
        )
        if (
            binding.predecessor_segment != expected_segment
            or binding.predecessor_receipt_digest
            != record.submission.request.expected_receipt_digest
            or binding.operator_advice != record.submission.request.operator_advice
        ):
            raise OperationFailure("integrity", "resume request disagrees with native binding")
    try:
        payload = read_bytes(control / "receipt.json")
    except FileNotFoundError:
        return None
    receipt = CandidateRunReceipt.model_validate_json(payload)
    if receipt.loop_trace is not None and receipt.loop_trace.segment_id != segment_id:
        raise OperationFailure("integrity", "receipt belongs to another loop segment")
    verify_candidate_records(
        saved,
        initial,
        expected_request=saved,
        expected_run_id=root.native_id.hex,
        workspace=Path(initial.workspace),
        receipt=receipt,
    )
    return receipt, hashlib.sha256(payload).hexdigest()


def successor_id(record: OperationRecord) -> UUID | None:
    try:
        binding = read_model(selected_control(record) / "successor.json", LoopContinuation)
    except FileNotFoundError:
        return None
    _, _, initial = root_inputs(record)
    if read_continuation(initial, binding.operation_id) != binding:
        raise OperationFailure("integrity", "loop successor changed")
    return binding.operation_id


def _paused_boundary(
    record: OperationRecord, *, code: Literal["loop_end", "loop_resume"]
) -> tuple[CandidateRunRequest, CandidateRunReceipt, OperationSnapshot]:
    """Shared evidence and process checks, independent of future execution."""
    from .read import bound, optional, read_operation

    config, operation_id = record.config, record.submission.request_id
    _, request, initial = claimed_inputs(record)
    snapshot = read_operation(config, operation_id)
    receipt = snapshot.receipt
    if (
        snapshot.process.status != "exited"
        or not isinstance(receipt, CandidateRunReceipt)
        or receipt.status != "paused"
        or receipt.loop_trace is None
        or not snapshot.receipt_digest
    ):
        raise OperationFailure(
            code,
            "resume requires an exited, verified paused segment"
            if code == "loop_resume"
            else "an exited, verified paused segment is required",
        )
    completion = optional(operation_path(config, operation_id) / "completion.json", Completion)
    if completion is None:
        raise OperationFailure(code, "paused operation has no bound completion")
    bound(record, completion)
    if completion.outcome != "native" or completion.receipt_digest != snapshot.receipt_digest:
        raise OperationFailure(code, "paused completion identity disagrees")
    try:
        require_clean(selected_control(record))
    except (OSError, ValueError) as error:
        raise OperationFailure(code, "paused segment lacks clean supervision") from error
    return request, initial, snapshot


def review_end_locked(config: OperationStoreConfig, operation_id: UUID) -> OperationSnapshot:
    """End completed work without requiring that another iteration can execute."""
    from .loop_recovery import failed_successor

    record = load_record(config, operation_id)
    _, _, snapshot = _paused_boundary(record, code="loop_end")
    successor = successor_id(record)
    if successor is not None and failed_successor(record) != successor:
        raise OperationFailure(
            "loop_end",
            "this segment has a successor; open the successor to Stop it, "
            "or use End loop there if it is paused",
        )
    return snapshot


def review_locked(config: OperationStoreConfig, operation_id: UUID) -> OperationSnapshot:
    from tools.candidate_worker.loop import stop_requested
    from tools.candidate_worker.loop_evidence import require_unused_next

    # Resume must never adopt or re-mint an unrecorded historical seed.
    record = load_record(config, operation_id)
    require_root_seed(_required_root_record(record))
    request, initial, snapshot = _paused_boundary(record, code="loop_resume")
    receipt = snapshot.receipt
    assert isinstance(receipt, CandidateRunReceipt) and receipt.loop_trace is not None
    if successor_id(record) is not None:
        raise OperationFailure("loop_resume", "paused segment already has a successor")
    loop = request.preview.document.definition.loop
    assert loop is not None
    if receipt.loop_trace.attempted_iterations >= loop.final_iteration or stop_requested(initial):
        raise OperationFailure("loop_resume", "loop is terminal")
    try:
        require_unused_next(request, initial, receipt.loop_trace.attempted_iterations)
    except ValueError as error:
        raise OperationFailure("loop_resume", "next iteration slot is not unused") from error
    return snapshot


def review_loop_resume(config: OperationStoreConfig, operation_id: UUID) -> OperationSnapshot:
    """Review one exited paused segment; its receipt_digest is the resume request's expectation."""
    config = validate_config(config)
    with locked_store(config, create=False):
        return review_locked(config, operation_id)


def admit(
    config: OperationStoreConfig,
    submission: CandidateLoopResumeOperation,
    launch_environment: Mapping[str, str],
    *,
    deferred: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Admit one Resume under the store lock; return the root's credential environment names.

    ``deferred`` names (a queued GPU segment's device selector) are not required
    from ``launch_environment``: the waiting child sets them once placed.
    """
    review = review_locked(config, submission.request.predecessor_operation_id)
    if review.receipt_digest != submission.request.expected_receipt_digest:
        raise OperationFailure("loop_resume", "reviewed paused receipt changed")
    root, saved, initial = root_inputs(
        load_record(config, submission.request.predecessor_operation_id)
    )
    assert root.submission.kind == "candidate"
    from tools.candidate_worker.child import verify_inputs

    try:
        # The same file-identity check the continuation child repeats; refusing here
        # keeps an edited input from consuming the single successor reservation.
        verify_inputs(saved, segment_control(initial, None))
    except (OSError, ValueError) as error:
        raise OperationFailure("loop_resume", "captured loop inputs changed") from error
    if runtime_identity() != root.runtime:
        raise OperationFailure("runtime", "continuation runtime changed")
    try:
        require_credentials(
            root.submission.request.selected_constructor_routes,
            tuple(n for n in root.submission.request.environment_names if n not in deferred),
            launch_environment,
        )
    except ValueError as error:
        raise OperationFailure("credentials", str(error)) from error
    return root.submission.request.environment_names


def reserve(record: OperationRecord) -> None:
    assert record.submission.kind == "candidate_loop_resume"
    previous = load_record(record.config, record.submission.request.predecessor_operation_id)
    _, _, initial = root_inputs(previous)
    native = read_segment(previous)
    if (
        native is None
        or native[0].loop_trace is None
        or native[1] != record.submission.request.expected_receipt_digest
    ):
        raise OperationFailure("integrity", "reviewed checkpoint changed before reservation")
    binding = LoopContinuation(
        run_id=initial.run_id,
        declaration_digest=initial.declaration_digest,
        operation_id=record.submission.request_id,
        predecessor_segment=native[0].loop_trace.segment_id,
        predecessor_receipt_digest=native[1],
        completed_iterations=native[0].loop_trace.attempted_iterations,
        operator_advice=record.submission.request.operator_advice,
    )
    # The private operation claim already exists. Any failed publication stays unresolved.
    control = segment_control(initial, binding.operation_id)
    with directory(segment_control(initial, None)) as descriptor, suppress(FileExistsError):
        os.mkdir("continuations", dir_fd=descriptor)
    with directory(control.parent) as descriptor:
        os.mkdir(control.name, dir_fd=descriptor)
    with directory(control) as descriptor:
        publish_bytes_write_once(
            f"/proc/self/fd/{descriptor}/continuation.json", encode_control(binding)
        )
    with directory(selected_control(previous)) as descriptor:
        publish_bytes_write_once(
            f"/proc/self/fd/{descriptor}/successor.json", encode_control(binding)
        )


def execute_resume(
    record: OperationRecord,
    *,
    cancel_requested: CancelProbe,
    host_grant: HostGrant | None = None,
    on_sandbox_spawn: SpawnObserver | None = None,
) -> None:
    """``on_sandbox_spawn``: a placed (host-ledger) segment publishes its sandbox."""
    # Read the selected binding against the admitted operation before native dispatch.
    read_segment(record)
    _, request, initial = root_inputs(record)
    binding = read_continuation(initial, record.submission.request_id)
    launch_continuation(
        request,
        initial,
        binding,
        cancel_requested=cancel_requested,
        host_grant=host_grant,
        on_sandbox_spawn=on_sandbox_spawn,
    )


def request_loop_pause(config: OperationStoreConfig, operation_id: UUID) -> LoopPause:
    from .read import read_operation

    config = validate_config(config)
    with locked_store(config, create=False):
        record = load_record(config, operation_id)
        root, _, initial = claimed_inputs(record)
        segment_id = None if record == root else record.submission.request_id
        marker = LoopPause(
            run_id=initial.run_id,
            declaration_digest=initial.declaration_digest,
            segment_id=segment_id,
        )
        control = segment_control(initial, segment_id)
        try:
            prior = read_model(control / "pause.json", LoopPause)
        except FileNotFoundError:
            prior = None
        if prior is not None:
            if prior != marker:
                raise OperationFailure("integrity", "Pause identity changed")
            return marker
        snapshot = read_operation(config, operation_id)
        if snapshot.receipt_available or snapshot.process.status != "alive":
            raise OperationFailure("not_running", "candidate is terminal or not confirmed running")
        with directory(control) as descriptor:
            publish_bytes_write_once(
                f"/proc/self/fd/{descriptor}/pause.json", encode_control(marker)
            )
        return marker
