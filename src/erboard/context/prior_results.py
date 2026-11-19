from __future__ import annotations

from erboard.core.agent import AgentResult


class PriorResultsFormatter:
    """Format dependency results for consumption by another agent."""

    def format(
        self,
        results: dict[str, AgentResult],
    ) -> str:
        if not results:
            return "No prior agent findings are available."

        sections: list[str] = []

        for agent_name in sorted(results):
            result = results[agent_name]
            lines = [
                f"Agent: {agent_name}",
                f"Summary: {result.summary}",
            ]

            if result.findings:
                lines.append("Findings:")

                for index, finding in enumerate(result.findings, start=1):
                    lines.extend(
                        [
                            f"{index}. {finding.title}",
                            f"   Category: {finding.category}",
                            f"   Severity: {finding.severity}",
                            f"   Description: {finding.description}",
                            f"   Impact: {finding.impact}",
                            f"   Recommendation: {finding.recommendation}",
                            f"   Confidence: {finding.confidence:.2f}",
                            "   Evidence IDs: " + ", ".join(finding.evidence_ids),
                        ],
                    )
            else:
                lines.append("Findings: none.")

            sections.append("\n".join(lines))

        return "\n\n".join(sections)
