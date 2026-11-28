"""Specific protection refusals must survive downstream missing-ACK diagnostics."""

import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from core.runtime_control import native_gpu_execution as native
from core.runtime_control.gpu_execution_evidence import GpuExecutionReceipt
from tests.helpers.inference_startup import startup_fixture
from tests.unit.core.test_checkpoint_inference_measurement import bound_spec
from tests.unit.core.test_gpu_runtime_protection import Clock, observation, observer
from tests.unit.core.test_native_gpu_execution import selected_state


@pytest.mark.parametrize("startup_error", [None, "expired", "empty"])
@pytest.mark.parametrize("cleanup_failure", [False, True])
def test_pre_spawn_protection_stop_survives_unconsumed_startup(
    tmp_path, bound_spec, monkeypatch, startup_error, cleanup_failure
):
    state = selected_state(bound_spec, "inference")
    sandbox = SimpleNamespace(
        gpu_execution=state, base_dir=str(tmp_path), dirs={}, deliverable_naming=None
    )
    clock = Clock()
    clock.value = 2.0  # Existing one-second observation coverage; no policy change.
    control = observer(clock=clock, initial=observation(start=0.0))
    startup_clock = Clock()
    startup, _, _ = startup_fixture(tmp_path, bound_spec, clock=startup_clock)
    if startup_error == "expired":
        startup_clock.value = startup.request.deadline_at
    elif startup_error == "empty":
        # Preserve the admitted empty-string receipt's existing truthiness fallback.
        startup.receipt = type(startup.receipt).model_validate(
            startup.receipt.model_dump() | {"error": ""}
        )
    if cleanup_failure:

        def denied(*args, **kwargs):
            raise PermissionError("synthetic cleanup fault")

        monkeypatch.setattr(native, "_cleanup_attempt", denied)
    launches = []

    def forbidden(*args, **kwargs):
        launches.append(args)
        raise AssertionError("pre-spawn protection stop must never launch a child")

    monkeypatch.setattr(subprocess, "Popen", forbidden)

    @native.record_protected_phase("inference")
    def execute(sandbox):
        state.current_observer = control
        state.current_startup = startup
        native.run_native_subprocess(
            sandbox,
            subprocess.run,
            [sys.executable, "-c", "raise AssertionError('must not run')"],
            env=dict(os.environ),
            preexec_fn=None,
            capture_stdout=True,
            observer=control,
            control=control,
            startup=startup,
        )
        raise AssertionError("protection stop must not return successful execution")

    result = execute(sandbox)
    receipt = GpuExecutionReceipt.model_validate(result["gpu_execution"])
    assert launches == []
    assert result["status"] == receipt.outcome == "aborted_infrastructure"
    assert receipt.protection is not None
    assert receipt.protection.decision.reason == "GPU observation coverage expired"
    assert receipt.protection.child_pid is None
    if startup_error == "expired":
        assert receipt.lifecycle is None  # Startup rejects before process control begins.
    else:
        assert receipt.lifecycle is not None and receipt.lifecycle.child_pid is None
    assert receipt.startup is not None
    assert receipt.startup.consumed is None
    if startup_error is None:
        assert receipt.startup.error is None
        expected = receipt.protection.decision.reason
    elif startup_error == "expired":
        assert receipt.startup.error is not None
        assert "shared measurement allowance" in receipt.startup.error
        expected = receipt.startup.error
    else:
        assert receipt.startup.error == ""
        expected = "inference child did not acknowledge authorization"
    if cleanup_failure:
        expected += "; attempt cleanup failed: synthetic cleanup fault"
    assert result["message"] == receipt.detail == expected
    saved = tmp_path / "gpu_execution" / state.attempt_token / "inference-terminal.json"
    assert json.loads(saved.read_text())["detail"] == receipt.detail


def test_no_protection_stop_keeps_generic_missing_ack(tmp_path, bound_spec):
    state = selected_state(bound_spec, "inference")
    sandbox = SimpleNamespace(
        gpu_execution=state, base_dir=str(tmp_path), dirs={}, deliverable_naming=None
    )
    startup, _, _ = startup_fixture(tmp_path, bound_spec, clock=Clock())

    @native.record_protected_phase("inference")
    def execute(sandbox):
        state.current_startup = startup
        return {"status": "error", "message": "earlier ordinary result"}

    result = execute(sandbox)
    receipt = GpuExecutionReceipt.model_validate(result["gpu_execution"])
    assert receipt.protection is None
    assert result["status"] == receipt.outcome == "aborted_infrastructure"
    assert (
        result["message"] == receipt.detail == "inference child did not acknowledge authorization"
    )


def test_decorated_child_failure_preserves_output_and_cleanup_evidence(tmp_path, bound_spec):
    state = selected_state(bound_spec, "inference")
    sandbox = SimpleNamespace(
        gpu_execution=state, base_dir=str(tmp_path), dirs={}, deliverable_naming=None
    )
    anchor = time.monotonic()
    control = observer(clock=lambda: anchor)
    startup, _, _ = startup_fixture(tmp_path, bound_spec)

    @native.record_protected_phase("inference")
    def execute(sandbox):
        state.current_observer = control
        state.current_startup = startup
        native.run_native_subprocess(
            sandbox,
            subprocess.run,
            [
                sys.executable,
                "-c",
                "import sys; print('original stdout'); print('original stderr', file=sys.stderr); sys.exit(7)",
            ],
            env=dict(os.environ),
            preexec_fn=None,
            capture_stdout=True,
            observer=control,
            control=control,
            startup=startup,
        )
        raise AssertionError("failed child must not return success")

    result = execute(sandbox)
    receipt = GpuExecutionReceipt.model_validate(result["gpu_execution"])
    assert result["status"] == receipt.outcome == "aborted_infrastructure"
    assert result["stdout"] == receipt.stdout == "original stdout\n"
    assert result["stderr"] == receipt.stderr == "original stderr\n"
    assert result["returncode"] == 7
    assert receipt.lifecycle is not None and receipt.lifecycle.child_reaped
    assert receipt.lifecycle.group_cleanup is not None
    assert receipt.lifecycle.group_cleanup.final.status == "absent"
