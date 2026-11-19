from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.reliability import ReliabilityAgent
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.llm.mock import MockLLMProvider
from erboard.llm.models import LLMRequest
from erboard.llm.service import LLMService
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.state import ReviewState


class RecordingMockLLMProvider(MockLLMProvider):
    last_request: LLMRequest | None = None

    def generate(self, request: LLMRequest):
        self.last_request = request
        return super().generate(request)


def _create_context(tmp_path: Path, state: ReviewState) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


def test_reliability_agent_metadata() -> None:
    agent = ReliabilityAgent()

    assert agent.name == "reliability"
    assert "reliability" in agent.description.lower()
    assert agent.group == AgentGroup.RELIABILITY
    assert agent.dependencies == ("repository-analyst",)
    assert agent.allowed_finding_categories == frozenset({FindingCategory.RELIABILITY})
    assert "timeouts" in agent.tags
    assert "retries" in agent.tags
    assert "failures" in agent.tags
    assert "resilience" in agent.tags


def test_reliability_agent_depends_only_on_repository_analyst() -> None:
    agent = ReliabilityAgent()

    assert agent.dependencies == ("repository-analyst",)


def test_reliability_agent_allows_only_reliability_findings() -> None:
    agent = ReliabilityAgent()

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.RELIABILITY},
    )


def test_reliability_agent_has_reliability_evidence_policy() -> None:
    agent = ReliabilityAgent()

    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is True
    assert policy.include_dependencies is False
    assert policy.include_ci is False
    assert policy.max_files == 16
    assert policy.max_source_lines == 180
    assert policy.source_context_lines == 12


def test_reliability_agent_provider_agnostic() -> None:
    import erboard.agents.reliability.agent as rel_module

    source = Path(rel_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_reliability_agent_run_produces_structured_findings(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "client.py").write_text(
        "import requests\n\ndef fetch():\n    return requests.get('https://api.example.com')\n",
        encoding="utf-8",
    )

    state = ReviewState(
        repository=RepositoryAnalyzer(tmp_path).analyze(),
    )
    state.add_result(
        AgentResult(
            agent_name="repository-analyst",
            summary="Repository baseline.",
        )
    )

    provider = RecordingMockLLMProvider(
        """
        {
          "summary": "Identified missing outbound request timeouts.",
          "findings": [
            {
              "category": "reliability",
              "severity": "high",
              "title": "Unbounded outbound request timeout",
              "description": "Outbound HTTP request has no timeout set.",
              "impact": "A stalled upstream dependency can exhaust worker threads indefinitely.",
              "recommendation": "Configure explicit connect and read timeouts.",
              "confidence": 0.9,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = ReliabilityAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "reliability"
    assert result.summary == "Identified missing outbound request timeouts."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.RELIABILITY
    assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]

    validator = FindingValidator()
    validator.validate(
        result,
        allowed_categories=agent.allowed_finding_categories,
        allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
    )


def test_reliability_agent_rejects_disallowed_finding_category() -> None:
    agent = ReliabilityAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="reliability",
        summary="Found performance issue.",
        findings=[
            Finding(
                category=FindingCategory.PERFORMANCE,
                severity=FindingSeverity.MEDIUM,
                title="Inefficient compute loop",
                description="Repeated allocation.",
                impact="Higher latency.",
                recommendation="Use generator.",
                confidence=0.8,
                evidence_ids=["ev-7c9d2f4a8b31e612"],
            ),
        ],
    )

    with pytest.raises(FindingValidationError, match="not allowed for this agent"):
        validator.validate(
            invalid_result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )


def test_reliability_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("reliability")
    assert isinstance(agent, ReliabilityAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only reliability should resolve to repo_analyst and reliability
    plan = resolver.resolve(["reliability"])
    assert [a.name for a in plan] == ["repository-analyst", "reliability"]

    # Architecture, Performance, and Reliability are independent sibling specialists
    assert agent.dependencies == ("repository-analyst",)
    assert "performance" not in agent.dependencies
    assert "architecture" not in agent.dependencies
