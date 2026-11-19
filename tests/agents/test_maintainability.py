from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.maintainability import MaintainabilityAgent
from erboard.agents.maintainability.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.llm.mock import MockLLMProvider
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.state import ReviewState


def _create_context(
    tmp_path: Path,
    state: ReviewState,
) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


def test_maintainability_agent_name() -> None:
    agent = MaintainabilityAgent()

    assert agent.name == "maintainability"


def test_maintainability_agent_description() -> None:
    agent = MaintainabilityAgent()

    assert agent.description
    assert "coupling" in agent.description.lower()
    assert "cohesion" in agent.description.lower()


def test_maintainability_agent_group() -> None:
    agent = MaintainabilityAgent()

    assert agent.group == AgentGroup.QUALITY


def test_maintainability_agent_depends_only_on_repository_analyst() -> None:
    agent = MaintainabilityAgent()

    assert agent.dependencies == ("repository-analyst",)


def test_maintainability_agent_allows_only_maintainability_findings() -> None:
    agent = MaintainabilityAgent()

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.MAINTAINABILITY},
    )
    assert agent.allowed_categories == agent.allowed_finding_categories


def test_maintainability_agent_provider_agnostic() -> None:
    agent = MaintainabilityAgent(MockLLMProvider())

    assert agent.llm is not None


def test_maintainability_agent_evidence_policy() -> None:
    policy = MaintainabilityAgent().evidence_policy

    assert policy.include_dependencies is False
    assert policy.include_infrastructure is False
    assert policy.include_ci is False
    assert policy.include_documentation is True
    assert policy.include_tests is True
    assert policy.include_configuration is True


def test_maintainability_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("maintainability")

    assert isinstance(agent, MaintainabilityAgent)

    resolver = AgentDependencyResolver(registry.all())
    plan = resolver.resolve(["maintainability"])

    assert [item.name for item in plan] == [
        "repository-analyst",
        "maintainability",
    ]


def test_maintainability_agent_is_registered() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    assert "maintainability" in registry.names()


def test_maintainability_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text(
        "def calculate(value):\n    if value:\n        return value + 1\n    return 0\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)

    agent = MaintainabilityAgent(MockLLMProvider())
    context = _create_context(tmp_path, state)

    result = agent.run(context)

    assert isinstance(result, AgentResult)
    assert result.agent_name == "maintainability"


@pytest.mark.parametrize(
    "disallowed_category",
    [
        FindingCategory.CODE_QUALITY,
        FindingCategory.ARCHITECTURE,
        FindingCategory.PERFORMANCE,
        FindingCategory.RELIABILITY,
        FindingCategory.SCALABILITY,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
    ],
)
def test_maintainability_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = MaintainabilityAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="maintainability",
        summary="Found non-maintainability issue.",
        findings=[
            Finding(
                category=disallowed_category,
                severity=FindingSeverity.MEDIUM,
                title="Generic issue",
                description="Issue description.",
                impact="Issue impact.",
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


def test_maintainability_prompt_covers_domain() -> None:
    prompt = SYSTEM_PROMPT.lower()

    assert "coupling" in prompt
    assert "cohesion" in prompt
    assert "change amplification" in prompt
    assert "hidden dependencies" in prompt
    assert "technical debt" in prompt


def test_maintainability_prompt_preserves_code_quality_boundary() -> None:
    prompt = SYSTEM_PROMPT.lower()

    assert "code quality" in prompt
    assert "readability" in prompt
    assert "local complexity" in prompt


def test_maintainability_prompt_requires_evidence() -> None:
    combined = f"{SYSTEM_PROMPT}\n{USER_INSTRUCTIONS}".lower()

    assert "concrete evidence" in combined
    assert "do not invent" in combined
    assert "evidence ids" in combined
