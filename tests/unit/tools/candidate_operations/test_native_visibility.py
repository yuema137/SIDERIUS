"""Capture-owned selector crosses both detached environment filters without ambient leakage."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from core.hardware_models import HardwareContext
from tests.unit.tools.candidate_operations.test_native_chain import chain
from tools.candidate_operations.models import OperationFailure
from tools.candidate_operations.native_chain import captured_launch_environment, sandbox_profile
from tools.workspace_sandbox.command import SandboxUnavailable, child_environment


def observed_hardware(selector, *, recorded=True):
    values = dict(
        device_name="CPU",
        total_memory_bytes=0,
        compute_capability=(0, 0),
        multiprocessor_count=0,
        torch_version="fixture",
        hostname="fixture",
        device_available=False,
        discovered_at="2026-11-27T00:00:00Z",
    )
    if recorded:
        values["cuda_visible_devices"] = selector
    # Parse the archived JSON representation: absent and explicit null must not
    # become the same transport instruction through a default-filling roundtrip.
    return HardwareContext.model_validate_json(json.dumps(values))


@pytest.mark.parametrize("selector", [None, "", "0,2", "GPU-explicit-device"])
@pytest.mark.parametrize("declared", [False, True])
def test_recorded_selector_reaches_child_across_both_filters(
    chain, monkeypatch, selector, declared
):
    """Old filtering loses empty/subset selectors; ambient replay changes reviewed hardware."""
    record, _ = chain
    request = record.submission.request.model_copy(
        update={
            "environment_names": ("OPENAI_API_KEY", "CUDA_VISIBLE_DEVICES")
            if declared
            else ("OPENAI_API_KEY",)
        }
    )
    hardware = observed_hardware(selector)
    capture = SimpleNamespace(
        environment=SimpleNamespace(gpu_runtime=SimpleNamespace(hardware=hardware))
    )
    monkeypatch.setattr("tools.candidate_operations.native_chain.captured", lambda _: capture)
    source = {
        "OPENAI_API_KEY": "fixture-key",
        "CUDA_VISIBLE_DEVICES": "ambient-other-device",
        "UNDECLARED": "not-forwarded",
    }
    wrapper = captured_launch_environment(request, source)
    profile = sandbox_profile(request, record.native_chain_admission)
    inner = child_environment(profile, wrapper)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json,os; print(json.dumps([os.environ.get('CUDA_VISIBLE_DEVICES'), 'CUDA_VISIBLE_DEVICES' in os.environ]))",
        ],
        env=inner,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert json.loads(result.stdout) == [selector, selector is not None]
    assert inner["OPENAI_API_KEY"] == "fixture-key"
    assert "UNDECLARED" not in wrapper and "UNDECLARED" not in inner
    assert source["CUDA_VISIBLE_DEVICES"] == "ambient-other-device"
    with pytest.raises(OperationFailure, match="OPENAI_API_KEY"):
        captured_launch_environment(request, {"OPENAI_API_KEY": ""})
    with pytest.raises(SandboxUnavailable, match="OPENAI_API_KEY"):
        child_environment(profile, {"OPENAI_API_KEY": ""})


def test_unrecorded_legacy_visibility_keeps_declared_environment_rules(chain, monkeypatch):
    """Missing provenance must not invent an authoritative unset instruction."""
    record, _ = chain
    hardware = observed_hardware(None, recorded=False)
    capture = SimpleNamespace(
        environment=SimpleNamespace(gpu_runtime=SimpleNamespace(hardware=hardware))
    )
    monkeypatch.setattr("tools.candidate_operations.native_chain.captured", lambda _: capture)
    request = record.submission.request.model_copy(
        update={"environment_names": ("CUDA_VISIBLE_DEVICES",)}
    )
    profile = sandbox_profile(request, record.native_chain_admission)
    assert profile.cuda_visibility is None
    assert "cuda_visibility" not in profile.model_dump(mode="json")
    wrapper = captured_launch_environment(request, {"CUDA_VISIBLE_DEVICES": "GPU-legacy"})
    assert child_environment(profile, wrapper)["CUDA_VISIBLE_DEVICES"] == "GPU-legacy"
    with pytest.raises(OperationFailure, match="CUDA_VISIBLE_DEVICES"):
        captured_launch_environment(request, {"CUDA_VISIBLE_DEVICES": ""})
    with pytest.raises(SandboxUnavailable, match="CUDA_VISIBLE_DEVICES"):
        child_environment(profile, {})


def test_invalid_recorded_selector_refuses_before_environment_construction(chain, monkeypatch):
    """Untrusted capture provenance cannot smuggle NUL into a spawned environment."""
    record, _ = chain
    hardware = observed_hardware("bad\0private-selector")
    capture = SimpleNamespace(
        environment=SimpleNamespace(gpu_runtime=SimpleNamespace(hardware=hardware))
    )
    monkeypatch.setattr("tools.candidate_operations.native_chain.captured", lambda _: capture)
    with pytest.raises(ValueError) as refused:
        captured_launch_environment(record.submission.request, {"OPENAI_API_KEY": "fixture-key"})
    assert "private-selector" not in str(refused.value)
