from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from erboard.core.agent import AgentResult
from erboard.review.execution import (
    AgentExecution,
    AgentExecutionStatus,
)
from erboard.synthesis.models import ReviewSynthesis


class ReviewReport(BaseModel):
    schema_version: str = "1.0"

    repository_name: str
    repository_path: str
    project_types: list[str] | None = None

    provider: str
    model: str

    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: float | None = None

    status: AgentExecutionStatus

    agents: list[AgentExecution] = Field(default_factory=list)

    results: list[AgentResult] = Field(default_factory=list)

    total_findings: int = 0

    synthesis: ReviewSynthesis | None = None

    def findings_by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {}

        for result in self.results:
            for finding in result.findings:
                severity = str(
                    finding.severity.value
                    if hasattr(finding.severity, "value")
                    else finding.severity
                )
                counts[severity] = counts.get(severity, 0) + 1

        return counts

    def findings_by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {}

        for result in self.results:
            for finding in result.findings:
                category = str(
                    finding.category.value
                    if hasattr(finding.category, "value")
                    else finding.category
                )
                counts[category] = counts.get(category, 0) + 1

        return counts
