"""Terminal boundaries preserve retained child facts and attempt-wide receipts."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.runtime_control import native_gpu_execution as native
from core.runtime_control.admission import GpuAdmissionPolicy
from core.runtime_control.gpu_accounting import GpuAccountingSnapshot, GpuQueryFailure
from tests.unit.core.test_checkpoint_inference_measurement import bound_spec
from tests.unit.core.test_gpu_runtime_protection import DEVICE, Clock, observer
from tests.unit.core.test_native_gpu_execution import selected_state


def test_retained_child_facts_precede_observer_failure(tmp_path, bound_spec, monkeypatch):
    state = selected_state(bound_spec, "training")
    models = tmp_path / "models"
    models.mkdir()
    sentinel = models / "_OK_exp-a"
    sentinel.touch()
    sandbox = SimpleNamespace(
        gpu_execution=state,
        base_dir=str(tmp_path),
        dirs={"models": str(models), "records": str(tmp_path / "records")},
    )
    marker = {"unknown": ["retain this object"]}
    retained = {"status": "error", "message": "body caught child failure", "extra": marker}
    failure = subprocess.CalledProcessError(7, ["synthetic-child"], "raw stdout", "raw stderr")
    control = observer(clock=Clock())

    def failed_supervisor(*args, **kwargs):
        raise failure

    def failed_observation():
        # These facts must already be visible if observation itself cannot finish.
        assert retained.get("stdout") == "raw stdout"
        assert retained.get("stderr") == "raw stderr"
        assert retained.get("returncode") == 7
        raise RuntimeError("observer receipt unavailable")

    monkeypatch.setattr(native, "supervise_subprocess", failed_supervisor)
    monkeypatch.setattr(control, "protection_receipt", failed_observation)

    @native.record_protected_phase("training")
    def execute(sandbox):
        state.current_observer = control
        try:
            native.run_native_subprocess(sandbox, subprocess.run, ["synthetic-child"])
        except subprocess.CalledProcessError as error:
            assert error is failure
        return retained

    with pytest.raises(RuntimeError, match="observer receipt unavailable"):
        execute(sandbox)
    assert retained["extra"] is marker
    assert state.current_child_failure is failure
    assert state.allowance.receipts
    with pytest.raises(RuntimeError, match="no measurement segment is active"):
        _ = state.allowance.deadline
    assert state.receipts == []
    assert sentinel.exists()
    assert not (tmp_path / "gpu_execution").exists()


def test_sampling_receipt_ordinal_accumulates_across_phases(tmp_path, bound_spec, monkeypatch):
    state = selected_state(bound_spec, "training")
    state.phases["inference"] = selected_state(bound_spec, "inference").phases["inference"]
    sandbox = SimpleNamespace(
        gpu_execution=state,
        base_dir=str(tmp_path),
        device_identity=DEVICE,
        admission_policy=GpuAdmissionPolicy(
            mode="trial", enforcement="observe_only", ceiling_gib=1.5
        ),
    )
    monkeypatch.setattr(
        native,
        "sample",
        lambda *args: GpuAccountingSnapshot(
            device=DEVICE, telemetry_available=False, query_failure=GpuQueryFailure.TIMEOUT
        ),
    )
    returned = []
    marker = {"unknown": ["preserve nested facts"]}

    def refuse(sandbox, phase):
        result = native.admit_phase(sandbox, phase)
        assert result is not None
        result["extra"] = marker
        returned.append(result)
        return result

    training = native.record_protected_phase("training")(
        lambda sandbox: refuse(sandbox, "training")
    )
    inference = native.record_protected_phase("inference")(
        lambda sandbox: refuse(sandbox, "inference")
    )
    for run in (training, inference):
        result = run(sandbox)
        assert result is returned[-1]
        assert result["extra"] is marker
        assert result["status"] == "skipped_resource_admission"
    directory = tmp_path / "gpu_execution" / state.attempt_token
    assert {p.name for p in directory.iterdir()} == {
        "training-admission-1.json",
        "inference-admission-2.json",
    }
    assert [receipt.phase for receipt in state.receipts] == ["training", "inference"]
    for index, phase in enumerate(("training", "inference"), start=1):
        saved = json.loads((directory / f"{phase}-admission-{index}.json").read_text())
        assert saved == state.receipts[index - 1].model_dump(mode="json")
    last = state.receipts[-1]
    assert native.finalize_admission_refusal(sandbox, "inference", result) is result
    assert len(state.receipts) == 2 and state.receipts[-1] is last
    assert (directory / "inference-terminal.json").read_bytes() == (
        directory / "inference-admission-2.json"
    ).read_bytes()
