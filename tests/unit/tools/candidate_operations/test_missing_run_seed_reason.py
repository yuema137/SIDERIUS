"""A legal seedless record reports only the stage its child actually refused."""

import json
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from tests.unit.tools.candidate_operations.test_operation_scheduler import (
    _gpu_operation,
    _ledger,
    _store,
)
from tests.unit.tools.candidate_operations.test_reusable import prepared_operation
from tests.unit.tools.candidate_prepare.test_reusable_preparation import direct_child, reusable
from tests.unit.tools.candidate_worker.conftest import prepared
from tools.candidate_operations import (
    CandidateOperation,
    OperationStoreConfig,
    PrepareOperation,
    child,
    read_operation,
)
from tools.candidate_operations.files import read_model
from tools.candidate_operations.host_admission import host_slot
from tools.candidate_operations.host_ledger import (
    HostScheduling,
    locked_ledger,
    read_state,
    without,
)
from tools.candidate_operations.host_queue import HostQueueTicket, _poll
from tools.candidate_operations.models import OperationRecord, RuntimeIdentity
from tools.candidate_operations.process import runtime_identity
from tools.candidate_operations.store import claim, digest, load_record, locked_store, now
from tools.candidate_operations.submit import capture_inputs

__all__ = ["direct_child", "prepared", "prepared_operation", "reusable"]


def _claim_legacy(
    config: OperationStoreConfig,
    submission: PrepareOperation | CandidateOperation,
    host: HostScheduling | None = None,
    *,
    runtime: RuntimeIdentity | None = None,
) -> tuple[OperationRecord, Path]:
    # Validate a supported pre-seed shape before claim; do not bypass its schema.
    record = OperationRecord.model_validate(
        {
            "native_id": uuid4(),
            "submission": submission,
            "request_digest": digest(submission),
            "config": config,
            "runtime": runtime or runtime_identity(),
            "inputs": capture_inputs(submission),
            "admitted_at": now(),
        }
    )
    assert record.run_seed is None
    with locked_store(config) as root, host_slot(host, config, submission) as slot:
        path = claim(root, record)
        slot.reserve(path, record)
    assert load_record(config, submission.request_id) == record
    return record, path


def _execute_without_dispatch(record: OperationRecord, path: Path, monkeypatch, expected: str):
    before = (path / "request.json").read_bytes()
    assert "run_seed" not in json.loads(before)
    forbidden = Mock(
        side_effect=AssertionError("seedless operation entered native work or minted a seed")
    )
    for name in ("prepare_candidate", "prepare_reusable_candidate", "launch_candidate"):
        monkeypatch.setattr(child, name, forbidden)
    monkeypatch.setattr("core.seeding.generate_run_seed", forbidden)
    monkeypatch.setattr("core.seeding.resolve_run_seed", forbidden)
    monkeypatch.setattr("tools.candidate_operations.seed_admission.resolve_run_seed", forbidden)
    assert child.execute(path) == 1
    completion = json.loads((path / "completion.json").read_bytes())
    assert (completion["outcome"], completion["reason"]) == ("pre_dispatch_failure", expected)
    snapshot = read_operation(record.config, record.submission.request_id)
    assert (snapshot.state, snapshot.reason) == ("operation_failed", expected)
    assert snapshot.run_seed is None
    assert (path / "request.json").read_bytes() == before
    forbidden.assert_not_called()
    return completion


def _queued_legacy(prepared, tmp_path):
    host = _ledger(tmp_path)
    first = _gpu_operation(prepared, 3.0)
    _claim_legacy(_store(tmp_path, "blocker"), first, host)
    submission = _gpu_operation(prepared, 3.0)
    record, path = _claim_legacy(_store(tmp_path, "queued"), submission, host)
    with locked_ledger(host.ledger_root) as root:
        state = read_state(root)
        assert [item.operation_id for item in state.queued] == [submission.request_id]
    return host, first, record, path


@pytest.mark.parametrize("ingress", ["plain", "placed", "queued"])
def test_missing_seed_reports_its_own_reason_after_successful_gates(
    admitted, prepared, tmp_path, monkeypatch, ingress
):
    if ingress == "plain":
        config, submission, _ = admitted
        record, path = _claim_legacy(config, submission)
    elif ingress == "placed":
        record, path = _claim_legacy(
            _store(tmp_path, "placed"), _gpu_operation(prepared, 1.0), _ledger(tmp_path)
        )
        assert (path / "placement.json").exists()
    else:
        host, first, record, path = _queued_legacy(prepared, tmp_path)
        with locked_ledger(host.ledger_root) as root:
            # This fixture never spawned the blocking reservation's child.
            without(root, first.request_id)
        ticket = read_model(path / "queued.json", HostQueueTicket, private_file=True)
        assert _poll(ticket, record.submission.request_id) is not None
        # A real prior ledger poll promoted it. The child still follows its queue
        # ticket, adopts that held placement and publishes placement.json itself.
        with locked_ledger(host.ledger_root) as root:
            assert not read_state(root).queued
        assert not (path / "placement.json").exists()
        monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "fixture-inherited")
    completion = _execute_without_dispatch(record, path, monkeypatch, "run_seed_missing")
    if ingress != "plain":
        assert completion["host_placement"]["placement"]["reserved"]["unit_id"] == str(
            record.submission.request_id
        )


def test_verified_reusable_candidate_missing_seed_is_not_verification_failure(
    prepared_operation, monkeypatch
):
    config, submission, envelope = prepared_operation
    record, path = _claim_legacy(config, submission)
    _execute_without_dispatch(record, path, monkeypatch, "run_seed_missing")
    assert not (envelope / "workspace").exists()


@pytest.mark.parametrize("upstream", ["runtime", "reservation", "queue"])
def test_earlier_refusals_keep_their_stage_with_a_missing_seed(
    admitted, prepared, tmp_path, monkeypatch, upstream
):
    if upstream == "runtime":
        config, submission, _ = admitted
        runtime = RuntimeIdentity.model_validate(
            runtime_identity().model_dump() | {"revision": "old-runtime"}
        )
        record, path = _claim_legacy(config, submission, runtime=runtime)
        expected = "runtime_binding_failed"
    elif upstream == "reservation":
        host = _ledger(tmp_path)
        record, path = _claim_legacy(
            _store(tmp_path, "placed"), _gpu_operation(prepared, 1.0), host
        )
        with locked_ledger(host.ledger_root) as root:
            without(root, record.submission.request_id)
        expected = "host_reservation_unconfirmed"
    else:
        host, _, record, path = _queued_legacy(prepared, tmp_path)
        with locked_ledger(host.ledger_root) as root:
            without(root, record.submission.request_id)
        expected = "host_queue_failed"
    _execute_without_dispatch(record, path, monkeypatch, expected)


def test_reusable_refusal_precedes_the_missing_seed(prepared_operation, monkeypatch):
    config, submission, envelope = prepared_operation
    record, path = _claim_legacy(config, submission)
    (envelope / "binding.json").write_bytes(b"changed after claim")
    _execute_without_dispatch(record, path, monkeypatch, "reusable_preparation_failed")


@pytest.mark.parametrize("reason", ["host_reservation_unconfirmed", "future_pre_dispatch_reason"])
def test_existing_completion_reason_strings_remain_readable_without_rewrite(admitted, reason):
    from tools.candidate_operations.files import publish
    from tools.candidate_operations.models import Completion

    config, submission, _ = admitted
    record, path = _claim_legacy(config, submission)
    publish(
        path / "completion.json",
        Completion(
            operation_id=submission.request_id,
            request_digest=record.request_digest,
            outcome="pre_dispatch_failure",
            reason=reason,
        ),
    )
    before = (path / "completion.json").read_bytes()
    request = (path / "request.json").read_bytes()
    snapshot = read_operation(config, submission.request_id)
    assert (snapshot.state, snapshot.reason, snapshot.run_seed) == (
        "operation_failed",
        reason,
        None,
    )
    assert (path / "completion.json").read_bytes() == before
    assert (path / "request.json").read_bytes() == request
