from __future__ import annotations

from erboard.report.models import ReviewReport
from erboard.review.state import ReviewState


class ReviewReportBuilder:
    """Build a deterministic report from completed review state."""

    def build(self, state: ReviewState) -> ReviewReport:
        if state.execution is None:
            raise ValueError(
                "Review execution metadata is required to build a report.",
            )

        execution = state.execution

        results = [
            execution_agent.result
            for execution_agent in execution.agents
            if execution_agent.result is not None
        ]

        return ReviewReport(
            repository_name=execution.repository_name,
            repository_path=execution.repository_path,
            provider=execution.provider,
            model=execution.model,
            started_at=execution.started_at,
            completed_at=execution.completed_at,
            duration_ms=execution.duration_ms,
            status=execution.status,
            agents=list(execution.agents),
            results=results,
            total_findings=sum(len(result.findings) for result in results),
            synthesis=state.synthesis,
        )
