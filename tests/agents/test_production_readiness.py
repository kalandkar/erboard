from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.production_readiness import ProductionReadinessAgent
from erboard.agents.production_readiness.prompt import (
    PRODUCTION_READINESS_REVIEW_PROMPT,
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


def test_production_readiness_agent_identity() -> None:
    agent = ProductionReadinessAgent()

    assert agent.name == "production-readiness"
    assert agent.dependencies == ("repository-analyst",)


def test_production_readiness_agent_name() -> None:
    agent = ProductionReadinessAgent()
    assert agent.name == "production-readiness"


def test_production_readiness_agent_depends_on_repository_analyst() -> None:
    agent = ProductionReadinessAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_production_readiness_agent_description() -> None:
    agent = ProductionReadinessAgent()
    assert len(agent.description) > 0
    assert "production" in agent.description.lower()
    assert agent.group == AgentGroup.PRODUCTION_READINESS
    assert "production-readiness" in agent.tags
    assert "configuration" in agent.tags
    assert "safeguards" in agent.tags
    assert "recovery" in agent.tags


def test_production_readiness_agent_allows_only_production_readiness() -> None:
    agent = ProductionReadinessAgent()
    assert agent.allowed_categories == {
        FindingCategory.PRODUCTION_READINESS,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.PRODUCTION_READINESS},
    )


def test_production_readiness_agent_is_registered() -> None:
    registry = create_default_agent_registry()
    matches = [agent for agent in registry.all() if agent.name == "production-readiness"]
    assert len(matches) == 1


def test_production_readiness_prompt_focuses_on_production_operation() -> None:
    prompt = PRODUCTION_READINESS_REVIEW_PROMPT

    assert "production configuration" in prompt
    assert "startup and shutdown" in prompt
    assert "migration" in prompt
    assert "recovery" in prompt


def test_production_readiness_prompt_avoids_tool_specific_requirements() -> None:
    prompt = PRODUCTION_READINESS_REVIEW_PROMPT

    assert "Do NOT assume that Kubernetes" in prompt
    assert "Do NOT report a finding merely because" in prompt


def test_production_readiness_agent_evidence_policy() -> None:
    agent = ProductionReadinessAgent()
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


def test_production_readiness_agent_provider_agnostic() -> None:
    import erboard.agents.production_readiness.agent as pr_module

    source = Path(pr_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_production_readiness_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.py").write_text(
        "DEBUG = True\nDATABASE_URL = 'sqlite:///prod.db'\n",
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
          "summary": "Hardcoded debug mode and SQLite database configured for production.",
          "findings": [
            {
              "category": "production_readiness",
              "severity": "critical",
              "title": "Debug mode enabled by default in production configuration",
              "description": "Application settings enable DEBUG mode unconditionally.",
              "impact": "Exposes stack traces, sensitive configuration, and internal state.",
              "recommendation": "Disable DEBUG by default and require environment flag.",
              "confidence": 0.95,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = ProductionReadinessAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "production-readiness"
    assert result.summary == ("Hardcoded debug mode and SQLite database configured for production.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.PRODUCTION_READINESS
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
        FindingCategory.CACHING,
    ],
)
def test_production_readiness_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = ProductionReadinessAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="production-readiness",
        summary="Found non-production-readiness issue.",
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


def test_production_readiness_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("production-readiness")
    assert isinstance(agent, ProductionReadinessAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only production-readiness resolves to repo_analyst and production-readiness
    plan = resolver.resolve(["production-readiness"])
    assert [a.name for a in plan] == ["repository-analyst", "production-readiness"]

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
