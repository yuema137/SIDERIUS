"""Actual workflow lock values, beyond the existing keyword-name censuses (#952)."""

import hashlib
from pathlib import Path

import pytest

from tests.unit.workflows import test_model_exploration as workflow_fixtures
from tests.unit.workflows.test_model_exploration import workflow_env as workflow_env
from workflows import training_startup
from workflows.run_config import WorkflowLaunchConfig


class _ReachedLock(RuntimeError):
    pass


@pytest.mark.parametrize("explicit", [False, True])
def test_workflow_declared_order_and_identity_reach_real_lock_owner(
    workflow_env, tmp_path, monkeypatch, explicit
):
    """None/False at either delegation hop must not erase a declared value."""
    config = tmp_path / "literature.yaml"
    config_bytes = b"enabled: true\nroot_papers: []\ndynamic_search:\n  enabled: false\n"
    config.write_bytes(config_bytes)
    observed = []

    def capture_lock(**kwargs):
        observed.append(kwargs)
        raise _ReachedLock

    monkeypatch.setattr(training_startup, "build_run_invariants", capture_lock)
    launch = WorkflowLaunchConfig(
        data_dir=workflow_env["data_dir"],
        model_types=["punet"],
        source_run_name="v1",
        experiment_arm="workflow-forwarding-arm" if explicit else None,
        baseline_isolation=explicit,
        lit_review_enabled=explicit,
        lit_review_config_path=str(config) if explicit else None,
    )
    with pytest.raises(_ReachedLock):
        workflow_fixtures.run_workflow(
            launch=launch,
            workspace=workflow_env["workspace"],
            run_name="forwarding",
            order_strategy_override="sequential" if explicit else None,
            file_order_override=[3, 1, 0, 2] if explicit else None,
        )
    assert len(observed) == 1
    locked = observed[0]
    assert locked["ordering_override_strategy"] == ("sequential" if explicit else None)
    assert locked["ordering_override_file_order"] == ([3, 1, 0, 2] if explicit else None)
    identity = locked["launch_identity"]
    assert identity.experiment_arm == ("workflow-forwarding-arm" if explicit else None)
    assert identity.baseline_isolation is explicit
    assert identity.lit_review_enabled is explicit
    assert identity.lit_review_config_sha256 == (
        hashlib.sha256(config_bytes).hexdigest() if explicit else None
    )
    for name in ("interp", "propose", "impl", "valid", "tune"):
        workflow_env[name].return_value.run.assert_not_called()
