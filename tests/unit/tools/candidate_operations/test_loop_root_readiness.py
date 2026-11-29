"""Real root publication and terminal evidence; scientific/provider effects stay offline."""

import importlib
import multiprocessing
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS
from tests.unit.tools.candidate_worker.conftest import prepared as prepared
from tests.unit.tools.candidate_worker.test_finite_loop import loop_request
from tests.unit.tools.candidate_worker.test_finite_loop import loop_tuner as loop_tuner
from tests.unit.tools.candidate_worker.test_interpretation import (
    interpretation_provider as interpretation_provider,
)
from tests.unit.tools.candidate_worker.test_loop_resume import process_segments as process_segments
from tests.unit.tools.candidate_worker.test_native import native_runner as native_runner
from tests.unit.tools.candidate_worker.test_training import training_runner as training_runner
from tools.candidate_operations import (
    CandidateLoopResumeOperation,
    CandidateLoopResumeRequest,
    CandidateOperation,
    OperationStoreConfig,
    read_operation,
    request_loop_pause,
    request_loop_stop,
    review_loop_resume,
    submit_operation,
)
from tools.candidate_operations.files import publish
from tools.candidate_operations.models import Completion, OperationFailure
from tools.candidate_operations.store import load_record, native_directory, operation_path

CONTROLS = (request_loop_stop, request_loop_pause, review_loop_resume)


def _submission(prepared, tmp_path):
    config = OperationStoreConfig(
        state_root=str(tmp_path / "operations"),
        preparation_roots=(str(tmp_path),),
        candidate_roots=(str(tmp_path),),
    )
    return config, CandidateOperation(request_id=uuid4(), request=loop_request(prepared, 3))


def _refused_controls(config, operation_id, code):
    for control in CONTROLS:
        with pytest.raises(OperationFailure) as refused:
            control(config, operation_id)
        assert refused.value.detail.code == code


@pytest.fixture
def paused_root(
    prepared, tmp_path, loop_tuner, interpretation_provider, process_segments, monkeypatch
):
    from tools.candidate_worker import training

    config, submission = _submission(prepared, tmp_path)
    tune = training.HyperparamTuningAgent.run

    def pause(self, value):
        output = tune(self, value)
        request_loop_pause(config, submission.request_id)
        return output

    monkeypatch.setattr(training.HyperparamTuningAgent, "run", pause)
    submit_operation(config, submission, launch_environment={"OPENAI_API_KEY": "offline-stub"})
    process_segments()
    snapshot = read_operation(config, submission.request_id)
    assert snapshot.receipt is not None and snapshot.receipt.status == "paused", snapshot
    directory = operation_path(config, submission.request_id)
    completion = Completion.model_validate_json((directory / "completion.json").read_bytes())
    assert completion.outcome == "native" and completion.receipt_digest == snapshot.receipt_digest
    return config, submission, Path(snapshot.receipt.workspace) / "candidate_run", directory


def test_launch_only_publication_is_unproven_without_new_control_writes(
    prepared, tmp_path, loop_tuner, interpretation_provider, process_segments, monkeypatch
):
    launch = importlib.import_module("tools.candidate_worker.launch")
    real_publish = launch.publish
    context = multiprocessing.get_context("fork")
    published, release = context.Event(), context.Event()

    def gate(path, model, **kwargs):
        real_publish(path, model, **kwargs)
        if path.name == "launch.json":
            published.set()
            assert release.wait(CHILD_PROCESS_BOUND_SECONDS)

    monkeypatch.setattr(launch, "publish", gate)
    config, submission = _submission(prepared, tmp_path)
    submit_operation(config, submission, launch_environment={"OPENAI_API_KEY": "offline-stub"})
    try:
        assert published.wait(CHILD_PROCESS_BOUND_SECONDS)
        root = native_directory(submission)
        launch_bytes = (root / "launch.json").read_bytes()
        assert not (root / "request.json").exists()
        _refused_controls(config, submission.request_id, "not_ready")
        assert (root / "launch.json").read_bytes() == launch_bytes
        assert not any(
            (root / name).exists() for name in ("stop.json", "pause.json", "successor.json")
        )
    finally:
        release.set()
        process_segments()
    assert read_operation(config, submission.request_id).receipt_available


@pytest.mark.parametrize("filename", ("request.json", "launch.json"))
def test_published_native_completion_refuses_deleted_root_controls(paused_root, filename):
    config, submission, root, operation = paused_root
    path = root / filename
    original = path.read_bytes()
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    completion = (operation / "completion.json").read_bytes()
    path.unlink()
    try:
        _refused_controls(config, submission.request_id, "integrity")
        assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == {
            p: value for p, value in before.items() if p != path
        }
        assert (operation / "completion.json").read_bytes() == completion
    finally:
        path.write_bytes(original)
        path.chmod(0o600)
    assert review_loop_resume(config, submission.request_id).receipt_digest


@pytest.mark.parametrize(
    ("evidence", "code"),
    (
        ("absent", "not_ready"),
        ("legacy_none", "not_ready"),
        ("bad_digest", "integrity"),
        ("foreign", "integrity"),
    ),
)
def test_missing_input_uses_only_bound_positive_completion(paused_root, evidence, code):
    config, submission, root, operation = paused_root
    request = root / "request.json"
    original_request = request.read_bytes()
    path = operation / "completion.json"
    original = path.read_bytes()
    completion = Completion.model_validate_json(original)
    path.unlink()
    if evidence != "absent":
        changes = {"receipt_digest": None if evidence == "legacy_none" else "invalid"}
        if evidence == "foreign":
            changes = {"operation_id": uuid4()}
        publish(path, Completion.model_validate(completion.model_dump() | changes))
    request.unlink()
    try:
        _refused_controls(config, submission.request_id, code)
        assert not (root / "stop.json").exists() and not (root / "successor.json").exists()
    finally:
        request.write_bytes(original_request)
        request.chmod(0o600)
        path.write_bytes(original)
        path.chmod(0o600)
    # Successful inputs do not depend on this failure-path optional proof.
    path.unlink()
    try:
        request_loop_pause(config, submission.request_id)  # existing real Pause marker replays
    finally:
        path.write_bytes(original)
        path.chmod(0o600)


def test_private_completion_and_json_errors_keep_their_owners(paused_root):
    config, submission, root, operation = paused_root
    request = root / "request.json"
    original_request = request.read_bytes()
    path = operation / "completion.json"
    original = path.read_bytes()
    request.unlink()
    try:
        path.chmod(0o644)
        _refused_controls(config, submission.request_id, "permissions")
        path.chmod(0o600)
        path.write_bytes(b"{invalid")
        with pytest.raises(ValidationError):
            review_loop_resume(config, submission.request_id)
    finally:
        path.chmod(0o600)
        path.write_bytes(original)
        request.write_bytes(original_request)
        request.chmod(0o600)


@pytest.mark.parametrize("missing", ("request", "directory", "permissions"))
def test_resume_immutable_ancestry_is_not_startup(paused_root, monkeypatch, missing):
    config, submission, root, operation = paused_root
    snapshot = review_loop_resume(config, submission.request_id)
    successor = CandidateLoopResumeOperation(
        request_id=uuid4(),
        request=CandidateLoopResumeRequest(
            predecessor_operation_id=submission.request_id,
            expected_receipt_digest=snapshot.receipt_digest,
        ),
    )
    monkeypatch.setattr("tools.candidate_operations.submit.spawn", lambda *_args: None)
    submit_operation(config, successor, launch_environment={"OPENAI_API_KEY": "offline-stub"})
    successor_bytes = (root / "successor.json").read_bytes()
    target = operation / "request.json" if missing == "request" else operation
    hidden = target.with_name(target.name + ".hidden")
    if missing == "permissions":
        target.chmod(0o755)
    else:
        target.rename(hidden)
    try:
        _refused_controls(
            config, successor.request_id, "permissions" if missing == "permissions" else "integrity"
        )
        assert (root / "successor.json").read_bytes() == successor_bytes
    finally:
        if missing == "permissions":
            target.chmod(0o700)
        else:
            hidden.rename(target)


def test_loaded_root_losing_its_private_operation_parent_is_integrity(paused_root):
    from tools.candidate_operations.loop_resume import claimed_inputs

    config, submission, root, operation = paused_root
    record = load_record(config, submission.request_id)
    request = root / "request.json"
    original = request.read_bytes()
    hidden = operation.with_name(operation.name + ".hidden")
    request.unlink()
    operation.rename(hidden)
    try:
        with pytest.raises(OperationFailure) as refused:
            claimed_inputs(record)
        assert refused.value.detail.code == "integrity"
        assert not (root / "stop.json").exists()
    finally:
        hidden.rename(operation)
        request.write_bytes(original)
        request.chmod(0o600)
    assert review_loop_resume(config, submission.request_id).receipt_digest
