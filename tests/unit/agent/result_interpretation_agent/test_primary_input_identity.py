"""Lossless primary anchors and explicit, non-rewriting legacy verification (#1368)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from agent.schemas.data_analysis.common import canonical_sha256
from agent.schemas.interpretation import InterpretationInput
from core.record_encoding import ENCODING_VERSION
from nodes.result_interpretation_agent import ResultInterpretationAgent
from nodes.result_interpretation_agent.analysis_brief import AnalysisBriefResumeMismatchError
from tests.unit.agent.result_interpretation_agent.test_analysis_brief_generation import (
    _BriefBridge,
    _cold_input,
)


def _input(tmp_path, value):
    raw = _cold_input(tmp_path, requested=True).model_dump()
    # An admitted Any field, reached through normal Pydantic construction.
    raw["previous_proposal"] = {"nested": [{"measurement": value}]}
    return InterpretationInput.model_validate(raw)


def _agent():
    bridge = _BriefBridge({"questions": [{"question": "How variable are the inputs?"}]})
    return ResultInterpretationAgent(
        provider="test", model_id="fake", bridge_factory=lambda **_: bridge
    ), bridge


def _path(tmp_path):
    return tmp_path / "interpretation_primary_brief-test.json"


def test_new_primary_anchors_distinguish_nonfinite_null_and_strings(tmp_path):
    """Fails if JSON-mode projection collapses the four numerical classes."""
    digests = []
    for value in (float("nan"), float("inf"), float("-inf"), None, "NaN"):
        inp = _input(tmp_path, value)
        agent, bridge = _agent()
        first = agent.run(inp)
        original = _path(tmp_path).read_bytes()
        record = json.loads(original)
        assert record["input_encoding_version"] == ENCODING_VERSION
        digests.append(record["input_sha256"])
        assert agent.run(inp) == first
        assert _path(tmp_path).read_bytes() == original
        assert len(bridge.calls) == 1
        changed = _input(tmp_path, "different")
        with pytest.raises(AnalysisBriefResumeMismatchError, match="different input"):
            agent.run(changed)
        _path(tmp_path).unlink()
        (tmp_path / "analysis_brief_generation_brief-test.json").unlink()
    assert len(set(digests)) == len(digests)


@pytest.mark.parametrize("value", [1.25, None, float("nan"), float("inf"), float("-inf")])
def test_versionless_primary_uses_legacy_anchor_without_lossy_fallback(tmp_path, value):
    """Legacy null is only null evidence; never a reason to accept current infinity."""
    inp = _input(tmp_path, value)
    agent, _ = _agent()
    first = agent.run(inp)
    record = json.loads(_path(tmp_path).read_bytes())
    record.pop("input_encoding_version")
    record["input_sha256"] = canonical_sha256(inp.model_dump(mode="json"))
    _path(tmp_path).write_text(json.dumps(record))
    original = _path(tmp_path).read_bytes()
    if value is None or value == 1.25:
        assert agent.run(inp) == first
    else:
        with pytest.raises(AnalysisBriefResumeMismatchError, match=r"legacy.*non-finite"):
            agent.run(inp)
    assert _path(tmp_path).read_bytes() == original


@pytest.mark.parametrize("tamper", ["input", "output", "unknown_version", "downgrade", "remove"])
def test_primary_receipt_tampering_cannot_reuse_nonfinite_input(tmp_path, tamper):
    inp = _input(tmp_path, float("inf"))
    agent, _ = _agent()
    agent.run(inp)
    record = json.loads(_path(tmp_path).read_bytes())
    if tamper == "input":
        record["input_sha256"] = "0" * 64
    elif tamper == "output":
        record["output"]["take_home_message"] = "Tampered output."
    elif tamper == "unknown_version":
        record["input_encoding_version"] = "unknown/v99"
    elif tamper == "downgrade":
        record["input_encoding_version"] = None
    else:
        record.pop("input_encoding_version")
    _path(tmp_path).write_text(json.dumps(record))
    original = _path(tmp_path).read_bytes()
    with pytest.raises((AnalysisBriefResumeMismatchError, ValidationError)):
        agent.run(inp)
    if tamper in {"downgrade", "remove"}:
        with pytest.raises(AnalysisBriefResumeMismatchError, match="different input"):
            agent.run(_input(tmp_path, None))
    assert _path(tmp_path).read_bytes() == original
