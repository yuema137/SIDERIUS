"""Inert pre-wrapper failure logs, preserving submission and cleanup authority."""

import hashlib
import importlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.unit.tools.candidate_operations.test_operation_scheduler import (
    KEY,
    _gpu_operation,
    _ledger,
    _operation_dir,
    _store,
    children,
    processes,
)
from tests.unit.tools.candidate_operations.test_reader import native_fixture
from tests.unit.tools.candidate_worker.conftest import prepared
from tools.candidate_console.service import CandidateConsole
from tools.candidate_operations import (
    LogReadRequest,
    host_admission,
    read_operation,
    read_operation_log,
    reservation_diagnostic,
    submit_operation,
)
from tools.candidate_operations.cancel import request_cancel
from tools.candidate_operations.files import publish
from tools.candidate_operations.models import Completion, OperationFailure
from tools.candidate_operations.process import identity_of
from tools.candidate_operations.read import releasable


def _fail_placement(monkeypatch, error, before=None):
    def failed(path, value):
        if path.name == "placement.json":
            if before is not None:
                before(path.parent)
            raise error
        publish(path, value)

    monkeypatch.setattr(host_admission, "publish", failed)


def test_diagnostic_replay_routes_and_no_authority(
    prepared, tmp_path, children, monkeypatch, capsys
):
    """A legal fault produces a raw log; it cannot release, cancel or redispatch the claim."""
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    operation = _gpu_operation(prepared, 1.0)
    primary = OSError("secret-primary")
    _fail_placement(monkeypatch, primary)
    with pytest.raises(OSError) as escaped:
        submit_operation(store, operation, launch_environment=KEY, host=host)
    assert escaped.value is primary
    path = _operation_dir(store, operation)
    original_log = (path / "operation.log").read_bytes()
    snapshot = read_operation(store, operation.request_id)
    assert (snapshot.state, snapshot.reason) == ("unknown", "outcome_unresolved")
    assert not releasable(store, operation.request_id)
    assert submit_operation(store, operation, launch_environment={}).observation == "existing"
    assert (path / "operation.log").read_bytes() == original_log
    with pytest.raises(OperationFailure) as busy:
        submit_operation(
            store,
            operation.model_copy(update={"request_id": uuid4()}),
            launch_environment=KEY,
            host=host,
        )
    assert busy.value.detail.code == "busy"
    with pytest.raises(OperationFailure) as cancel:
        request_cancel(store, operation.request_id)
    assert cancel.value.detail.code == "starting"
    assert not children.children

    # Existing console routes consume the same typed snapshot/raw log, without new fields.
    service = SimpleNamespace(config=SimpleNamespace(operation_store=store))
    view_before = CandidateConsole.status(service, operation.request_id).model_dump(
        exclude={"observed_at"}
    )
    query = LogReadRequest(operation_id=operation.request_id, kind="operation", max_bytes=17)
    first = CandidateConsole.log(service, query)
    assert first.text.encode() == original_log[:17] and first.next_offset == 17
    remainder = read_operation_log(
        store, query.model_copy(update={"offset": 17, "max_bytes": 65536})
    )
    assert first.text + remainder.text == original_log.decode()
    cli = importlib.import_module("tools.candidate_operations.__main__")
    config_file = tmp_path / "store.json"
    config_file.write_text(store.model_dump_json())
    monkeypatch.setattr(
        "sys.argv",
        [
            "candidate_operations",
            "log",
            "--store-config",
            str(config_file),
            "--operation-id",
            str(operation.request_id),
            "--kind",
            "operation",
        ],
    )
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["text"].encode() == original_log

    for text in (
        b"{broken",
        b'{"operation_id":"wrong","outcome":"native"}',
        b"spawn_failed completed",
    ):
        (path / "operation.log").write_bytes(text)
        assert read_operation(store, operation.request_id).model_dump(
            exclude={"observed_at"}
        ) == snapshot.model_dump(exclude={"observed_at"})
        assert not releasable(store, operation.request_id)
        assert (
            CandidateConsole.status(service, operation.request_id).model_dump(
                exclude={"observed_at"}
            )
            == view_before
        )
    (path / "operation.log").unlink()
    assert (
        CandidateConsole.status(service, operation.request_id).model_dump(exclude={"observed_at"})
        == view_before
    )


@pytest.mark.parametrize("cleanup_fails", [False, True])
@pytest.mark.parametrize("sink_failure", [None, "before", "after", "interrupt", "exit"])
def test_error_precedence_and_optional_sink(
    prepared, tmp_path, children, monkeypatch, cleanup_fails, sink_failure
):
    """Neither optional publication nor a second interrupt replaces the active failure."""
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    operation = _gpu_operation(prepared, 1.0)
    primary = KeyboardInterrupt("primary secret")
    cleanup_error = OSError("cleanup secret")
    _fail_placement(monkeypatch, primary)
    cleanup = host_admission.LedgerSlot.spawn_failed

    def failed_cleanup(slot, operation_id):
        cleanup(slot, operation_id)
        raise cleanup_error

    if cleanup_fails:
        monkeypatch.setattr(host_admission.LedgerSlot, "spawn_failed", failed_cleanup)

    def failed_sink(path, model):
        if sink_failure == "after":
            publish(path, model)
        if sink_failure == "interrupt":
            raise KeyboardInterrupt("sink secret")
        if sink_failure == "exit":
            raise SystemExit("sink secret")
        raise OSError("sink secret")

    if sink_failure is not None:
        monkeypatch.setattr(reservation_diagnostic, "publish", failed_sink)
    with pytest.raises(BaseException) as escaped:
        submit_operation(store, operation, launch_environment=KEY, host=host)
    assert escaped.value is (cleanup_error if cleanup_fails else primary)
    if cleanup_fails:
        assert escaped.value.__context__ is primary
    path = _operation_dir(store, operation)
    assert (path / "operation.log").exists() == (sink_failure in {None, "after"})
    assert not children.children
    assert not (path / "completion.json").exists()
    assert not (path / "spawn_failure.json").exists()
    assert not releasable(store, operation.request_id)


@pytest.mark.parametrize("private", [False, True])
def test_existing_non_json_log_is_never_overwritten(
    prepared, tmp_path, children, monkeypatch, private
):
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    operation = _gpu_operation(prepared, 1.0)
    sentinel = b"existing non-json log\xff"

    def seed_log(path):
        (path / "operation.log").write_bytes(sentinel)
        (path / "operation.log").chmod(0o600 if private else 0o644)

    _fail_placement(monkeypatch, OSError("primary"), seed_log)
    with pytest.raises(OSError):
        submit_operation(store, operation, launch_environment=KEY, host=host)
    path = _operation_dir(store, operation)
    assert (path / "operation.log").read_bytes() == sentinel
    query = LogReadRequest(operation_id=operation.request_id, kind="operation")
    if private:
        assert read_operation_log(store, query).text == sentinel.decode(errors="replace")
    else:
        with pytest.raises(OperationFailure, match="owned mode"):
            read_operation_log(store, query)


def test_native_terminal_ignores_diagnostic_text(admitted):
    """A bound native Completion and actual exited process retain terminal/release authority."""
    store, submission, record, path, control, _ = native_fixture(admitted)
    with subprocess.Popen(["/bin/true"]) as process:
        publish(path / "process.json", identity_of(record, process.pid))
        process.wait(timeout=5)
    publish(
        path / "completion.json",
        Completion(
            operation_id=submission.request_id,
            request_digest=record.request_digest,
            outcome="native",
            receipt_digest=hashlib.sha256((control / "receipt.json").read_bytes()).hexdigest(),
            reason="native_terminal",
        ),
    )
    before = read_operation(store, submission.request_id).model_dump(exclude={"observed_at"})
    assert before["state"] == "completed"
    assert releasable(store, submission.request_id)
    for text in (b"submission_interrupted", b'{"reason":"spawn_failed"}', b"bad json"):
        (path / "operation.log").write_bytes(text)
        assert (
            read_operation(store, submission.request_id).model_dump(exclude={"observed_at"})
            == before
        )
        assert releasable(store, submission.request_id)


@pytest.mark.parametrize("failure", [OSError, RuntimeError])
def test_no_diagnostic_on_normal_or_spawn_attempt(admitted, monkeypatch, failure):
    """Only the reserve interval may call the helper; post-attempt errors retain their owner."""
    store, submission, _ = admitted
    submit = importlib.import_module("tools.candidate_operations.submit")

    def forbidden(*args):
        pytest.fail("diagnostic invoked outside pre-spawn failure")

    monkeypatch.setattr(submit, "write_reservation_diagnostic", forbidden)
    monkeypatch.setattr(submit, "spawn", lambda *args: None)
    assert submit_operation(store, submission, launch_environment={}).observation == "starting"
    # A separate store and UUID are necessary; existing-ID lookup never spawns again.
    store = store.model_copy(update={"state_root": str(Path(store.state_root).parent / "other")})
    submission = submission.model_copy(update={"request_id": uuid4()})
    error = failure("spawn")

    def failed_spawn(*args):
        raise error

    monkeypatch.setattr(submit, "spawn", failed_spawn)
    if failure is OSError:
        assert (
            submit_operation(store, submission, launch_environment={}).observation
            == "operation_failed"
        )
        assert releasable(store, submission.request_id)
    else:
        with pytest.raises(RuntimeError) as escaped:
            submit_operation(store, submission, launch_environment={})
        assert escaped.value is error
        assert read_operation(store, submission.request_id).state == "unknown"
        assert not releasable(store, submission.request_id)
