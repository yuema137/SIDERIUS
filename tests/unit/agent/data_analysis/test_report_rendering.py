"""Human report measurement literals stay on their owned row (#1632)."""

import json
from pathlib import Path

import pytest

from agent.data_analysis.rendering import render_report_markdown
from agent.schemas.data_analysis.common import canonical_json_bytes, canonical_sha256
from agent.schemas.data_analysis.report import DataAnalysisReport
from nodes.data_analysis_agent import DataAnalysisAgent
from tests.unit.agent.protocols.test_composable_scientific_evidence import _report
from tests.unit.nodes.test_data_analysis_agent import _input

SEPARATORS = ("\n", "\r\n", "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")
PREFIX = "- peak_hz: "
SUFFIX = " Hz — Dominant residual frequency."


def report_with_value(value) -> DataAnalysisReport:
    raw = _report().model_dump(mode="python")
    raw["skill_result_summaries"][0]["key_quantitative_results"][0]["value"] = value
    return DataAnalysisReport.model_validate(raw)


def displayed_literal(markdown: str) -> str:
    row = next(line for line in markdown.splitlines() if line.startswith(PREFIX))
    assert row.endswith(SUFFIX)
    return row.removeprefix(PREFIX).removesuffix(SUFFIX)


@pytest.mark.parametrize("separator", SEPARATORS)
@pytest.mark.parametrize("prefix_size", [1, 65536])
def test_literal_value_cannot_open_a_report_heading_or_fence(separator, prefix_size):
    """Raw insertion lets a certified value forge independent Markdown structure."""
    value = separator.join(["x" * prefix_size, "μ🙂", "### forged-value-heading", "```", "~~~", ""])
    report = report_with_value(value)
    before = canonical_json_bytes(report)
    markdown = render_report_markdown(report)
    assert json.loads(displayed_literal(markdown)) == value
    assert len(markdown.splitlines()) == len(
        render_report_markdown(report_with_value(None)).splitlines()
    )
    assert not any(
        line.startswith(("### forged-value-heading", "```", "~~~"))
        for line in markdown.splitlines()
    )
    assert canonical_json_bytes(report) == before


@pytest.mark.parametrize("separator", SEPARATORS)
@pytest.mark.parametrize("prefix", ["", "tail"])
def test_standalone_and_trailing_separator_are_not_mistaken_for_one_line(separator, prefix):
    value = prefix + separator
    assert json.loads(displayed_literal(render_report_markdown(report_with_value(value)))) == value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "suppressed"),
        (True, "True"),
        (False, "False"),
        (12, "12"),
        (12.0, "12.0"),
        (1e-50, "1e-50"),
        (1e50, "1e+50"),
        (5e-324, "5e-324"),
        (-0.0, "-0.0"),
        (float("inf"), "inf"),
        (float("-inf"), "-inf"),
        (float("nan"), "nan"),
        ("", ""),
        ("nominal", "nominal"),
        ("10⁻¹² μm 🙂", "10⁻¹² μm 🙂"),
        ("`raw` ``` ~~~", "`raw` ``` ~~~"),
        ("1e-50", "1e-50"),
    ],
)
def test_ordinary_values_preserve_the_complete_report_bytes(value, expected):
    """The change must not round numbers, quote safe text, or rename suppression."""
    baseline = render_report_markdown(report_with_value(None))
    expected_report = baseline.replace(PREFIX + "suppressed" + SUFFIX, PREFIX + expected + SUFFIX)
    report = report_with_value(value)
    before = canonical_json_bytes(report)
    assert render_report_markdown(report) == expected_report
    assert canonical_json_bytes(report) == before


def test_leading_quote_reservation_keeps_encoded_looking_strings_distinct():
    raw = "μ\n### forged-value-heading\n```"
    values = (raw, json.dumps(raw), '"quote', '"', '"\\n"')
    literals = [
        displayed_literal(render_report_markdown(report_with_value(value))) for value in values
    ]
    assert len(set(literals)) == len(values)
    assert [json.loads(literal) for literal in literals] == list(values)


@pytest.mark.parametrize(
    "value", ["μ\n### forged-value-heading\n```\n~~~", '"\\n"', 1e-50, True, None, "safe μ🙂"]
)
def test_real_node_publishes_contained_markdown_and_unchanged_canonical_report(
    tmp_path: Path, monkeypatch, value
):
    """Only synthesis is supplied; real Node.run/store publication must use the formatter."""
    inp = _input(tmp_path)
    raw = report_with_value(value).model_dump(mode="python")
    raw["input_digest"] = raw["provenance"]["input_digest"] = canonical_sha256(inp)
    report = DataAnalysisReport.model_validate(raw)
    before = canonical_json_bytes(report)
    agent = DataAnalysisAgent(task_analysis_capability=object(), run_seed=11)
    monkeypatch.setattr(agent, "_run_active", lambda *args: report)
    assert agent.run(inp) is report
    root = tmp_path / "data_analysis/standalone/request"
    assert (root / "report.json").read_bytes() == before
    assert canonical_json_bytes(report) == before
    markdown = (root / "report.md").read_text(encoding="utf-8")
    literal = displayed_literal(markdown)
    if isinstance(value, str) and value.startswith(("μ\n", '"')):
        assert json.loads(literal) == value
    else:
        assert literal == ("suppressed" if value is None else str(value))
    assert not any(
        line.startswith(("### forged-value-heading", "```", "~~~"))
        for line in markdown.splitlines()
    )
    assert (root / "budget_receipt.json").is_file()
