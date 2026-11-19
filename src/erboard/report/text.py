from __future__ import annotations

from erboard.report.models import ReviewReport


class TextReportRenderer:
    """Render a review report for terminal consumption."""

    def render(self, report: ReviewReport) -> str:
        lines: list[str] = []

        lines.append(f"Repository: {report.repository_name}")
        if report.project_types:
            lines.append(f"Type:       {', '.join(report.project_types)}")
        elif report.project_types is not None:
            lines.append("Type:       unknown")
        lines.extend(
            [
                f"Provider: {report.provider}",
                f"Model: {report.model}",
                f"Status: {report.status}",
            ],
        )

        if report.duration_ms is not None:
            lines.append(
                f"Duration: {report.duration_ms / 1000:.2f}s",
            )

        lines.append("")
        lines.append("Agents")
        lines.append("======")

        for agent in report.agents:
            duration = f"{agent.duration_ms / 1000:.2f}s" if agent.duration_ms is not None else "-"

            lines.append(
                f"- {agent.agent_name}: "
                f"{agent.status} "
                f"({duration}) "
                f"[{agent.finding_count} findings]",
            )

        lines.append("")
        lines.append(
            f"Total findings: {report.total_findings}",
        )

        severity_counts = report.findings_by_severity()

        if severity_counts:
            lines.append("")
            lines.append("Findings by severity")
            lines.append("====================")

            for severity in sorted(severity_counts):
                lines.append(
                    f"- {severity}: {severity_counts[severity]}",
                )

        if report.synthesis is not None:
            lines.append("")
            lines.append("Synthesis")
            lines.append("=========")
            lines.append(f"Raw findings: {report.total_findings}")
            lines.append(f"Consolidated findings: {len(report.synthesis.findings)}")
            lines.append(f"Themes: {len(report.synthesis.themes)}")

            if report.synthesis.executive_summary:
                lines.append("")
                lines.append(f"Executive Summary: {report.synthesis.executive_summary}")

            if report.synthesis.themes:
                lines.append("")
                lines.append("Themes:")
                for theme in report.synthesis.themes:
                    lines.append(f"- {theme.title}: {theme.summary}")

            if report.synthesis.findings:
                lines.append("")
                lines.append("Consolidated Findings:")
                for finding in report.synthesis.findings:
                    sources = ", ".join(finding.finding_ids)
                    lines.append(
                        f"- [{finding.severity}] {finding.title} (sources: {sources})",
                    )

        return "\n".join(lines)
