from datetime import UTC, datetime

import pytest

from erboard.core.agent import AgentResult
from erboard.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erboard.report import ReviewReport, TextReportRenderer
from erboard.review.execution import (
    AgentExecution,
    AgentExecutionStatus,
)


@pytest.fixture
def sample_report() -> ReviewReport:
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
    return ReviewReport(
        repository_name="example",
        repository_path="/tmp/example",
        provider="gemini",
        model="test-model",
        started_at=now,
        completed_at=now,
        duration_ms=1000.0,
        status=AgentExecutionStatus.COMPLETED,
        agents=[
            AgentExecution(
                agent_name="architecture",
                status=AgentExecutionStatus.COMPLETED,
                duration_ms=500.0,
                finding_count=1,
                result=result,
            ),
            AgentExecution(
                agent_name="security",
                status=AgentExecutionStatus.SKIPPED,
                duration_ms=None,
                finding_count=0,
            ),
        ],
        results=[result],
        total_findings=1,
    )


def test_text_report_contains_execution_summary(sample_report: ReviewReport) -> None:
    rendered = TextReportRenderer().render(sample_report)

    assert "Repository: example" in rendered
    assert "Provider: gemini" in rendered
    assert "Model: test-model" in rendered
    assert "Status: completed" in rendered
    assert "Duration: 1.00s" in rendered
    assert "Agents" in rendered
    assert "- architecture: completed (0.50s) [1 findings]" in rendered
    assert "- security: skipped (-) [0 findings]" in rendered
    assert "Total findings: 1" in rendered
    assert "Findings by severity" in rendered
    assert "- medium: 1" in rendered
