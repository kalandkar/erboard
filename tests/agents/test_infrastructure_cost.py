from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.infrastructure_cost import InfrastructureCostAgent
from erboard.agents.infrastructure_cost.prompt import (
    INFRASTRUCTURE_COST_REVIEW_PROMPT,
)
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


def test_infrastructure_cost_agent_identity() -> None:
    agent = InfrastructureCostAgent()

    assert agent.name == "infrastructure-cost"
    assert agent.dependencies == ("repository-analyst",)


def test_infrastructure_cost_agent_name() -> None:
    agent = InfrastructureCostAgent()
    assert agent.name == "infrastructure-cost"


def test_infrastructure_cost_agent_depends_on_repository_analyst() -> None:
    agent = InfrastructureCostAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_infrastructure_cost_agent_description() -> None:
    agent = InfrastructureCostAgent()
    assert len(agent.description) > 0
    assert "infrastructure" in agent.description.lower()
    assert agent.group == AgentGroup.INFRASTRUCTURE_COST
    assert "infrastructure-cost" in agent.tags
    assert "scaling" in agent.tags
    assert "resources" in agent.tags
    assert "cost" in agent.tags


def test_infrastructure_cost_agent_allows_only_infrastructure_cost() -> None:
    agent = InfrastructureCostAgent()
    assert agent.allowed_categories == {
        FindingCategory.INFRASTRUCTURE_COST,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.INFRASTRUCTURE_COST},
    )


def test_infrastructure_cost_agent_is_registered() -> None:
    registry = create_default_agent_registry()
    matches = [agent for agent in registry.all() if agent.name == "infrastructure-cost"]
    assert len(matches) == 1


def test_infrastructure_cost_prompt_focuses_on_infrastructure() -> None:
    prompt = INFRASTRUCTURE_COST_REVIEW_PROMPT

    assert "Infrastructure architecture" in prompt
    assert "Resource sizing" in prompt
    assert "Scaling architecture" in prompt
    assert "Cost risks" in prompt


def test_infrastructure_cost_prompt_rejects_guessed_costs() -> None:
    prompt = INFRASTRUCTURE_COST_REVIEW_PROMPT

    assert "guessed cloud pricing" in prompt
    assert "guessed workload size" in prompt
    assert "guessed infrastructure usage" in prompt


def test_infrastructure_cost_agent_evidence_policy() -> None:
    agent = InfrastructureCostAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is True
    assert policy.include_ci is True
    assert policy.include_dependencies is False
    assert policy.max_files == 24
    assert policy.max_source_lines == 200
    assert policy.source_context_lines == 12
    assert SourceRole.CONFIGURATION in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.API in policy.source_roles


def test_infrastructure_cost_agent_provider_agnostic() -> None:
    import erboard.agents.infrastructure_cost.agent as ic_module

    source = Path(ic_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_infrastructure_cost_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "compose.yml").write_text(
        "services:\n"
        "  db1:\n"
        "    image: postgres:16\n"
        "  db2:\n"
        "    image: postgres:16\n"
        "  app:\n"
        "    image: myapp\n",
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
          "summary": "Duplicate PostgreSQL instances provisioned for single service.",
          "findings": [
            {
              "category": "infrastructure_cost",
              "severity": "medium",
              "title": "Redundant always-on database instances provisioned",
              "description": "Compose topology defines two separate Postgres instances.",
              "impact": "Double resource allocation and idle infrastructure consumption.",
              "recommendation": "Consolidate into single instance with multiple databases.",
              "confidence": 0.90,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = InfrastructureCostAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "infrastructure-cost"
    assert result.summary == ("Duplicate PostgreSQL instances provisioned for single service.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.INFRASTRUCTURE_COST
    assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]

    validator = FindingValidator()
    validator.validate(
        result,
        allowed_categories=agent.allowed_finding_categories,
        allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
    )


@pytest.mark.parametrize(
    "disallowed_category",
    [
        FindingCategory.RELIABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.ARCHITECTURE,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
        FindingCategory.DEVOPS,
        FindingCategory.PRODUCTION_READINESS,
        FindingCategory.CACHING,
    ],
)
def test_infrastructure_cost_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = InfrastructureCostAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="infrastructure-cost",
        summary="Found non-infrastructure issue.",
        findings=[
            Finding(
                category=disallowed_category,
                severity=FindingSeverity.MEDIUM,
                title="Generic issue",
                description="Issue description.",
                impact="Impact description.",
                recommendation="Fix recommendation.",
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


def test_infrastructure_cost_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("infrastructure-cost")
    assert isinstance(agent, InfrastructureCostAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only infrastructure-cost resolves to repo_analyst and infrastructure-cost
    plan = resolver.resolve(["infrastructure-cost"])
    assert [a.name for a in plan] == ["repository-analyst", "infrastructure-cost"]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "security" not in agent.dependencies
    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "caching" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
    assert "dependency-security" not in agent.dependencies
    assert "testing" not in agent.dependencies
    assert "observability" not in agent.dependencies
    assert "devops" not in agent.dependencies
    assert "production-readiness" not in agent.dependencies
