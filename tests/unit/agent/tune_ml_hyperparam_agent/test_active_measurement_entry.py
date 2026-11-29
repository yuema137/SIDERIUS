"""Actual tuner entry consumes an unavailable phase measurement before training.

Task projection, attempt dispatch, classification and record ownership stay real.
The worker/hardware result is explicitly supplied offline, not a GPU observation.
"""

from __future__ import annotations

import importlib

from agent.schemas.hyperparam_tuning import HyperparamTuningInput
from agent.schemas.storage import LocalStorageConfig, StorageConfig
from core.runtime_control.gpu_accounting import device_identity_from_hardware
from nodes.ml_hyperparameter_tune_agent import HyperparamTuningAgent
from tests.helpers.recording_llm_bridge import RecordingLLMBridge
from tests.helpers.recording_sandbox import RecordingSandbox
from tests.helpers.run_seed import TEST_RUN_SEED
from tests.helpers.tuner_composed_effects import composed_tuner_effects, synthetic_cuda_context
from tests.helpers.tuner_composed_fixture import composed_run


def test_formal_tuner_entry_consumes_unavailable_measurement_before_training(tmp_path, monkeypatch):
    from core.runtime_control.gpu_measurement_runner import _launch_failure

    hardware = synthetic_cuda_context(monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    plan = {
        "model_type": "quickstart_reference_mlp",
        "hypothesis": "Exercise the declared four-feature classification task.",
        "reasoning": "One formal attempt; all expensive effects remain offline.",
        "is_trial": False,
        "model_config": {"segmentation_size": 4, "hidden_dim": 16},
        "train_config": {"epochs": 1, "batch_size": 2, "lr": 0.001},
        "loss_config": {"loss_type": "ce"},
    }
    bridge = RecordingLLMBridge(responses={"generate": [plan]})
    sandbox = RecordingSandbox(base_dir=str(workspace), run_name="measurement_entry")
    # The ordinary recording double ignores constructor device kwargs. Bind
    # its existing interface coherently to the declared synthetic hardware.
    monkeypatch.setattr(
        sandbox, "device_identity", device_identity_from_hardware(hardware), raising=False
    )
    monkeypatch.setattr(sandbox, "device_available", True, raising=False)
    agent_input = HyperparamTuningInput(
        model_type="quickstart_reference_mlp",
        run_seed=TEST_RUN_SEED,
        planner_strategy="native-timing-v1",
        is_trial=True,
        max_rounds=1,
        attempts_per_round=1,
        attempts_per_formal_round=1,
        max_fail_rounds=1,
        health_gate_enabled=False,
        storage=StorageConfig(
            backend="local",
            local=LocalStorageConfig(workspace=str(workspace), run_name="measurement_entry"),
        ),
        progress_bar=False,
    )
    agent = HyperparamTuningAgent(
        bridge_factory=lambda **kwargs: bridge, sandbox_factory=lambda **kwargs: sandbox
    )
    requests = []

    def unavailable_worker(spec, *, device):
        requests.append((spec, device))
        # Use the production negative-record owner. It supplies no successful
        # measurement/PID lifecycle claim, driver sample or capacity number.
        return _launch_failure(
            spec, spec.request.deadline_seconds, OSError("supplied offline worker unavailable")
        )

    runner = importlib.import_module("core.runtime_control.gpu_measurement_runner")
    runtime = importlib.import_module("nodes.ml_hyperparameter_tune_agent.runtime")
    with composed_tuner_effects(
        monkeypatch,
        sandbox=sandbox,
        bridge=bridge,
        expected_attempts=1,
        hardware_context=hardware,
    ) as effects:
        # Restore the refusal backstop before its owning outer context exits.
        with monkeypatch.context() as measurement:
            measurement.setattr(runner, "run_prephase_measurement", unavailable_worker)
            measurement.setattr(
                runtime,
                "_prephase_device_snapshot",
                lambda device: (None, "supplied offline telemetry unavailable"),
            )
            with composed_run(tmp_path, agent_input, health=False) as composition:
                output = agent.run(agent_input)

    assert len(effects.preflight_calls) == 1
    assert len(requests) == 1, "the public tuner never reached its active measurement boundary"
    spec, device = requests[0]
    assert spec.request.phase == "training"
    assert spec.request.model_type == "quickstart_reference_mlp"
    assert device.uuid == hardware.active_device_uuid == spec.request.device_uuid
    assert spec.model_config_payload["hidden_dim"] == 16
    assert spec.task_probe_data is not None
    assert spec.task_probe_data.semantic_fingerprint == composition.semantic_fingerprint
    assert sandbox.training_kwargs == [], "measurement refusal was ignored before training"
    assert not any(
        call[0]
        in {
            "execute_training",
            "execute_inference",
            "execute_scoring",
            "evaluate_metric",
            "score_vector",
        }
        for call in sandbox.calls
    ), "a refused measurement reached a downstream scientific effect"
    assert output.completed_rounds == 0 and output.best_denoising_score is None
    assert output.termination_reason == "aborted_fail_rounds"
    assert len(sandbox.saved_records) == 1
    memory = sandbox.saved_records[0]["memory"]
    assert memory["reason_code"] == "measurement_unavailable"
    assert memory["admission_evidence"]["prephase_disposition"] == "STOP_INFRASTRUCTURE_FAILURE"
