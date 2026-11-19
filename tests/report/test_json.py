import json
from datetime import UTC, datetime

import pytest

from erboard.core.agent import AgentResult
from erboard.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erboard.report import JsonReportRenderer, ReviewReport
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
                finding_count=1,
                result=result,
            ),
        ],
        results=[result],
        total_findings=1,
    )


def test_json_report_is_deterministic(sample_report: ReviewReport) -> None:
    renderer = JsonReportRenderer()

    first = renderer.render(sample_report)
    second = renderer.render(sample_report)

    assert first == second

    payload = json.loads(first)
    assert payload["schema_version"] == "1.0"
    assert payload["provider"] == "gemini"
    assert payload["model"] == "test-model"
    assert payload["repository_name"] == "example"
    assert payload["total_findings"] == 1
    assert payload["status"] == "completed"
