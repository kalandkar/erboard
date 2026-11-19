from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.developer_experience import DeveloperExperienceAgent
from erboard.agents.developer_experience.prompt import (
    DEVELOPER_EXPERIENCE_REVIEW_PROMPT,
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


def test_developer_experience_agent_identity():
    agent = DeveloperExperienceAgent()

    assert agent.name == "developer-experience"
    assert agent.dependencies == ("repository-analyst",)


def test_developer_experience_agent_name():
    agent = DeveloperExperienceAgent()
    assert agent.name == "developer-experience"


def test_developer_experience_agent_depends_on_repository_analyst():
    agent = DeveloperExperienceAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_developer_experience_agent_description():
    agent = DeveloperExperienceAgent()
    assert len(agent.description) > 0
    assert "developer" in agent.description.lower() or "onboarding" in agent.description.lower()
    assert agent.group == AgentGroup.DEVELOPER_EXPERIENCE
    assert "developer-experience" in agent.tags
    assert "dx" in agent.tags
    assert "onboarding" in agent.tags
    assert "workflows" in agent.tags


def test_developer_experience_agent_allows_only_developer_experience():
    agent = DeveloperExperienceAgent()

    assert agent.allowed_categories == {
        FindingCategory.DEVELOPER_EXPERIENCE,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.DEVELOPER_EXPERIENCE},
    )


def test_developer_experience_agent_is_registered():
    agents = build_agent_registry()

    matches = [agent for agent in agents if agent.name == "developer-experience"]

    assert len(matches) == 1


def test_developer_experience_prompt_covers_core_areas():
    prompt = DEVELOPER_EXPERIENCE_REVIEW_PROMPT

    assert "Repository onboarding" in prompt
    assert "Development workflow" in prompt
    assert "Debugging and troubleshooting" in prompt
    assert "Developer automation" in prompt
    assert "Feedback loop" in prompt


def test_developer_experience_prompt_avoids_tool_specific_requirements():
    prompt = DEVELOPER_EXPERIENCE_REVIEW_PROMPT

    assert "Do NOT report a finding merely because" in prompt
    assert "IDE" in prompt
    assert "Make" in prompt
    assert "specific development tool" in prompt


def test_developer_experience_prompt_distinguishes_documentation():
    prompt = DEVELOPER_EXPERIENCE_REVIEW_PROMPT

    assert "Documentation problems belong to Documentation" in prompt
    assert "developer workflow friction" in prompt


def test_developer_experience_agent_evidence_policy():
    agent = DeveloperExperienceAgent()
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


def test_developer_experience_agent_provider_agnostic():
    import erboard.agents.developer_experience.agent as dx_module

    source = Path(dx_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_developer_experience_agent_run_produces_structured_findings(
    tmp_path: Path,
):
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'demo'\nversion = '0.1.0'\n",
        encoding="utf-8",
    )
    (tmp_path / "run_tests.sh").write_text(
        "#!/usr/bin/env bash\necho 'running tests'\n",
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
          "summary": "Development workflow requires repetitive manual steps.",
          "findings": [
            {
              "category": "developer_experience",
              "severity": "medium",
              "title": "Duplicated development commands create workflow friction",
              "description": "Five documented commands require manual configuration.",
              "impact": "Engineers experience onboarding delay and command divergence.",
              "recommendation": "Consolidate development scripts into unified workflow.",
              "confidence": 0.92,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = DeveloperExperienceAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "developer-experience"
    assert result.summary == "Development workflow requires repetitive manual steps."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.DEVELOPER_EXPERIENCE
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
        FindingCategory.INFRASTRUCTURE_COST,
        FindingCategory.CACHING,
        FindingCategory.DOCUMENTATION,
    ],
)
def test_developer_experience_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
):
    agent = DeveloperExperienceAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="developer-experience",
        summary="Found non-dx issue.",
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


def test_developer_experience_agent_registry_and_dependency_resolution():
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("developer-experience")
    assert isinstance(agent, DeveloperExperienceAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only developer-experience resolves to repo_analyst and developer-experience
    plan = resolver.resolve(["developer-experience"])
    assert [a.name for a in plan] == ["repository-analyst", "developer-experience"]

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
