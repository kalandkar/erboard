from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from erboard.policy.models import FailureThreshold
from erboard.synthesis.deduplication import SEVERITY_ORDER
from erboard.synthesis.models import ReviewTheme, SynthesizedFinding

if TYPE_CHECKING:
    from erboard.reporting.models import FinalReviewReport, OutputFormat

DIVIDER = "─" * 46


PRIORITY_ORDER: dict[str, int] = {
    "p0": 0,
    "p1": 1,
    "p2": 2,
    "p3": 3,
}


def _finding_sort_key(
    finding: SynthesizedFinding,
) -> tuple[int, int, float, str, str, tuple[str, ...]]:
    """Deterministic sort key: priority, severity desc, confidence desc, category, title, ids."""
    priority_val = (
        finding.priority.value.lower()
        if hasattr(finding.priority, "value")
        else str(finding.priority).lower()
    )
    priority_rank = PRIORITY_ORDER.get(priority_val, 99)
    severity_rank = -SEVERITY_ORDER.get(finding.severity, 0)
    conf_rank = -float(getattr(finding, "confidence", 1.0))
    category_val = (
        finding.category.value if hasattr(finding.category, "value") else str(finding.category)
    )
    return (
        priority_rank,
        severity_rank,
        conf_rank,
        category_val,
        finding.title,
        tuple(finding.finding_ids),
    )


def _theme_sort_key(theme: ReviewTheme) -> tuple[str, tuple[str, ...]]:
    """Deterministic sort key for themes: title ascending, then finding_ids."""
    return (
        theme.title,
        tuple(theme.finding_ids),
    )


def _extract_sources(finding: SynthesizedFinding) -> list[str]:
    """Extract distinct agent names from finding_ids formatted as agent_name:index."""
    sources: list[str] = []
    for fid in finding.finding_ids:
        agent_name = fid.split(":")[0] if ":" in fid else fid
        if agent_name and agent_name not in sources:
            sources.append(agent_name)
    return sorted(sources)


def _extract_finding_id(finding: SynthesizedFinding) -> str:
    """Extract a stable identifier string from a finding."""
    if getattr(finding, "id", None):
        return str(finding.id)
    if getattr(finding, "finding_ids", None):
        ids = finding.finding_ids
        if isinstance(ids, list) and ids:
            return str(ids[0])
    if getattr(finding, "title", None):
        return str(finding.title)
    return str(finding)


def _extract_evidence(finding: SynthesizedFinding) -> list[str]:
    """Extract evidence paths/ranges and evidence IDs from finding."""
    items: list[str] = []
    if finding.evidence:
        for ev in finding.evidence:
            if ev and ev not in items:
                items.append(ev)
    elif getattr(finding, "evidence_details", None):
        for ed in finding.evidence_details:
            if ed.location and ed.location not in items:
                items.append(ed.location)
    if finding.evidence_ids:
        for eid in finding.evidence_ids:
            if eid and eid not in items:
                items.append(eid)
    return items


def _format_finding_json(finding: SynthesizedFinding) -> dict[str, Any]:
    """Serialize a synthesized finding to a dictionary including derived priority."""
    data = finding.model_dump(mode="json")
    priority_val = (
        finding.priority.value if hasattr(finding.priority, "value") else str(finding.priority)
    )
    data["priority"] = priority_val.lower()
    return data


class ReportFormatter:
    """Non-AI deterministic formatter for final engineering review reports."""

    def format_terminal(self, report: FinalReviewReport) -> str:
        """Render a deterministic, structured terminal report."""
        # Immutable sorting: work on local copies
        sorted_findings = sorted(report.findings, key=_finding_sort_key)
        sorted_themes = sorted(report.themes, key=_theme_sort_key)

        sections: list[str] = []

        # 1. Header
        header_lines = [
            "Engineering Review Board",
            DIVIDER,
            f"Repository: {report.repository}",
        ]
        if report.project_types:
            type_str = ", ".join(report.project_types)
            header_lines.append(f"Type:       {type_str}")
        elif report.project_types is not None:
            header_lines.append("Type:       unknown")
        header_lines.append(f"Agents:     {report.statistics.agents_executed}")
        if report.duration_seconds is not None:
            header_lines.append(f"Duration:   {report.duration_seconds:.2f}s")
        sections.append("\n".join(header_lines))

        # 2. Executive Summary
        exec_summary = (
            report.executive_summary or report.summary or "No executive summary provided."
        )
        sections.append(f"Executive Summary\n{DIVIDER}\n{exec_summary}")

        # 3. Key Themes
        theme_lines = [
            "Key Themes",
            DIVIDER,
        ]
        if sorted_themes:
            for idx, theme in enumerate(sorted_themes, 1):
                theme_lines.append(f"{idx}. {theme.title}")
        else:
            theme_lines.append("No key themes identified.")
        sections.append("\n".join(theme_lines))

        # 4. Findings
        findings_lines = [
            "Findings",
            DIVIDER,
        ]
        if sorted_findings:
            finding_blocks: list[str] = []
            for finding in sorted_findings:
                f_lines: list[str] = []
                severity_str = (
                    finding.severity.value.upper()
                    if hasattr(finding.severity, "value")
                    else str(finding.severity).upper()
                )
                priority_str = (
                    finding.priority.value.upper()
                    if hasattr(finding.priority, "value")
                    else str(finding.priority).upper()
                )
                confidence_pct = f"{int(round(finding.confidence * 100))}%"
                category_str = (
                    finding.category.value
                    if hasattr(finding.category, "value")
                    else str(finding.category)
                )

                f_lines.append(
                    f"[{severity_str} | {priority_str} | {confidence_pct}] {finding.title}"
                )
                if getattr(finding, "id", None):
                    f_lines.append(f"  ID:          {finding.id}")
                f_lines.append(f"  Category:    {category_str}")
                f_lines.append(f"  Confidence:  {confidence_pct}")

                sources = finding.finding_ids if finding.finding_ids else _extract_sources(finding)
                if sources:
                    f_lines.append(f"  Sources:     {', '.join(sources)}")

                if getattr(finding, "corroboration_count", 1) > 1 and getattr(
                    finding, "source_agents", None
                ):
                    agents_str = ", ".join(finding.source_agents)
                    f_lines.append(
                        f"  Consensus:   {finding.corroboration_count} agents ({agents_str})"
                    )

                if getattr(finding, "matched_themes", None):
                    f_lines.append(f"  Themes:      {', '.join(finding.matched_themes)}")

                evidence_items = _extract_evidence(finding)
                if evidence_items:
                    f_lines.append(f"  Evidence:    {', '.join(evidence_items)}")

                desc = finding.summary or (
                    finding.description if hasattr(finding, "description") else ""
                )
                if desc:
                    f_lines.append(f"  Summary:     {desc}")

                if finding.impact:
                    f_lines.append(f"  Impact:      {finding.impact}")

                if finding.recommendation:
                    f_lines.append(f"  Recommendation: {finding.recommendation}")

                finding_blocks.append("\n".join(f_lines))

            findings_content = "\n\n".join(finding_blocks)
            findings_lines.append("")
            findings_lines.append(findings_content)
        else:
            findings_lines.append("No findings identified.")
        sections.append("\n".join(findings_lines))

        # 5. Hiring Signals Assessment
        if getattr(report, "hiring_signals", None) and report.hiring_signals.enabled:
            ph = report.hiring_signals
            ph_lines = [
                "Hiring Signals Assessment",
                DIVIDER,
            ]
            if ph.executive_summary:
                ph_lines.append(f"Executive Summary:\n{ph.executive_summary}\n")
            if ph.technical_perspective:
                ph_lines.append(f"Technical Reviewer Perspective:\n{ph.technical_perspective}\n")
            if ph.nontechnical_perspective:
                ph_lines.append(
                    f"Non-Technical Hiring Perspective:\n{ph.nontechnical_perspective}\n"
                )
            if ph.limitations:
                ph_lines.append(f"Assessment Limitations & Verification Notes:\n{ph.limitations}\n")

            counts_str = (
                f"Summary Counts: {ph.demonstrated_count} Demonstrated Strengths | "
                f"{ph.potential_count} Potential / Verify | {ph.gap_count} Actionable Gaps | "
                f"{ph.unknown_count} Unknowns"
            )
            ph_lines.append(counts_str)

            if ph.signals:
                ph_lines.append("")
                sig_blocks: list[str] = []
                for sig in ph.signals:
                    s_lines = []
                    status_badge = f"[{sig.status.upper()}]"
                    conf_pct = f"{int(round(sig.confidence * 100))}%"
                    s_lines.append(f"{status_badge} {sig.title}")
                    s_lines.append(f"  Dimension:       {sig.signal_dimension}")
                    if sig.status == "gap":
                        sev_val = (
                            sig.severity.value.upper()
                            if hasattr(sig.severity, "value")
                            else str(sig.severity).upper()
                        )
                        s_lines.append(f"  Severity:        {sev_val}")
                    s_lines.append(f"  Confidence:      {conf_pct}")
                    if sig.evidence:
                        s_lines.append(f"  Locations:       {', '.join(sig.evidence)}")
                    if sig.summary:
                        s_lines.append(f"  What Evidence Shows: {sig.summary}")
                    if sig.hiring_relevance:
                        s_lines.append(f"  Hiring Relevance:    {sig.hiring_relevance}")
                    if sig.recommendation:
                        s_lines.append(
                            f"  Recommendation / Interview Talking Point: {sig.recommendation}"
                        )
                    sig_blocks.append("\n".join(s_lines))
                ph_lines.append("\n\n".join(sig_blocks))
            sections.append("\n".join(ph_lines))

        # 6. Review Statistics
        stats = report.statistics
        stats_lines = [
            "Review Statistics",
            DIVIDER,
            f"Raw findings:          {stats.raw_findings}",
            f"Consolidated findings: {stats.consolidated_findings}",
            f"Themes:                 {stats.themes}",
        ]
        if stats.total_tokens is not None:
            stats_lines.append(f"Total tokens:          {stats.total_tokens:,}")
        sections.append("\n".join(stats_lines))

        # 7. Review Policy
        if report.policy is not None and report.policy.threshold != FailureThreshold.NONE:
            policy = report.policy
            status_str = "PASSED" if policy.passed else "FAILED"
            count = len(policy.matching_finding_ids)
            word = "finding meets" if count == 1 else "findings meet"
            policy_lines = [
                "Review Policy",
                DIVIDER,
                f"Threshold: {policy.threshold.value.upper()}",
                f"Status:    {status_str}",
                "",
                f"{count} {word} the configured threshold.",
            ]
            if not policy.passed and policy.matching_finding_ids:
                matching_findings = [
                    f
                    for f in sorted_findings
                    if _extract_finding_id(f) in policy.matching_finding_ids
                ]
                if matching_findings:
                    policy_lines.append("")
                    for mf in matching_findings:
                        sev = (
                            mf.severity.value.upper()
                            if hasattr(mf.severity, "value")
                            else str(mf.severity).upper()
                        )
                        fid = _extract_finding_id(mf)
                        policy_lines.append(f"- [{sev}] {mf.title} ({fid})")
                else:
                    policy_lines.append("")
                    for fid in policy.matching_finding_ids:
                        policy_lines.append(f"- {fid}")
            sections.append("\n".join(policy_lines))

        return "\n\n".join(sections)

    def format_json(self, report: FinalReviewReport) -> str:
        """Render the review report as deterministic, valid JSON."""
        # Immutable sorting: work on local copies
        sorted_findings = sorted(report.findings, key=_finding_sort_key)
        sorted_themes = sorted(report.themes, key=_theme_sort_key)

        summary_text = report.summary or report.executive_summary or ""

        stats_payload = {
            "agents_executed": report.statistics.agents_executed,
            "raw_findings": report.statistics.raw_findings,
            "consolidated_findings": report.statistics.consolidated_findings,
            "themes": report.statistics.themes,
        }
        if report.statistics.total_tokens is not None:
            stats_payload["total_tokens"] = report.statistics.total_tokens
        if report.statistics.prompt_tokens is not None:
            stats_payload["prompt_tokens"] = report.statistics.prompt_tokens
        if report.statistics.completion_tokens is not None:
            stats_payload["completion_tokens"] = report.statistics.completion_tokens

        payload = {
            "repository": report.repository,
            "summary": summary_text,
            "themes": [theme.model_dump(mode="json") for theme in sorted_themes],
            "findings": [_format_finding_json(finding) for finding in sorted_findings],
            "statistics": stats_payload,
        }

        if getattr(report, "project_types", None) is not None:
            payload["project_types"] = report.project_types

        if report.total_usage is not None:
            payload["total_usage"] = report.total_usage.model_dump(mode="json")

        if getattr(report, "provider", None):
            payload["provider"] = report.provider
        if getattr(report, "model", None):
            payload["model"] = report.model
        if getattr(report, "providers", None):
            payload["providers"] = list(report.providers)
        if getattr(report, "models", None):
            payload["models"] = list(report.models)
        if getattr(report, "synthesis_provider", None):
            payload["synthesis_provider"] = report.synthesis_provider
        if getattr(report, "synthesis_model", None):
            payload["synthesis_model"] = report.synthesis_model

        if report.policy is not None:
            payload["policy"] = {
                "fail_on": report.policy.threshold.value,
                "matching_finding_ids": report.policy.matching_finding_ids,
                "passed": report.policy.passed,
            }

        if report.executive_summary and report.executive_summary != summary_text:
            payload["executive_summary"] = report.executive_summary

        if report.duration_seconds is not None:
            payload["duration_seconds"] = report.duration_seconds

        if getattr(report, "agent_executions", None):
            payload["agent_executions"] = [
                ae.model_dump(mode="json") for ae in report.agent_executions
            ]

        if getattr(report, "repository_overview", None) is not None:
            payload["repository_overview"] = report.repository_overview.model_dump(mode="json")

        if getattr(report, "hiring_signals", None) is not None:
            payload["hiring_signals"] = report.hiring_signals.model_dump(mode="json")
        if hasattr(report, "partial_metadata_dict"):
            payload.update(report.partial_metadata_dict())

        return json.dumps(payload, indent=2, sort_keys=True)

    def format(
        self,
        report: FinalReviewReport,
        format: OutputFormat | str = "terminal",
    ) -> str:
        """Format the report into the specified format."""
        format_str = str(format).lower()
        if format_str in ("json", "format.json"):
            return self.format_json(report)
        return self.format_terminal(report)
