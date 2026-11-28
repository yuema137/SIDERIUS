"""Caller ceilings are finite before persistence/allocation; absence remains absence (#1387)."""

from __future__ import annotations

import importlib
import json
from typing import cast

import pytest
from pydantic import ValidationError

from agent.schemas.data_analysis.common import canonical_json_bytes
from agent.schemas.data_analysis.context import DataAnalysisInput
from core.record_encoding import decode_record
from nodes.data_analysis_agent import DataAnalysisAgent
from tests.unit.nodes.test_data_analysis_agent import _Bridge, _Capability, _input
from tests.unit.workflows.test_data_analysis_composition import _compose, _write_config

_FIELDS = ("wall_time_budget_s", "per_skill_timeout_s", "max_vram_gb", "max_host_memory_gb")
_NODE = "nodes.data_analysis_agent.data_analysis_agent"


def _raw(tmp_path, field, value):
    raw = _input(tmp_path).model_dump(mode="json")
    raw["resource_envelope"][field] = value
    if field == "per_skill_timeout_s" and value == float("inf"):
        # The old deadline relation only admitted an infinite per-skill ceiling
        # when the overall ceiling was infinite too; this is that reachable case.
        raw["resource_envelope"]["wall_time_budget_s"] = value
    return raw


@pytest.mark.parametrize("field", _FIELDS)
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_raw_caller_refuses_nonfinite_before_store_deadline_or_llm(
    tmp_path, monkeypatch, field, value
):
    effects = []

    def forbidden(*args, **kwargs):
        effects.append("effect")
        raise AssertionError("invalid caller input crossed the admission boundary")

    node = importlib.import_module(_NODE)
    monkeypatch.setattr(node, "AnalysisRunStore", forbidden)
    monkeypatch.setattr(node, "execution_deadline", forbidden)
    agent = DataAnalysisAgent(
        run_seed=7, task_analysis_capability=_Capability(), bridge_factory=forbidden
    )
    with pytest.raises(ValidationError) as error:
        agent.run(cast(DataAnalysisInput, _raw(tmp_path, field, value)))
    assert any(
        issue["loc"] == ("resource_envelope", field) and issue["type"] == "finite_number"
        for issue in error.value.errors()
    )
    assert effects == []
    assert not (tmp_path / "data_analysis").exists()


@pytest.mark.parametrize("field", _FIELDS)
def test_workflow_file_refuses_infinite_ceiling_before_task_binding(tmp_path, field):
    config_path = _write_config(tmp_path)
    raw = json.loads(config_path.read_text())
    raw["resource_envelope"][field] = float("inf")
    if field == "per_skill_timeout_s":
        raw["resource_envelope"]["wall_time_budget_s"] = float("inf")
    config_path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="finite number"):
        _compose(tmp_path, config_path, task_data_path=object())
    assert not (tmp_path / "data_analysis").exists()


class _ReachedAllocation(RuntimeError):
    pass


@pytest.mark.parametrize("scale", [1e-6, 1.0, 1e12])
@pytest.mark.parametrize("memory", ["omitted", None, 0.125, 1e12])
def test_finite_and_absent_ceilings_reach_allocation_and_persist_unchanged(
    tmp_path, monkeypatch, scale, memory
):
    raw = _input(tmp_path).model_dump(mode="json")
    envelope = {"wall_time_budget_s": scale * 2, "per_skill_timeout_s": scale}
    if memory != "omitted":
        envelope.update(max_host_memory_gb=memory, max_vram_gb=memory)
    raw["resource_envelope"] = envelope
    observed = []

    def stop_after_allocation(self, inp, store, budget, run_seed):
        observed.append(inp.resource_envelope)
        assert run_seed == 7
        assert budget.expires_at >= budget.started_at
        raise _ReachedAllocation

    monkeypatch.setattr(DataAnalysisAgent, "_run_active", stop_after_allocation)
    with pytest.raises(_ReachedAllocation):
        DataAnalysisAgent(run_seed=7, task_analysis_capability=_Capability()).run(
            cast(DataAnalysisInput, raw)
        )
    root = tmp_path / "data_analysis" / "standalone" / "request"
    persisted = (root / "input.json").read_bytes()
    loaded = DataAnalysisInput.model_validate_json(persisted)
    assert canonical_json_bytes(loaded) == persisted
    actual = observed[0]
    assert actual.wall_time_budget_s == scale * 2
    assert actual.per_skill_timeout_s == scale
    expected = None if memory == "omitted" else memory
    assert actual.max_host_memory_gb == expected
    assert actual.max_vram_gb == expected
    assert loaded.resource_envelope == actual
    assert loaded.resource_envelope.preferred_device == "either"
    assert loaded.resource_envelope.declared_sampling_seed() is None


@pytest.mark.parametrize("field", _FIELDS)
def test_invalid_archive_remains_raw_evidence_but_cannot_enter_current_run(tmp_path, field):
    valid = _input(tmp_path)
    updates = {field: float("inf")}
    if field == "per_skill_timeout_s":
        updates["wall_time_budget_s"] = float("inf")
    # Simulate bytes admitted by the former positive-only schema.
    old = valid.model_copy(
        update={"resource_envelope": valid.resource_envelope.model_copy(update=updates)}
    )
    original = canonical_json_bytes(old)
    path = tmp_path / "archived_input.json"
    path.write_bytes(original)
    assert decode_record(json.loads(original))["resource_envelope"][field] == float("inf")
    with pytest.raises(ValidationError, match="finite number"):
        DataAnalysisInput.model_validate_json(path.read_bytes())
    assert path.read_bytes() == original


@pytest.mark.allow_real_subprocess
@pytest.mark.parametrize("memory", [None, 1.0])
def test_optional_host_ceiling_reaches_interface_parameters_and_execution(
    tmp_path, monkeypatch, memory
):
    """Real CPU skill workers preserve absent vs finite ceilings at all three calls."""
    node = importlib.import_module(_NODE)
    planning = importlib.import_module("agent.data_analysis.plan_validation")
    execution = importlib.import_module("agent.data_analysis.action_execution")
    raw = _input(tmp_path).model_dump(mode="json")
    raw["resource_envelope"]["max_host_memory_gb"] = memory
    inp = DataAnalysisInput.model_validate(raw)
    observed = []

    def capture(owner, name):
        original = getattr(owner, name)

        def wrapped(*args, **kwargs):
            observed.append((name, kwargs["max_host_memory_gb"], kwargs["timeout_s"]))
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapped)

    capture(node, "resolve_skill_interface")
    capture(planning, "validate_skill_parameters")
    capture(execution, "execute_skill")
    agent = DataAnalysisAgent(
        run_seed=7,
        task_analysis_capability=_Capability(),
        provider="test",
        model_id="fake",
        bridge_factory=lambda **kwargs: _Bridge(analysis_input=inp, **kwargs),
    )
    report = agent.run(inp)
    assert report.skill_result_summaries[0].status == "completed"
    assert {name for name, _, _ in observed} == {
        "resolve_skill_interface",
        "validate_skill_parameters",
        "execute_skill",
    }
    assert all(ceiling == memory for _, ceiling, _ in observed)
    assert all(
        0 < timeout <= inp.resource_envelope.per_skill_timeout_s for _, _, timeout in observed
    )
