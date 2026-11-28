"""Native candidate settings supply actual startup values, including dynamic kwargs (#952)."""

import json
from pathlib import Path

import pytest

from tests.unit.tools.candidate_worker.conftest import refresh
from tests.unit.tools.candidate_worker.test_native import Provider
from tests.unit.tools.candidate_worker.test_native import native_runner as native_runner
from tests.unit.tools.candidate_worker.test_training import training_request as training_request
from tools.candidate_worker import launch_candidate, training_admission
from workflows import training_startup


class _ReachedLock(RuntimeError):
    pass


@pytest.mark.parametrize("explicit", [False, True])
def test_candidate_typed_settings_reach_both_startup_and_lock_owner(
    training_request, native_runner, monkeypatch, explicit
):
    root = Path(training_request.preview.project_root)
    path = root / "training.json"
    raw = json.loads(path.read_text())
    health = root / "operator-health.yaml"
    health.write_text("health_gates: []\n")
    if explicit:
        raw.update(
            data_scope={"file_indices": [0, 1, 2, 3]},
            health_gate_enabled=False,
            health_gate_files=[1, 3],
            health_checks_config="operator-health.yaml",
            order_strategy_override="sequential",
            file_order_override=[2, 0, 3, 1],
            enable_structured_health_feedback=True,
        )
        raw["launch"].update(experiment_arm="candidate-forwarding-arm", baseline_isolation=True)
    path.write_text(json.dumps(raw))
    prepared = refresh(training_request)
    starts, locks = [], []
    real_start = training_admission.prepare_training_run

    def observe_start(**kwargs):
        starts.append(kwargs)
        return real_start(**kwargs)

    def capture_lock(**kwargs):
        locks.append(kwargs)
        raise _ReachedLock

    monkeypatch.setattr(training_admission, "prepare_training_run", observe_start)
    monkeypatch.setattr(training_startup, "build_run_invariants", capture_lock)
    receipt = launch_candidate(prepared)
    assert receipt.status == "failed"  # Deliberately stop at the real native lock seam.
    assert len(starts) == len(locks) == 1, receipt.error
    start, locked = starts[0], locks[0]
    # Quickstart's non-TIDMAD topology refuses partial legacy file-index scopes.
    # Explicit full scope vs None is distinguished at the actual startup ingress;
    # the full resolved scope below proves owner reachability, not scope arithmetic.
    scope = start["data_scope"]
    assert (None if scope is None else scope.file_indices) == ([0, 1, 2, 3] if explicit else None)
    assert start["health_gate_enabled"] is (not explicit)
    assert start["health_gate_files"] == ([1, 3] if explicit else None)
    assert start["health_checks_config"] == (str(health) if explicit else None)
    assert start["order_strategy_override"] == ("sequential" if explicit else None)
    assert start["file_order_override"] == ([2, 0, 3, 1] if explicit else None)
    assert start["enable_structured_health_feedback"] is explicit
    assert locked["ordering_override_strategy"] == ("sequential" if explicit else None)
    assert locked["ordering_override_file_order"] == ([2, 0, 3, 1] if explicit else None)
    assert locked["resolved_data_scope"] == [0, 1, 2, 3]
    assert locked["health_gate_enabled"] is (not explicit)
    assert locked["health_gate_files"] == ([1, 3] if explicit else None)
    assert locked["health_checks_config"] == (str(health) if explicit else None)
    assert locked["structured_health_feedback_enabled"] is explicit
    identity = locked["launch_identity"]
    assert identity.experiment_arm == ("candidate-forwarding-arm" if explicit else None)
    assert identity.baseline_isolation is explicit
    assert identity.lit_review_enabled is False
    assert identity.lit_review_config_sha256 is None
    assert Provider.calls == []
