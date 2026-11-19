from datetime import UTC, datetime

import pytest

from erboard.core.agent import AgentResult
from erboard.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erboard.report import ReviewReportBuilder
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.execution import (
    AgentExecution,
    AgentExecutionStatus,
    ReviewExecution,
)
from erboard.review.state import ReviewState


def test_report_builder_collects_agent_results(tmp_path) -> None:
    now = datetime.now(UTC)

    finding = Finding(
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.MEDIUM,
        title="Example finding",
        description="Example description",
        impact="Example impact",
        recommendation="Example recommendation",
        confidence=0.9,
        evidence_ids=["ev-1234567890abcdef"],
    )

    result = AgentResult(
        agent_name="architecture",
        summary="Architecture review completed.",
        findings=[finding],
    )

    execution = ReviewExecution(
        repository_name="example",
        repository_path=str(tmp_path),
        provider="gemini",
        model="test-model",
        started_at=now,
        completed_at=now,
        duration_ms=1000,
        status=AgentExecutionStatus.COMPLETED,
        agents=[
            AgentExecution(
                agent_name="architecture",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=1,
                result=result,
            ),
        ],
        total_findings=1,
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(
        repository=intelligence,
    )
    state.execution = execution

    report = ReviewReportBuilder().build(state)

    assert report.repository_name == "example"
    assert report.provider == "gemini"
    assert report.model == "test-model"
    assert report.total_findings == 1
    assert len(report.results) == 1
    assert report.results[0].agent_name == "architecture"
    assert report.findings_by_severity() == {"medium": 1}
    assert report.findings_by_category() == {"architecture": 1}


def test_report_builder_raises_when_execution_is_missing(tmp_path) -> None:
    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(
        repository=intelligence,
    )

    with pytest.raises(
        ValueError,
        match="Review execution metadata is required to build a report.",
    ):
        ReviewReportBuilder().build(state)
