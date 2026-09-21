from erb.core.agent import AgentResult
from erb.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)


def test_agent_result_supports_agent_specific_data() -> None:
    result = AgentResult(
        agent_name="example-agent",
        summary="Example analysis.",
        data={
            "custom_metric": 42,
            "architecture": "modular",
        },
    )

    assert result.score is None
    assert result.data["custom_metric"] == 42
    assert result.data["architecture"] == "modular"


def test_agent_result_defaults_to_no_findings() -> None:
    result = AgentResult(
        agent_name="repository-analyst",
        summary="Repository analyzed.",
    )

    assert result.findings == []


def test_agent_result_can_contain_findings() -> None:
    finding = Finding(
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.MEDIUM,
        title="Example finding",
        description="Example description",
        impact="Example impact",
        recommendation="Example recommendation",
        confidence=0.8,
    )
    result = AgentResult(
        agent_name="architecture",
        summary="Architecture review completed.",
        findings=[finding],
    )

    assert len(result.findings) == 1
    assert result.findings[0].severity == FindingSeverity.MEDIUM
