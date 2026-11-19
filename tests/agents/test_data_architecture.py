from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.data_architecture import DataArchitectureAgent
from erboard.agents.defaults import create_default_agent_registry
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.evidence.source_roles import SourceRole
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


def test_data_architecture_agent_metadata() -> None:
    agent = DataArchitectureAgent()

    assert agent.name == "data-architecture"
    assert "data" in agent.description.lower()
    assert agent.group == AgentGroup.DATA_ARCHITECTURE
    assert agent.dependencies == ("repository-analyst",)
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.DATA_ARCHITECTURE},
    )
    assert "persistence" in agent.tags
    assert "schemas" in agent.tags
    assert "consistency" in agent.tags


def test_data_architecture_agent_depends_only_on_repository_analyst() -> None:
    agent = DataArchitectureAgent()

    assert agent.dependencies == ("repository-analyst",)


def test_data_architecture_agent_allows_only_data_architecture_findings() -> None:
    agent = DataArchitectureAgent()

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.DATA_ARCHITECTURE},
    )


def test_data_architecture_agent_evidence_policy() -> None:
    agent = DataArchitectureAgent()

    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is False
    assert policy.include_dependencies is False
    assert policy.include_ci is False
    assert policy.max_files == 16
    assert policy.max_source_lines == 180
    assert policy.source_context_lines == 12
    assert SourceRole.DATA in policy.source_roles


def test_data_architecture_agent_provider_agnostic() -> None:
    import erboard.agents.data_architecture.agent as data_module

    source = Path(data_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_data_architecture_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "models.py").write_text(
        "class Order:\n    id: int\n    customer_id: int\n",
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
          "summary": "Identified missing transactional boundary across multiple state updates.",
          "findings": [
            {
              "category": "data-architecture",
              "severity": "high",
              "title": "Split source of truth without atomic boundary",
              "description": "Mutations span repositories without transactional isolation.",
              "impact": "Partial write failures create inconsistent domain state.",
              "recommendation": "Introduce a transactional unit-of-work or sagas for consistency.",
              "confidence": 0.88,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = DataArchitectureAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "data-architecture"
    assert (
        result.summary == "Identified missing transactional boundary across multiple state updates."
    )
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.DATA_ARCHITECTURE
    assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]

    validator = FindingValidator()
    validator.validate(
        result,
        allowed_categories=agent.allowed_finding_categories,
        allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
    )


def test_data_architecture_agent_rejects_disallowed_finding_category() -> None:
    agent = DataArchitectureAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="data-architecture",
        summary="Found performance issue.",
        findings=[
            Finding(
                category=FindingCategory.PERFORMANCE,
                severity=FindingSeverity.MEDIUM,
                title="Inefficient query loop",
                description="N+1 query problem.",
                impact="Higher latency.",
                recommendation="Use eager loading.",
                confidence=0.8,
                evidence_ids=["ev-7c9d2f4a8b31e612"],
            ),
        ],
    )

    with pytest.raises(
        FindingValidationError,
        match="not allowed for this agent",
    ):
        validator.validate(
            invalid_result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )


def test_data_architecture_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("data-architecture")
    assert isinstance(agent, DataArchitectureAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only data-architecture resolves to repo_analyst and data-architecture
    plan = resolver.resolve(["data-architecture"])
    assert [a.name for a in plan] == ["repository-analyst", "data-architecture"]

    # Architecture, Performance, Reliability, and Data Architecture are independent siblings
    assert agent.dependencies == ("repository-analyst",)
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "architecture" not in agent.dependencies
