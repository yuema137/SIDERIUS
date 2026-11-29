"""Returned native outcomes survive final Completion publication uncertainty.

Admission and scientific execution are typed doubles. Claims, native owners,
writer reservation, terminal publication and public readback remain real.
"""

import hashlib
import importlib
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from core.native_writer.ownership import acquire
from core.native_writer.resume import locked_registered_writer, reservation_name
from core.runtime_control.process_group import GroupCleanup, GroupObservation
from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS
from tools.candidate_operations import child, read_operation
from tools.candidate_operations.files import encode, publish, read_model
from tools.candidate_operations.models import Completion, OperationRecord, OperationStoreConfig
from tools.candidate_operations.native_chain_models import (
    NativeChainAdmission,
    NativeChainOperation,
    NativeChainOperationRequest,
)
from tools.candidate_operations.native_resume_models import (
    NativeChainResumeOperation,
    NativeChainResumeRequest,
    NativeResumeAdmission,
    NativeResumeReview,
    review_digest,
)
from tools.candidate_operations.process import environment, runtime_identity
from tools.candidate_operations.read import releasable
from tools.candidate_operations.store import claim, digest, locked_store, now
from tools.native_chain.observation import NativeChainCheckpointObservation, NativeChainEvidence
from tools.workspace_sandbox.runner import ExecutionResult, ObservedExecutionResult

native = importlib.import_module("tools.candidate_operations.native_chain")
resume = importlib.import_module("tools.candidate_operations.native_resume_execute")


def _exited_identity(path: Path) -> None:
    # Metadata-only child: publish its own real identity, then exit; no descendants.
    # run(timeout=...) kills/waits its direct child on timeout. It shares the test
    # PGID, so this helper never signals any process group or guesses an identity.
    source = """
import sys
from pathlib import Path
from tools.candidate_operations.files import read_model, publish
from tools.candidate_operations.models import OperationRecord
from tools.candidate_operations.process import current_identity
path = Path(sys.argv[1])
record = read_model(path / 'request.json', OperationRecord, private_file=True)
publish(path / 'process.json', current_identity(record))
"""
    subprocess.run(
        [sys.executable, "-c", source, str(path)],
        env=environment((), {}),
        check=True,
        timeout=CHILD_PROCESS_BOUND_SECONDS,
    )


def _claim(record: OperationRecord) -> Path:
    with locked_store(record.config) as store:
        return claim(store, record)


@pytest.fixture
def native_claim(tmp_path, monkeypatch, kind):
    envelope = tmp_path / "envelope"
    envelope.mkdir()
    capture = tmp_path / "capture.json"
    capture.write_text("synthetic admission input; capture verification is doubled")
    config = OperationStoreConfig(
        state_root=str(tmp_path / "state"),
        preparation_roots=(str(tmp_path),),
        candidate_roots=(str(tmp_path),),
    )
    request = NativeChainOperationRequest(
        capture_path=str(capture),
        capture_sha256=hashlib.sha256(capture.read_bytes()).hexdigest(),
        envelope=str(envelope),
        read_only=(),
        network=False,
        devices=(),
        environment_names=(),
        timeout_seconds=30,
        input_max_bytes=4096,
        max_iterations_observed=2,
        max_observation_bytes=1048576,
    )
    submission = NativeChainOperation(request_id=uuid4(), request=request)
    runtime = runtime_identity()
    git_directory, git_common_directory = (
        subprocess.check_output(
            ["git", "-C", runtime.source, "rev-parse", "--path-format=absolute", option],
            env=environment((), {}),
            text=True,
            timeout=CHILD_PROCESS_BOUND_SECONDS,
        ).strip()
        for option in ("--absolute-git-dir", "--git-common-dir")
    )
    admission = NativeChainAdmission(
        request_digest=digest(submission),
        capture_sha256=request.capture_sha256,
        workspace=str(envelope / "workspace"),
        final_iteration=2,
        run_name="fixture",
        recipe="native-standard-chain/v1",
        checkout=runtime.source,
        git_directory=git_directory,
        git_common_directory=git_common_directory,
        required_environment_names=(),
        input_files=(),
    )
    root = OperationRecord(
        native_id=uuid4(),
        submission=submission,
        request_digest=digest(submission),
        config=config,
        runtime=runtime,
        inputs=(),
        admitted_at=now(),
        native_chain_admission=admission,
    )
    path = _claim(root)
    evidence = NativeChainEvidence(
        availability="available",
        token_run_id="fixture-20261025T120000-123",
        token_sidecar_sha256=hashlib.sha256(b"fixture-20261025T120000-123").hexdigest(),
        checkpoints=(
            NativeChainCheckpointObservation(
                iteration=1,
                native_status="completed",
                integrity="verified",
                manifest_sha256="c" * 64,
                output_sha256="d" * 64,
                manifest_verified=True,
                artifact_verified=True,
            ),
            NativeChainCheckpointObservation(iteration=2, integrity="missing"),
        ),
    )
    observed = ObservedExecutionResult(
        execution=ExecutionResult(status="completed", returncode=0, elapsed_seconds=0.01),
        direct_child_reaped=True,
        cleanup=GroupCleanup(required=True, final=GroupObservation(status="absent")),
    )
    # Only fresh capture admission and scientific observation are doubled.
    monkeypatch.setattr(native, "review_native_chain_operation", lambda *a, **k: admission)
    monkeypatch.setattr(native, "captured", lambda *a: None)
    monkeypatch.setattr(native, "shell_arguments", lambda *a: ())
    monkeypatch.setattr(native, "sandbox_profile", lambda *a: None)
    monkeypatch.setattr(resume, "sandbox_profile", lambda *a: None)
    for module in (
        native,
        importlib.import_module("tools.candidate_operations.native_chain_read"),
        importlib.import_module("tools.candidate_operations.native_resume_read"),
    ):
        monkeypatch.setattr(module, "chain_evidence", lambda *a, **k: evidence)
    effects = []

    def scientific_effect(*args):
        effects.append(args)
        return observed

    monkeypatch.setattr(native, "run_observed", scientific_effect)
    monkeypatch.setattr(resume, "run_observed", scientific_effect)
    record = root
    if kind == "resume":
        native._fence(root)
        lease = acquire(Path(admission.workspace), capture_sha256=request.capture_sha256)
        lease.close(clean=True)
        Path(admission.workspace).mkdir()
        _exited_identity(path)
        done = native.publish_chain_terminal(root, path, observed)
        publish(path / "completion.json", done)
        assert read_operation(config, submission.request_id).state == "completed"
        with locked_registered_writer(Path(admission.workspace)) as guard:
            owner = guard.snapshot()
        admitted = NativeResumeAdmission(
            state_root=config.state_root,
            store_digest=hashlib.sha256(encode(config)).hexdigest(),
            root_operation_id=submission.request_id,
            predecessor_operation_id=submission.request_id,
            predecessor_completion_digest=hashlib.sha256(encode(done)).hexdigest(),
            baseline_operation_id=submission.request_id,
            baseline_terminal_digest=done.terminal_digest,
            root_request=request,
            root_admission=admission,
            owner=owner,
            evidence=evidence,
            start_iteration=2,
        )
        successor = NativeChainResumeOperation(
            request_id=uuid4(),
            request=NativeChainResumeRequest(
                predecessor_operation_id=submission.request_id,
                expected_review_digest=review_digest(admitted),
            ),
        )
        record = OperationRecord(
            native_id=uuid4(),
            submission=successor,
            request_digest=digest(successor),
            config=config,
            runtime=runtime,
            inputs=(),
            admitted_at=now(),
            native_resume_admission=admitted,
        )
        path = _claim(record)
        monkeypatch.setattr(
            resume,
            "review_locked",
            lambda *a, **k: NativeResumeReview(
                eligibility="ready",
                review_digest=review_digest(admitted),
                admission=admitted,
            ),
        )
    assert not (path / "process.json").exists()
    assert not (path / "completion.json").exists()
    return record, path, effects


@pytest.mark.parametrize("kind", ["chain", "resume"])
@pytest.mark.parametrize("write_first", [False, True], ids=["before-write", "after-write"])
def test_returned_native_completion_is_not_reclassified_on_publication_error(
    native_claim, monkeypatch, capsys, kind, write_first
):
    record, path, effects = native_claim
    request_bytes = (path / "request.json").read_bytes()
    attempts = []
    written = []
    original = child.publish

    def fail_once(target, value):
        if target == path / "completion.json":
            attempts.append(value)
            if len(attempts) == 1:
                if write_first:
                    original(target, value)
                    written.append(target.read_bytes())
                raise PermissionError("private-publication-sentinel")
        return original(target, value)

    monkeypatch.setattr(child, "publish", fail_once)
    monkeypatch.setattr(sys, "argv", ["operation-child", str(path)])
    assert child.main() == 1
    assert len(attempts) == 1
    completion = attempts[0]
    assert isinstance(completion, Completion) and completion.outcome == "native_chain"
    assert len(effects) == 1
    assert capsys.readouterr().err == "operation wrapper could not publish a trusted outcome\n"
    terminal = path / "native-chain-terminal.json"
    assert completion.terminal_digest == hashlib.sha256(terminal.read_bytes()).hexdigest()
    assert (path / "request.json").read_bytes() == request_bytes
    assert not (path / "spawn_failure.json").exists()
    if write_first:
        assert (path / "completion.json").read_bytes() == written[0] == encode(completion)
        assert read_model(path / "completion.json", Completion, private_file=True) == completion
    else:
        assert not (path / "completion.json").exists()
    if kind == "resume":
        admitted = record.native_resume_admission
        with locked_registered_writer(Path(admitted.root_admission.workspace)) as guard:
            assert (
                guard.state.read_bytes(reservation_name(admitted.predecessor_operation_id))
                is not None
            )
    else:
        assert (
            Path(record.submission.request.envelope) / ".native-chain-operation/binding.json"
        ).exists()
    snapshot = read_operation(record.config, record.submission.request_id)
    assert snapshot.process.status == "alive"
    assert snapshot.state == ("completed" if write_first else "active")
    assert not releasable(record.config, record.submission.request_id)


@pytest.mark.parametrize("kind", ["chain", "resume"])
def test_returned_native_completion_publishes_normally(native_claim, kind):
    record, path, effects = native_claim
    assert child.execute(path) == 0
    assert len(effects) == 1
    assert (
        read_model(path / "completion.json", Completion, private_file=True).outcome
        == "native_chain"
    )
    snapshot = read_operation(record.config, record.submission.request_id)
    assert snapshot.state == "completed" and snapshot.finishing
    assert not releasable(record.config, record.submission.request_id)
