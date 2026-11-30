"""Admission failures and pre-dispatch confirmation interleavings (#1394)."""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS
from tests.unit.tools.candidate_operations.test_operation_scheduler import (
    KEY,
    _gpu_operation,
    _ledger,
    _operation_dir,
    _reservations,
    _session_leader,
    _store,
    children,
    processes,
)
from tests.unit.tools.candidate_worker.conftest import prepared
from tools.candidate_operations import (
    LogReadRequest,
    host_admission,
    read_operation,
    read_operation_log,
    submit,
    submit_operation,
)
from tools.candidate_operations import child as operation_child
from tools.candidate_operations.files import publish
from tools.candidate_operations.host_ledger import locked_ledger, read_state, sweep
from tools.candidate_operations.process import session_members
from tools.candidate_operations.read import releasable
from tools.candidate_operations.store import load_record


def test_confirmation_contention_has_a_distinct_durable_reason(
    prepared, tmp_path, children, monkeypatch
):
    """A real flock timeout must not look like a revoked entry or permit dispatch."""
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    operation = _gpu_operation(prepared, 1.0)
    submit_operation(store, operation, launch_environment=KEY, host=host)
    launched = []
    monkeypatch.setattr(operation_child, "launch_candidate", lambda *a, **k: launched.append(a))
    monkeypatch.setattr("tools.candidate_operations.host_ledger.LEDGER_LOCK_WAIT_SECONDS", 0.01)
    path = _operation_dir(store, operation)
    with locked_ledger(host.ledger_root):
        assert operation_child.execute(path) == 1
    completion = json.loads((path / "completion.json").read_text())
    assert (completion["outcome"], completion["reason"]) == (
        "pre_dispatch_failure",
        "host_reservation_busy",
    )
    assert not launched
    assert [entry.operation_id for entry in _reservations(host)] == [operation.request_id]


@pytest.mark.parametrize(
    "marker", ["host_reservation.json", "placement.json", "host_grant.json", "queued.json"]
)
@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_publication_failure_releases_only_the_unspawned_entry(
    prepared, tmp_path, children, monkeypatch, marker, failure
):
    """Every admission marker can fail after the entry write; a live submitter must
    not hold that capacity or FIFO slot indefinitely. Earlier entries survive."""
    from tests.helpers.candidate_fanout import fanout_request
    from tools.candidate_worker.parallel_models import CapabilityResources, ParallelDispatch

    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    first = _gpu_operation(prepared, 3.0)
    submit_operation(store, first, launch_environment=KEY, host=host)
    store = _store(tmp_path, "other")
    operation = _gpu_operation(prepared, 3.0 if marker == "queued.json" else 1.0)
    if marker == "host_grant.json":
        request = fanout_request(operation.request, 2)
        parallel = ParallelDispatch(
            capabilities={
                "implementation": CapabilityResources(gpu=False, host_memory_gib=1.0, cpu_slots=1)
            }
        )
        operation = operation.model_copy(
            update={"request": request.model_copy(update={"parallel": parallel})}
        )

    original_error = failure("injected secret publication failure")
    published_before_failure = {}

    def failing_publish(path, value):
        if path.name == marker:
            published_before_failure.update(
                {item.name: item.read_bytes() for item in path.parent.iterdir()}
            )
            raise original_error
        publish(path, value)

    monkeypatch.setattr("tools.candidate_operations.host_admission.publish", failing_publish)
    with pytest.raises(failure) as refused:
        submit_operation(store, operation, launch_environment=KEY, host=host)
    assert refused.value is original_error
    with locked_ledger(host.ledger_root) as root:
        state = read_state(root)
    assert [entry.operation_id for entry in state.entries()] == [first.request_id]
    assert state.next_ordinal == 2  # claim and ordinal remain durable, never reused
    assert len(children.children) == 1
    path = _operation_dir(store, operation)
    record = load_record(store, operation.request_id)
    assert "request.json" in published_before_failure
    assert {
        name: (path / name).read_bytes() for name in published_before_failure
    } == published_before_failure
    assert not (path / "completion.json").exists()
    assert not (path / "spawn_failure.json").exists()
    snapshot = read_operation(store, operation.request_id)
    assert (snapshot.state, snapshot.reason) == ("unknown", "outcome_unresolved")
    assert not releasable(store, operation.request_id)
    chunk = read_operation_log(
        store, LogReadRequest(operation_id=operation.request_id, kind="operation")
    )
    assert not chunk.missing
    assert json.loads(chunk.text) == {
        "format": "candidate-operation-submission-diagnostic/v1",
        "operation_id": str(operation.request_id),
        "request_digest": record.request_digest,
        "phase": "host_reservation_publication",
        "reason": "submission_interrupted",
    }
    assert "secret" not in chunk.text


def test_killed_submitter_swept_before_child_identity_cannot_dispatch(
    prepared, tmp_path, monkeypatch
):
    """Kill the submitter before bind while a placeholder session remains observable.
    After sweep, this test process invokes execute and checks that the released
    placement cannot dispatch (#1108/#1394).
    """
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    operation = _gpu_operation(prepared, 1.0)
    read_fd, write_fd = os.pipe()

    def spawn(path, env):
        child = _session_leader()
        os.write(write_fd, str(child.pid).encode())
        return child

    def killed_before_bind(*args):
        os.kill(os.getpid(), signal.SIGKILL)

    monkeypatch.setattr("tools.candidate_operations.submit.spawn", spawn)
    monkeypatch.setattr(
        "tools.candidate_operations.host_admission.LedgerSlot.spawned", killed_before_bind
    )
    submitter = os.fork()
    if submitter == 0:
        os.close(read_fd)
        try:
            submit_operation(store, operation, launch_environment=KEY, host=host)
        finally:
            os._exit(1)
    os.close(write_fd)
    child_pid = None
    try:
        _, status = os.waitpid(submitter, 0)
        payload = os.read(read_fd, 32)
        child_pid = int(payload) if payload else None
        assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
        assert child_pid is not None
        os.kill(child_pid, 0)  # the placeholder session leader remains observable
        path = _operation_dir(store, operation)
        assert not (path / "process.json").exists()
        with locked_ledger(host.ledger_root) as root:
            (entry,) = read_state(root).reservations
            assert entry.process is None
            assert entry.submitter is not None and entry.submitter.pid == submitter
            assert sweep(root).entries() == ()
        launched = []
        monkeypatch.setattr(operation_child, "launch_candidate", lambda *a, **k: launched.append(a))
        # Invoke the child entrypoint in this test process, not in the placeholder.
        assert operation_child.execute(path) == 1
        assert (path / "process.json").exists()
        completion = json.loads((path / "completion.json").read_text())
        assert completion["reason"] == "host_reservation_unconfirmed"
        assert completion["outcome"] == "pre_dispatch_failure"
        assert not launched
    finally:
        os.close(read_fd)
        if child_pid is not None:
            os.killpg(child_pid, signal.SIGKILL)


def _assert_only_unspawned_entry_removed(host, store, operation, before, claim_bytes, children):
    with locked_ledger(host.ledger_root) as root:
        after = read_state(root)
    assert tuple(after.entries()) == tuple(before.entries())
    assert after.next_ordinal == before.next_ordinal + 1
    path = _operation_dir(store, operation)
    assert (path / "request.json").read_bytes() == claim_bytes
    # A pre-spawn reservation error must not be relabelled as a Popen failure.
    assert not (path / "spawn_failure.json").exists()
    assert len(children.children) == 1  # only the earlier, still-held operation


@pytest.mark.parametrize("failure", [KeyboardInterrupt, OSError])
@pytest.mark.parametrize("vram", [1.0, 3.0], ids=["placed", "queued"])
def test_ledger_replace_interrupt_releases_only_the_unspawned_entry(
    prepared, tmp_path, children, monkeypatch, failure, vram
):
    """The real replace completed inside write_state before publication raised."""
    from core import durable_io
    from tools.candidate_operations.host_ledger import LEDGER_FILE

    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    submit_operation(
        _store(tmp_path, "prior-store"),
        _gpu_operation(prepared, 3.0),
        launch_environment=KEY,
        host=host,
    )
    with locked_ledger(host.ledger_root) as root:
        before = read_state(root)
    operation = _gpu_operation(prepared, vram)
    replaced = []
    real_replace = durable_io.os.replace

    def interrupt_after_replace(source, target):
        real_replace(source, target)
        if replaced or Path(target).name != LEDGER_FILE:
            return
        current = read_state(Path(host.ledger_root))
        assert operation.request_id in {entry.operation_id for entry in current.entries()}
        replaced.append((_operation_dir(store, operation) / "request.json").read_bytes())
        raise failure("interrupted after ledger replace")

    monkeypatch.setattr(durable_io.os, "replace", interrupt_after_replace)
    with pytest.raises(failure):
        submit_operation(store, operation, launch_environment=KEY, host=host)
    assert len(replaced) == 1, "The failure must follow a real published reservation"
    _assert_only_unspawned_entry_removed(host, store, operation, before, replaced[0], children)


@pytest.mark.parametrize("failure", [KeyboardInterrupt, OSError])
@pytest.mark.parametrize("vram", [1.0, 3.0], ids=["placed", "queued"])
def test_reserve_return_interrupt_is_guarded_before_spawn(
    prepared, tmp_path, children, failure, vram
):
    """Interrupt the caller after reserve really returns, outside reserve's frame."""
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    submit_operation(
        _store(tmp_path, "prior-store"),
        _gpu_operation(prepared, 3.0),
        launch_environment=KEY,
        host=host,
    )
    with locked_ledger(host.ledger_root) as root:
        before = read_state(root)
    operation = _gpu_operation(prepared, vram)
    returned = []
    interrupted = []
    reserve_code = host_admission.LedgerSlot.reserve.__code__
    caller_code = submit._claim_and_spawn.__code__

    def interrupt_caller(frame, event, arg):
        if event == "return" and frame.f_code is reserve_code:
            assert frame.f_locals["record"].submission.request_id == operation.request_id
            returned.append((_operation_dir(store, operation) / "request.json").read_bytes())
        if event == "line" and frame.f_code is caller_code and returned:
            interrupted.append(frame.f_lineno)
            raise failure("interrupted after reserve returned")
        return interrupt_caller

    previous_trace = sys.gettrace()
    try:
        sys.settrace(interrupt_caller)
        with pytest.raises(failure):
            submit_operation(store, operation, launch_environment=KEY, host=host)
    finally:
        sys.settrace(previous_trace)
    assert len(returned) == len(interrupted) == 1
    _assert_only_unspawned_entry_removed(host, store, operation, before, returned[0], children)


def test_real_unconfirmed_child_cannot_dispatch_after_spawn_interrupt(
    prepared, tmp_path, children, processes, monkeypatch
):
    """A real child, unlike a missing PID file, proves the confirmation gate is needed."""
    host, store = _ledger(tmp_path), _store(tmp_path, "store")
    earlier = _gpu_operation(prepared, 1.0)
    submit_operation(_store(tmp_path, "prior-store"), earlier, launch_environment=KEY, host=host)
    operation = _gpu_operation(prepared, 1.0)
    dispatched = tmp_path / "native-dispatched"
    started = []
    probe = """
import sys
from pathlib import Path
from tools.candidate_operations import child
def native_marker(*args, **kwargs):
    Path(sys.argv[2]).write_text("native dispatched")
child.launch_candidate = native_marker
raise SystemExit(child.execute(Path(sys.argv[1])))
"""

    def forked_then_interrupted(path, env):
        process = subprocess.Popen(
            [sys.executable, "-c", probe, str(path), str(dispatched)],
            cwd=Path(__file__).resolve().parents[4],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        started.append(process)
        processes.append(process)
        raise KeyboardInterrupt("interrupted after actual child creation")

    monkeypatch.setattr("tools.candidate_operations.submit.spawn", forked_then_interrupted)
    with pytest.raises(KeyboardInterrupt):
        submit_operation(store, operation, launch_environment=KEY, host=host)
    assert len(started) == 1
    process = started[0]
    _, error = process.communicate(timeout=CHILD_PROCESS_BOUND_SECONDS)
    assert process.returncode == 1, error
    assert session_members(process.pid) == 0
    path = _operation_dir(store, operation)
    identity = json.loads((path / "process.json").read_text())
    assert identity["pid"] == process.pid
    assert identity["operation_id"] == str(operation.request_id)
    completion = json.loads((path / "completion.json").read_text())
    assert (
        identity["request_digest"]
        == completion["request_digest"]
        == load_record(store, operation.request_id).request_digest
    )
    assert (completion["outcome"], completion["reason"]) == (
        "pre_dispatch_failure",
        "host_reservation_unconfirmed",
    )
    assert not dispatched.exists()
    assert not (path / "spawn_failure.json").exists()
    assert [entry.operation_id for entry in _reservations(host)] == [earlier.request_id]
