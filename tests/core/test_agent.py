from erboard.core.agent import AgentResult
from erboard.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erboard.llm.structured import parse_structured_output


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
        evidence_ids=["ev-7c9d2f4a8b31e612"],
    )
    result = AgentResult(
        agent_name="architecture",
        summary="Architecture review completed.",
        findings=[finding],
    )

    assert len(result.findings) == 1
    assert result.findings[0].severity == FindingSeverity.MEDIUM


def test_parses_agent_result_with_findings() -> None:
    response = """
    {
      "summary": "Architecture review completed.",
      "findings": [
        {
          "category": "architecture",
          "severity": "high",
          "title": "Mixed responsibilities",
          "description": "The API layer contains persistence logic.",
          "impact": "Changes become harder to isolate and test.",
          "recommendation": "Move persistence operations behind a repository layer.",
          "confidence": 0.91,
          "evidence_ids": ["ev-7c9d2f4a8b31e612"]
        }
      ]
    }
    """

    result = parse_structured_output(
        response,
        AgentResult,
    )

    assert result.agent_name == ""
    assert result.summary == "Architecture review completed."
    assert len(result.findings) == 1

    finding = result.findings[0]

    assert finding.category == FindingCategory.ARCHITECTURE
    assert finding.severity == FindingSeverity.HIGH
    assert finding.confidence == 0.91
    assert finding.evidence_ids == ["ev-7c9d2f4a8b31e612"]


def test_agent_result_excludes_internal_data_from_json_schema() -> None:
    schema = AgentResult.model_json_schema()

    assert "data" not in schema["properties"]
