"""Reject meaningless generated resource requests before executable publication (#1387)."""

from __future__ import annotations

import copy
import json

import pytest
from pydantic import ValidationError

from agent.data_analysis.generated_program_planning import prepare_generated_program
from agent.data_analysis.generated_programs import load_generated_program
from agent.data_analysis.persistence import AnalysisRunStore
from agent.data_analysis.structured_output import DataAnalysisStructuredOutputError
from agent.schemas.data_analysis.common import canonical_json_bytes
from agent.schemas.data_analysis.context import DataAnalysisInput
from core.record_encoding import decode_record
from tests.unit.nodes.test_data_analysis_agent import _input


def _draft():
    return {
        "program_id": "bounded-resource-test",
        "question_ids": ["q-summary"],
        "source_code": (
            "def analyze(inputs, parameters, output_directory):\n"
            "    return {'summary': 'A bounded diagnostic.'}\n"
        ),
        "input_slots": [
            {
                "slot_id": "values",
                "description": "Authorized numeric input",
                "accepted_asset_types": ["dataset"],
                "accepted_view_formats": ["siderius.numeric-array.v1"],
                "required_information": [{"information_class": "data"}],
            }
        ],
        "expected_measurements": [
            {"result_key": "diagnostic", "description": "A measurement", "value_type": "number"}
        ],
        "resource_request": {"wall_time_s": 5.0, "max_host_memory_gb": 1.0},
        "determinism": "deterministic",
        "seed": 7,
        "rationale": "Inspect a bounded property of permitted data.",
    }


class _Bridge:
    def __init__(self, raw, *, repair=None, regeneration=None):
        self.raw = raw
        self.repair = raw if repair is None else repair
        self.regeneration = regeneration
        self.calls = []

    def generate(self, system, user, *, label):
        self.calls.append(label)
        if label == "data_analysis.generated_program":
            return copy.deepcopy(self.raw)
        if label == "data_analysis.generated_program.repair":
            return copy.deepcopy(self.repair)
        if (
            label == "data_analysis.generated_program.regeneration"
            and self.regeneration is not None
        ):
            return copy.deepcopy(self.regeneration)
        raise AssertionError(f"unexpected later execution/planning call: {label}")


def _prepare(tmp_path, bridge, *, retries=0):
    raw = _input(tmp_path).model_dump()
    raw["recovery_policy"] = {"generated_program_retries": retries, "plan_retries": 0}
    inp = DataAnalysisInput.model_validate(raw)
    store = AnalysisRunStore(inp.storage, request_id=inp.request_id)
    program, identity = prepare_generated_program(
        bridge=bridge,
        store=store,
        analysis_input=inp,
        question_ids=("q-summary",),
        provider="test",
        requested_model_id="fake",
        llm_config={},
    )
    return store, program, identity


@pytest.mark.parametrize("field", ["wall_time_s", "max_host_memory_gb"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_generation_and_unchanged_repair_refuse_nonfinite_before_publication(
    tmp_path, field, value
):
    """Original +inf defect persists source; the corrected path records finite errors only."""
    draft = _draft()
    draft["resource_request"][field] = value
    bridge = _Bridge(draft)
    with pytest.raises(DataAnalysisStructuredOutputError, match="remained invalid"):
        _prepare(tmp_path, bridge)
    assert bridge.calls == [
        "data_analysis.generated_program",
        "data_analysis.generated_program.repair",
    ]
    root = tmp_path / "data_analysis" / "standalone" / "request"
    assert not (root / "generated_analysis").exists()
    assert not (root / "plan.json").exists()
    assert not (root / "skill_results.jsonl").exists()
    receipt = json.loads((root / "structured_output_receipts.jsonl").read_text())
    for issues in (receipt["validation_errors"], receipt["repair_validation_errors"]):
        assert any(
            issue["path"] == f"resource_request.{field}" and issue["error_type"] == "finite_number"
            for issue in issues
        )
    assert receipt["repair_passed"] is False


def test_resource_correction_requires_fresh_generation_not_representation_repair(tmp_path):
    invalid = _draft()
    invalid["resource_request"]["wall_time_s"] = float("inf")
    valid = _draft()
    bridge = _Bridge(invalid, repair=valid, regeneration=valid)
    store, program, identity = _prepare(tmp_path, bridge, retries=1)
    assert bridge.calls == [
        "data_analysis.generated_program",
        "data_analysis.generated_program.repair",
        "data_analysis.generated_program.regeneration",
    ]
    receipts = [
        json.loads(line) for line in store.structured_output_receipts_path.read_text().splitlines()
    ]
    assert receipts[0]["repair_passed"] is False
    assert receipts[0]["repair_validation_errors"][0]["error_type"] == "semantic_decision_changed"
    assert receipts[1]["initial_validation_passed"] is True
    assert program.resource_request.wall_time_s == 5.0
    assert load_generated_program(root=store.root, identity=identity)[0] == program


@pytest.mark.parametrize("wall_time,memory", [(1e-9, 1e-9), (5.0, 1.0), (1e12, 1e12)])
def test_finite_resource_requests_persist_load_and_retain_defaults(tmp_path, wall_time, memory):
    """Admission accepts positive finite requests across scales; allocation remains caller-owned."""
    draft = _draft()
    draft["resource_request"] = {"wall_time_s": wall_time, "max_host_memory_gb": memory}
    bridge = _Bridge(draft)
    store, program, identity = _prepare(tmp_path, bridge)
    loaded, _ = load_generated_program(root=store.root, identity=identity)
    assert bridge.calls == ["data_analysis.generated_program"]
    assert loaded == program
    assert loaded.resource_request.model_dump(mode="json") == {
        "wall_time_s": wall_time,
        "max_host_memory_gb": memory,
        "preferred_device": "cpu",
        "max_artifact_count": 8,
        "max_artifact_bytes": 16 * 1024 * 1024,
    }


@pytest.mark.parametrize("field", ["wall_time_s", "max_host_memory_gb"])
def test_archived_infinite_declaration_is_inspectable_but_not_executable(tmp_path, field):
    store, valid, _ = _prepare(tmp_path, _Bridge(_draft()))
    # Simulate a declaration admitted by the old gt=0-only schema, without
    # weakening current construction or the production loader.
    legacy = valid.model_copy(
        update={"resource_request": valid.resource_request.model_copy(update={field: float("inf")})}
    )
    from agent.data_analysis.generated_programs import runtime_environment_identity

    identity = legacy.identity(runtime_environment_sha256=runtime_environment_identity())
    path = (
        store.root
        / "generated_analysis"
        / "programs"
        / legacy.program_id
        / f"{identity.declaration_sha256}.json"
    )
    original = canonical_json_bytes(legacy)
    path.write_bytes(original)
    assert decode_record(json.loads(original))["resource_request"][field] == float("inf")
    with pytest.raises(ValidationError, match="finite number"):
        load_generated_program(root=store.root, identity=identity)
    assert path.read_bytes() == original
