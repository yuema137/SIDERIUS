"""Deterministic human-readable rendering of the canonical report."""

from __future__ import annotations

import json

from agent.schemas.data_analysis.report import DataAnalysisReport


def _literal_text(value: str) -> str:
    """Keep literal metadata on its owned line, with reversible quote reservation."""
    if value.startswith('"') or value.splitlines() != ([value] if value else []):
        return json.dumps(value, ensure_ascii=True)
    return value


def _measurement_value(value: float | int | str | bool | None) -> str:
    """Keep literal values separate from numeric formatting and suppression."""
    if isinstance(value, str):
        return _literal_text(value)
    return "suppressed" if value is None else str(value)


def render_report_markdown(report: DataAnalysisReport) -> str:
    lines = [
        f"# Data Analysis Report: {_literal_text(report.report_id)}",
        "",
        report.executive_summary,
        "",
    ]
    if report.source_scope is not None:
        lines.extend(["## Source scope", ""])
        lines.append(f"- Mode: {report.source_scope.mode}")
        lines.extend(
            f"- Raw input: {_literal_text(asset_id)}"
            for asset_id in report.source_scope.raw_input_asset_ids
        )
        lines.extend(
            f"- Historical model: {_literal_text(asset_id)}"
            for asset_id in report.source_scope.historical_model_asset_ids
        )
        lines.extend(["", "## Sources actually inspected", ""])
        lines.extend(f"- {_literal_text(asset_id)}" for asset_id in report.assets_inspected)
        if not report.assets_inspected:
            lines.append("- None")
        lines.append("")
    lines.extend(["## Questions", ""])
    for outcome in report.question_outcomes:
        lines.append(
            f"- **{_literal_text(outcome.question_id)}** ({outcome.status}): {outcome.summary}"
        )
    lines.extend(["", "## Findings", ""])
    if report.findings:
        for finding in report.findings:
            lines.append(f"### {_literal_text(finding.finding_id)}")
            lines.extend(
                [
                    "",
                    finding.statement,
                    "",
                    f"Confidence: {finding.confidence.level} — {finding.confidence.rationale}",
                    "",
                    f"Coverage: {finding.coverage.analyzed_count} "
                    f"{_literal_text(finding.coverage.population_unit)} on {_literal_text(finding.coverage.split_id)}",
                    "",
                    f"Modeling relevance: {finding.modeling_relevance}",
                    "",
                ]
            )
    else:
        lines.extend(["No supported findings were produced.", ""])
    lines.extend(["## Certified measurements", ""])
    for result in report.skill_result_summaries:
        method = result.skill_id or result.generated_program_id
        lines.append(f"### {_literal_text(str(method))} ({result.status})")
        lines.extend(["", result.summary, ""])
        if result.coverage is not None:
            lines.append(
                f"Coverage: {result.coverage.analyzed_count} "
                f"{_literal_text(result.coverage.population_unit)} on {_literal_text(result.coverage.split_id)}"
            )
        for measurement in result.key_quantitative_results:
            value = measurement.value
            rendered = _measurement_value(value)
            unit = f" {_literal_text(measurement.unit)}" if measurement.unit else ""
            lines.append(
                f"- {_literal_text(measurement.result_key)}: {rendered}{unit} — {measurement.description}"
            )
        if not result.key_quantitative_results:
            lines.append("- No certified quantitative values.")
        lines.append("")
    lines.extend(["## Limitations", ""])
    if report.limitations:
        lines.extend(f"- {item.statement}" for item in report.limitations)
    else:
        lines.append("- None reported.")
    lines.extend(["", "## Resource usage", ""])
    lines.append(
        f"Attempted {report.resource_usage.attempted_invocations} analysis invocation(s); "
        f"completed {report.resource_usage.completed_invocations}; "
        f"total observed wall time {report.resource_usage.total_wall_time_s:.3f} s."
    )
    return "\n".join(lines).rstrip() + "\n"
