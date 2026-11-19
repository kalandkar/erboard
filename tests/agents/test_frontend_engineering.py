from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.frontend_engineering import FrontendEngineeringAgent
from erboard.agents.frontend_engineering.prompt import (
    FRONTEND_ENGINEERING_REVIEW_PROMPT,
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

# Alias for compatibility with prompt specification
build_agent_registry = create_default_agent_registry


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


def test_frontend_engineering_agent_identity():
    agent = FrontendEngineeringAgent()

    assert agent.name == "frontend-engineering"
    assert agent.dependencies == ("repository-analyst",)


def test_frontend_engineering_agent_name():
    agent = FrontendEngineeringAgent()
    assert agent.name == "frontend-engineering"


def test_frontend_engineering_agent_depends_on_repository_analyst():
    agent = FrontendEngineeringAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_frontend_engineering_agent_description():
    agent = FrontendEngineeringAgent()
    assert len(agent.description) > 0
    assert "frontend" in agent.description.lower()
    assert agent.group == AgentGroup.FRONTEND_ENGINEERING
    assert "frontend-engineering" in agent.tags
    assert "frontend" in agent.tags
    assert "ui" in agent.tags
    assert "components" in agent.tags


def test_frontend_engineering_agent_allows_only_frontend_engineering():
    agent = FrontendEngineeringAgent()

    assert agent.allowed_categories == {
        FindingCategory.FRONTEND_ENGINEERING,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.FRONTEND_ENGINEERING},
    )


def test_frontend_engineering_agent_is_registered():
    agents = build_agent_registry()

    matches = [agent for agent in agents if agent.name == "frontend-engineering"]

    assert len(matches) == 1


def test_frontend_engineering_prompt_covers_core_frontend_areas():
    prompt = FRONTEND_ENGINEERING_REVIEW_PROMPT

    assert "state management" in prompt.lower()
    assert "accessibility" in prompt.lower()
    assert "data fetching" in prompt.lower()
    assert "rendering" in prompt.lower()
    assert "component behavior" in prompt.lower()


def test_frontend_engineering_prompt_enforces_technology_neutrality():
    prompt = FRONTEND_ENGINEERING_REVIEW_PROMPT

    assert "React" in prompt
    assert "Do not require React" in prompt
    assert "Do not report the absence of a particular frontend tool" in prompt


def test_frontend_engineering_prompt_defines_specialist_boundaries():
    prompt = FRONTEND_ENGINEERING_REVIEW_PROMPT

    assert "Product Engineering reviews product/domain behavior" in prompt
    assert "Performance reviews general/system/backend performance" in prompt
    assert "Security reviews security vulnerabilities" in prompt


def test_frontend_engineering_agent_evidence_policy():
    agent = FrontendEngineeringAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is False
    assert policy.include_ci is False
    assert policy.include_dependencies is False
    assert policy.max_files == 24
    assert policy.max_source_lines == 200
    assert policy.source_context_lines == 12
    assert SourceRole.API in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.CONFIGURATION in policy.source_roles


def test_frontend_engineering_agent_provider_agnostic():
    import erboard.agents.frontend_engineering.agent as fe_module

    source = Path(fe_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_frontend_engineering_agent_run_produces_structured_findings(
    tmp_path: Path,
):
    (tmp_path / "UserProfile.tsx").write_text(
        "export function UserProfile() {\n"
        "    // Missing cleanup on stream subscription\n"
        "    return <div>User Profile</div>;\n"
        "}\n",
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
          "summary": "UserProfile component leaks event subscription on unmount.",
          "findings": [
            {
              "category": "frontend_engineering",
              "severity": "medium",
              "title": "Uncleaned subscription in UserProfile component",
              "description": "Component subscribes to event stream without teardown.",
              "impact": "Causes memory leak and stale callbacks during navigation.",
              "recommendation": "Return a cleanup function from the subscription effect.",
              "confidence": 0.92,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = FrontendEngineeringAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "frontend-engineering"
    assert result.summary == ("UserProfile component leaks event subscription on unmount.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.FRONTEND_ENGINEERING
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
        FindingCategory.ARCHITECTURE,
        FindingCategory.RELIABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
        FindingCategory.DEVOPS,
        FindingCategory.PRODUCTION_READINESS,
        FindingCategory.INFRASTRUCTURE_COST,
        FindingCategory.CACHING,
        FindingCategory.DOCUMENTATION,
        FindingCategory.DEVELOPER_EXPERIENCE,
        FindingCategory.PRODUCT_ENGINEERING,
    ],
)
def test_frontend_engineering_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
):
    agent = FrontendEngineeringAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="frontend-engineering",
        summary="Found non-frontend issue.",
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


def test_frontend_engineering_agent_registry_and_dependency_resolution():
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("frontend-engineering")
    assert isinstance(agent, FrontendEngineeringAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only frontend-engineering resolves to repo_analyst and frontend-engineering
    plan = resolver.resolve(["frontend-engineering"])
    assert [a.name for a in plan] == ["repository-analyst", "frontend-engineering"]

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
    assert "infrastructure-cost" not in agent.dependencies
    assert "documentation" not in agent.dependencies
    assert "developer-experience" not in agent.dependencies
    assert "product-engineering" not in agent.dependencies
