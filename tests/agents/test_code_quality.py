from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.code_quality import CodeQualityAgent
from erboard.agents.code_quality.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erboard.agents.defaults import create_default_agent_registry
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


def test_code_quality_agent_name() -> None:
    agent = CodeQualityAgent()

    assert agent.name == "code-quality"


def test_code_quality_agent_description() -> None:
    agent = CodeQualityAgent()

    assert agent.description
    assert "complexity" in agent.description.lower()
    assert "duplication" in agent.description.lower()


def test_code_quality_agent_group() -> None:
    agent = CodeQualityAgent()

    assert agent.group == AgentGroup.QUALITY


def test_code_quality_agent_depends_only_on_repository_analyst() -> None:
    agent = CodeQualityAgent()

    assert agent.dependencies == ("repository-analyst",)


def test_code_quality_agent_allows_only_code_quality_findings() -> None:
    agent = CodeQualityAgent()

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.CODE_QUALITY},
    )
    assert agent.allowed_categories == agent.allowed_finding_categories


def test_code_quality_agent_provider_agnostic() -> None:
    agent = CodeQualityAgent(MockLLMProvider())

    assert agent.llm is not None


def test_code_quality_agent_evidence_policy() -> None:
    agent = CodeQualityAgent()

    policy = agent.evidence_policy

    assert policy.include_dependencies is False
    assert policy.include_infrastructure is False
    assert policy.include_ci is False
    assert policy.include_tests is True
    assert policy.include_configuration is False


def test_code_quality_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("code-quality")

    assert isinstance(agent, CodeQualityAgent)

    resolver = AgentDependencyResolver(registry.all())
    plan = resolver.resolve(["code-quality"])

    assert [item.name for item in plan] == [
        "repository-analyst",
        "code-quality",
    ]


def test_code_quality_agent_is_registered() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    assert "code-quality" in registry.names()


def test_code_quality_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text(
        "def calculate(value):\n    if value:\n        return value + 1\n    return 0\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)

    agent = CodeQualityAgent(MockLLMProvider())
    context = _create_context(tmp_path, state)

    result = agent.run(context)

    assert isinstance(result, AgentResult)
    assert result.agent_name == "code-quality"


@pytest.mark.parametrize(
    "disallowed_category",
    [
        FindingCategory.ARCHITECTURE,
        FindingCategory.MAINTAINABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.RELIABILITY,
        FindingCategory.SCALABILITY,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
    ],
)
def test_code_quality_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = CodeQualityAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="code-quality",
        summary="Found non-code-quality issue.",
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


def test_code_quality_prompt_covers_local_quality_concerns() -> None:
    prompt = SYSTEM_PROMPT.lower()

    assert "readability" in prompt
    assert "complexity" in prompt
    assert "duplication" in prompt
    assert "naming" in prompt
    assert "code smells" in prompt


def test_code_quality_prompt_preserves_domain_boundaries() -> None:
    prompt = SYSTEM_PROMPT.lower()

    assert "architecture" in prompt
    assert "maintainability" in prompt
    assert "performance" in prompt
    assert "security" in prompt
    assert "testing" in prompt


def test_code_quality_prompt_requires_evidence() -> None:
    combined = f"{SYSTEM_PROMPT}\n{USER_INSTRUCTIONS}".lower()

    assert "concrete evidence" in combined
    assert "do not invent" in combined
    assert "evidence ids" in combined
