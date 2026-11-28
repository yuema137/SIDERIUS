"""Typed human-report literal metadata keeps structure inside its owned line."""

import json

import pytest

from agent.data_analysis.rendering import render_report_markdown
from agent.schemas.data_analysis.common import canonical_json_bytes
from agent.schemas.data_analysis.report import DataAnalysisReport
from tests.unit.agent.protocols.test_composable_scientific_evidence import _report

FIELDS = (
    "report_id",
    "raw_input_asset_id",
    "historical_model_asset_id",
    "inspected_asset_id",
    "question_id",
    "finding_id",
    "skill_id",
    "generated_program_id",
    "result_key",
    "unit",
    "population_unit",
    "split_id",
)


def metadata_report(field, value):
    raw = _report().model_dump(mode="python")
    summary = raw["skill_result_summaries"][0]
    finding = raw["findings"][0]
    if field == "report_id":
        raw["report_id"] = value
    elif field == "raw_input_asset_id":
        raw["source_scope"] = {"mode": "automatic", "raw_input_asset_ids": ("residuals", value)}
    elif field == "historical_model_asset_id":
        raw["source_scope"] = {
            "mode": "automatic",
            "raw_input_asset_ids": ("residuals",),
            "historical_model_asset_ids": (value,),
        }
    elif field == "inspected_asset_id":
        raw["assets_inspected"] = (value,)
        raw["source_scope"] = {"mode": "automatic", "raw_input_asset_ids": (value,)}
    elif field == "question_id":
        raw["question_outcomes"][0]["question_id"] = value
    elif field == "finding_id":
        finding["finding_id"] = value
        raw["question_outcomes"][0]["finding_ids"] = (value,)
    elif field == "skill_id":
        summary["skill_id"] = value
        finding["method_skill_ids"] = (value,)
    elif field == "generated_program_id":
        summary.update(
            execution_origin="generated_program", skill_id=None, generated_program_id=value
        )
        finding.update(method_skill_ids=(), method_generated_program_ids=(value,))
    elif field == "result_key":
        summary["key_quantitative_results"][0]["result_key"] = value
        finding["evidence"][0]["quantitative_result_ids"] = (value,)
    elif field == "unit":
        summary["key_quantitative_results"][0]["unit"] = value
    else:
        summary["coverage"][field] = value
        finding["coverage"][field] = value
        if field == "split_id":
            finding["scope"]["split_id"] = value
            raw["analysis_scope"][0]["split_id"] = value
    return DataAnalysisReport.model_validate(raw)


ROWS = {
    "report_id": ("# Data Analysis Report: ", ""),
    "raw_input_asset_id": ("- Raw input: ", ""),
    "historical_model_asset_id": ("- Historical model: ", ""),
    "inspected_asset_id": ("- ", ""),
    "question_id": ("- **", "** (addressed): Residual structure measured."),
    "finding_id": ("### ", ""),
    "skill_id": ("### ", " (completed)"),
    "generated_program_id": ("### ", " (completed)"),
    "result_key": ("- ", ": 12.0 Hz — Dominant residual frequency."),
    "unit": ("- peak_hz: 12.0 ", " — Dominant residual frequency."),
    "population_unit": ("Coverage: 5 ", " on validation"),
    "split_id": ("Coverage: 5 examples on ", ""),
}


def encoded_metadata(markdown, field):
    prefix, suffix = ROWS[field]
    rows = [
        line
        for line in markdown.splitlines()
        if line.startswith(prefix + '"') and line.endswith(suffix)
    ]
    assert len(rows) == (2 if field in ("population_unit", "split_id") else 1)
    return [line[len(prefix) : len(line) - len(suffix) if suffix else None] for line in rows]


@pytest.mark.parametrize("field", FIELDS)
def test_every_literal_metadata_seam_contains_its_typed_value(field):
    """Each field must stop a distinct legal label from creating another heading."""
    value = "literal\n## forged-metadata\n```\n~~~"
    report = metadata_report(field, value)
    before = canonical_json_bytes(report)
    markdown = render_report_markdown(report)
    assert all(json.loads(literal) == value for literal in encoded_metadata(markdown, field))
    assert len(markdown.splitlines()) == len(
        render_report_markdown(metadata_report(field, "literal")).splitlines()
    )
    assert not any(
        line.startswith(("## forged-metadata", "```", "~~~")) for line in markdown.splitlines()
    )
    assert canonical_json_bytes(report) == before


@pytest.mark.parametrize(
    "separator",
    ["\n", "\r\n", "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"],
)
def test_metadata_separator_policy_through_real_report_fields(separator):
    # NonEmptyStr normalizes surrounding whitespace; preserve a legal interior
    # separator for IDs. Unit is an ordinary str and retains standalone tails.
    for field, value in (
        ("report_id", "head" + separator + "tail"),
        ("unit", separator),
        ("unit", "尾μ🙂" + separator),
    ):
        markdown = render_report_markdown(metadata_report(field, value))
        assert [json.loads(item) for item in encoded_metadata(markdown, field)] == [value]


@pytest.mark.parametrize("size", [1, 65536])
def test_large_unicode_metadata_and_quote_collisions_remain_reversible(size):
    raw = "x" * size + "μ🙂\n## forged-metadata"
    values = (raw, json.dumps(raw), '"', '"\\n"')
    literals = [
        encoded_metadata(render_report_markdown(metadata_report("unit", value)), "unit")[0]
        for value in values
    ]
    assert len(set(literals)) == len(values)
    assert [json.loads(item) for item in literals] == list(values)


SAFE_REPORT = """# Data Analysis Report: report-1

A narrowband residual remains near 12 Hz.

## Questions

- **q1** (addressed): Residual structure measured.

## Findings

### finding-1

Residual power peaks near 12 Hz.

Confidence: high — Measured peak.

Coverage: 5 examples on validation

Modeling relevance: Motivates checking frequency-aware methods.

## Certified measurements

### residual_spectrum (completed)

Peak measured.

Coverage: 5 examples on validation
- peak_hz: 12.0 Hz — Dominant residual frequency.

## Limitations

- None reported.

## Resource usage

Attempted 1 analysis invocation(s); completed 1; total observed wall time 0.100 s.
"""


def test_safe_report_bytes_and_narrative_prose_remain_unchanged():
    assert render_report_markdown(_report()) == SAFE_REPORT
    raw = _report().model_dump(mode="python")
    raw["executive_summary"] = "Narrative\n## authored prose"
    raw["skill_result_summaries"][0]["key_quantitative_results"][0]["description"] = (
        "Description\n## authored explanation"
    )
    report = DataAnalysisReport.model_validate(raw)
    markdown = render_report_markdown(report)
    assert "Narrative\n## authored prose" in markdown
    assert "Description\n## authored explanation" in markdown


@pytest.mark.parametrize("unit", [None, "", "Hz", "μm 🙂", "`unit` ``` ~~~"])
def test_safe_optional_units_preserve_previous_report_bytes(unit):
    expected = " " + unit if unit else ""
    report = metadata_report("unit", unit)
    assert render_report_markdown(report) == SAFE_REPORT.replace(
        "12.0 Hz —", "12.0" + expected + " —"
    )
