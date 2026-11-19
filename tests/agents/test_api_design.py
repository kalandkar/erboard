from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.api_design import ApiDesignAgent
from erboard.agents.api_design.prompt import (
    API_DESIGN_REVIEW_PROMPT,
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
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


def test_api_design_agent_metadata() -> None:
    agent = ApiDesignAgent()

    assert agent.name == "api-design"
    assert agent.group == AgentGroup.ARCHITECTURE
    assert agent.group.value == "architecture"
    assert agent.dependencies == ("repository-analyst",)

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.API},
    )
    assert agent.allowed_categories == agent.allowed_finding_categories

    assert {
        "api",
        "api-design",
        "rest",
        "graphql",
        "http",
        "contracts",
        "versioning",
        "pagination",
        "idempotency",
    }.issubset(agent.tags)


def test_api_design_agent_evidence_policy() -> None:
    agent = ApiDesignAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_tests is True
    assert policy.include_configuration is True

    assert policy.include_dependencies is False
    assert policy.include_infrastructure is False
    assert policy.include_ci is False

    assert policy.max_files == 24
    assert policy.max_source_lines == 220
    assert policy.source_context_lines == 14

    assert SourceRole.API in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.CONFIGURATION in policy.source_roles
    assert SourceRole.GENERIC in policy.source_roles


def test_api_design_agent_provider_agnostic() -> None:
    import erboard.agents.api_design.agent as api_module

    source = Path(api_module.__file__).read_text(
        encoding="utf-8",
    )

    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_api_design_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(
        MockLLMProvider(),
    )

    agent = registry.get("api-design")

    assert isinstance(agent, ApiDesignAgent)

    resolver = AgentDependencyResolver(
        registry.all(),
    )

    plan = resolver.resolve(["api-design"])

    assert [item.name for item in plan] == [
        "repository-analyst",
        "api-design",
    ]

    assert agent.dependencies == ("repository-analyst",)
    assert "api-design" in registry.names()


def test_api_design_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI\n\n"
        "app = FastAPI()\n\n\n"
        '@app.get("/users")\n'
        "def get_users():\n"
        '    return {"users": []}\n',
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

    mock_payload = (
        '{"summary": "The API exposes an inconsistent collection contract.", '
        '"findings": [{'
        '"category": "api", '
        '"severity": "medium", '
        '"title": "Inconsistent collection response contract", '
        '"description": '
        '"Equivalent collection endpoints return incompatible response shapes.", '
        '"impact": "API consumers must implement endpoint-specific parsing logic.", '
        '"recommendation": '
        '"Standardize the collection response contract across equivalent endpoints.", '
        '"confidence": 0.92, '
        '"evidence_ids": ["ev-7c9d2f4a8b31e612"]'
        "}]}"
    )
    provider = RecordingMockLLMProvider(mock_payload)
    agent = ApiDesignAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "api-design"
    assert result.summary == "The API exposes an inconsistent collection contract."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.API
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
        FindingCategory.SECURITY,
        FindingCategory.ARCHITECTURE,
        FindingCategory.PERFORMANCE,
        FindingCategory.RELIABILITY,
        FindingCategory.TESTING,
        FindingCategory.CODE_QUALITY,
        FindingCategory.MAINTAINABILITY,
    ],
)
def test_api_design_agent_rejects_disallowed_finding_category(
    disallowed_category: FindingCategory,
) -> None:
    agent = ApiDesignAgent()

    invalid_result = AgentResult(
        agent_name="api-design",
        summary="Found a non-API issue.",
        findings=[
            Finding(
                category=disallowed_category,
                severity=FindingSeverity.HIGH,
                title="Generic issue",
                description="Issue description.",
                impact="Issue impact.",
                recommendation="Fix issue.",
                confidence=0.95,
                evidence_ids=["ev-7c9d2f4a8b31e612"],
            ),
        ],
    )

    validator = FindingValidator()

    with pytest.raises(
        FindingValidationError,
        match="not allowed for this agent",
    ):
        validator.validate(
            invalid_result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )


def test_api_design_prompt_covers_domain() -> None:
    prompt = API_DESIGN_REVIEW_PROMPT.lower()

    assert "resource and endpoint design" in prompt
    assert "request and response contracts" in prompt
    assert "http semantics" in prompt
    assert "validation and error contracts" in prompt
    assert "pagination" in prompt
    assert "idempotency" in prompt
    assert "versioning" in prompt


def test_api_design_prompt_requires_evidence() -> None:
    combined = f"{SYSTEM_PROMPT}\n{USER_INSTRUCTIONS}".lower()

    assert "concrete repository evidence" in combined
    assert "do not invent" in combined
    assert "evidence" in combined
