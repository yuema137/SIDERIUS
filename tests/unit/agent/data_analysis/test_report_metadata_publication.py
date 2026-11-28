"""Report metadata through native summary construction and real publication."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.data_analysis.persistence import AnalysisRunStore
from agent.data_analysis.rendering import render_report_markdown
from agent.schemas.data_analysis.common import canonical_json_bytes, canonical_sha256
from agent.schemas.data_analysis.context import DataAnalysisInput
from agent.schemas.data_analysis.plan import AnalysisPlan
from agent.schemas.data_analysis.skills import SkillResult
from core.campaign_identity import PathComponentError
from nodes.data_analysis_agent import DataAnalysisAgent
from tests.unit.agent.data_analysis.test_report_metadata import encoded_metadata, metadata_report
from tests.unit.nodes.test_data_analysis_agent import _Bridge, _input


def test_direct_typed_report_id_publishes_literally_without_changing_raw_bytes(tmp_path):
    value = "report\n## forged-metadata\n```"
    report = metadata_report("report_id", value)
    before = canonical_json_bytes(report)
    store = AnalysisRunStore(_input(tmp_path).storage, request_id="direct")
    store.write_report(report, markdown=render_report_markdown(report))
    assert (store.root / "report.json").read_bytes() == before
    markdown = (store.root / "report.md").read_text()
    assert [json.loads(item) for item in encoded_metadata(markdown, "report_id")] == [value]
    assert canonical_json_bytes(report) == before


def test_native_unsafe_request_id_is_still_refused_before_report_publication(tmp_path, monkeypatch):
    raw = _input(tmp_path).model_dump(mode="python")
    raw["request_id"] = "request\n## forged-metadata"
    inp = DataAnalysisInput.model_validate(raw)
    agent = DataAnalysisAgent(task_analysis_capability=object(), run_seed=11)
    monkeypatch.setattr(
        agent, "_run_active", lambda *args: pytest.fail("unsafe request reached synthesis")
    )
    with pytest.raises(PathComponentError, match="analysis request id"):
        agent.run(inp)
    assert not (tmp_path / "data_analysis").exists()


def _native_result_publication(tmp_path: Path, monkeypatch, unit):
    """Supply synthetic certified results, retaining actual native synthesis/store."""
    inp = _input(tmp_path)
    source = _Bridge(analysis_input=inp)
    selected = next(
        skill for skill in source.discovery.skills if skill.card.skill_id == "summary_statistics"
    )
    plan = AnalysisPlan.model_validate(source.generate("", "", label="data_analysis.plan"))
    coverage = dict(
        population_unit="examples",
        analyzed_count=4,
        total_available=4,
        binding_ids=("summary-values",),
        selection_sha256="2" * 64,
        split_id="validation",
        sampling_strategy="uniform",
    )
    result = SkillResult(
        result_id="request.summary-invocation.result",
        invocation_id="summary-invocation",
        execution_origin="reference_skill",
        skill_identity=selected.identity,
        status="completed",
        summary="Synthetic certified measurement.",
        quantitative_results=(
            {"result_key": "mean", "value": 12.0, "unit": unit, "description": "Synthetic mean."},
        ),
        coverage=coverage,
        resource_usage={"wall_time_s": 0.1, "device": "cpu"},
        provenance={
            "plan_sha256": canonical_sha256(plan),
            "parameter_schema_sha256": "3" * 64,
            "validated_parameters_sha256": "4" * 64,
            "authorization_receipts": (),
            "environment_lock_verified": True,
            "started_at": "2026-01-01T00:00:00Z",
            "finished_at": "2026-01-01T00:00:01Z",
        },
    )
    before = canonical_json_bytes(result)
    calls = []

    def generate(system, user, *, label):
        calls.append(label)
        draft = source.generate(system, user, label=label)
        draft["findings"][0]["quantitative_result_ids"] = ["mean"]
        return draft

    def active(current, store, budget, run_seed):
        assert current == inp and run_seed == 11
        plan_ref = store.write_plan(plan)
        result_ref = store.append_skill_result(result)
        return DataAnalysisAgent._synthesize_report(
            SimpleNamespace(generate=generate),
            inp=inp,
            plan=plan,
            plan_ref=plan_ref,
            discovery_digest=source.discovery.snapshot_digest,
            results=(result,),
            result_refs=(result_ref,),
            invocation_by_result={
                result.result_id: SimpleNamespace(
                    resolved_scope=inp.available_assets[0].authorized_scope
                )
            },
            inspected_assets={"dataset"},
            store=store,
            generated_skill_registry=None,
        )

    agent = DataAnalysisAgent(task_analysis_capability=object(), run_seed=11)
    monkeypatch.setattr(agent, "_run_active", active)
    report = agent.run(inp)
    assert calls == ["data_analysis.synthesis"]
    assert canonical_json_bytes(result) == before
    root = tmp_path / "data_analysis/standalone/request"
    assert (root / "skill_results.jsonl").read_bytes() == before + b"\n"
    assert (root / "report.json").read_bytes() == canonical_json_bytes(report)
    assert report.skill_result_summaries[0].key_quantitative_results == result.quantitative_results
    assert (root / "budget_receipt.json").exists()
    return report, (root / "report.md").read_text()


@pytest.mark.parametrize("unit", ["Hz\n## forged-metadata\n```", '"\\n"', "μm", None])
def test_native_certified_unit_survives_real_summary_and_store(tmp_path, monkeypatch, unit):
    report, markdown = _native_result_publication(tmp_path, monkeypatch, unit)
    assert report.skill_result_summaries[0].key_quantitative_results[0].unit == unit
    row = next(line for line in markdown.splitlines() if line.startswith("- mean: 12.0"))
    displayed = row.removeprefix("- mean: 12.0").removesuffix(" — Synthetic mean.")
    if unit and ("\n" in unit or unit.startswith('"')):
        assert json.loads(displayed.strip()) == unit
    else:
        assert displayed == (" " + unit if unit else "")
    assert not any(line.startswith(("## forged-metadata", "```")) for line in markdown.splitlines())
