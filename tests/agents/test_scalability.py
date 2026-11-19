from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.scalability import ScalabilityAgent
from erboard.agents.scalability.prompt import (
    SCALABILITY_REVIEW_PROMPT,
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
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


def test_scalability_agent_metadata() -> None:
    agent = ScalabilityAgent()

    assert agent.name == "scalability"
    assert agent.group == AgentGroup.PERFORMANCE
    assert agent.dependencies == ("repository-analyst",)

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.SCALABILITY},
    )
    assert agent.allowed_categories == agent.allowed_finding_categories

    assert {
        "scalability",
        "horizontal-scaling",
        "vertical-scaling",
        "workload-distribution",
        "concurrency",
        "capacity",
        "partitioning",
        "data-growth",
        "worker-scaling",
    }.issubset(agent.tags)


def test_scalability_agent_evidence_policy() -> None:
    agent = ScalabilityAgent()
    policy = agent.evidence_policy

    assert policy.include_infrastructure is True
    assert policy.include_documentation is True
    assert policy.include_tests is True
    assert policy.include_configuration is True

    assert policy.include_dependencies is False
    assert policy.include_ci is False

    assert policy.max_files == 28
    assert policy.max_source_lines == 260
    assert policy.source_context_lines == 16

    assert SourceRole.API in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.CONFIGURATION in policy.source_roles
    assert SourceRole.INFRASTRUCTURE in policy.source_roles
    assert SourceRole.GENERIC in policy.source_roles


def test_scalability_agent_provider_agnostic() -> None:
    import erboard.agents.scalability.agent as scalability_module

    source = Path(scalability_module.__file__).read_text(
        encoding="utf-8",
    )

    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_scalability_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(
        MockLLMProvider(),
    )

    agent = registry.get("scalability")

    assert isinstance(agent, ScalabilityAgent)

    resolver = AgentDependencyResolver(
        registry.all(),
    )

    plan = resolver.resolve(["scalability"])

    assert [item.name for item in plan] == [
        "repository-analyst",
        "scalability",
    ]

    assert agent.dependencies == ("repository-analyst",)

    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "distributed-systems" not in agent.dependencies
    assert "event-driven-systems" not in agent.dependencies
    assert "scalability" in registry.names()


def test_scalability_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text(
        "sessions = {}\n\n"
        "def handle_request(session_id, data):\n"
        "    sessions[session_id] = data\n"
        "    return len(sessions)\n",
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
        '{"summary": "Application state is stored in-process while '
        'multiple application instances are expected.", '
        '"findings": [{'
        '"category": "scalability", '
        '"severity": "high", '
        '"title": "In-process state prevents independent application scaling", '
        '"description": "The application stores request-relevant shared state '
        "in process memory, so replicas cannot independently serve requests "
        'without relying on the same state.", '
        '"impact": "Adding application instances can produce inconsistent behavior '
        "and prevents the application tier from scaling horizontally without "
        'preserving instance affinity.", '
        '"recommendation": "Move shared request state to an externally shared '
        "state store or otherwise make the application state independent of a "
        'specific process.", '
        '"confidence": 0.94, '
        '"evidence_ids": ["ev-7c9d2f4a8b31e612"]'
        "}]}"
    )
    provider = RecordingMockLLMProvider(mock_payload)
    agent = ScalabilityAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "scalability"
    assert "in-process" in result.summary
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.SCALABILITY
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
        FindingCategory.PERFORMANCE,
        FindingCategory.RELIABILITY,
        FindingCategory.MAINTAINABILITY,
        FindingCategory.SECURITY,
        FindingCategory.CACHING,
        FindingCategory.DATA_ARCHITECTURE,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
        FindingCategory.DEVOPS,
        FindingCategory.PRODUCTION_READINESS,
        FindingCategory.INFRASTRUCTURE_COST,
        FindingCategory.DOCUMENTATION,
        FindingCategory.DEVELOPER_EXPERIENCE,
        FindingCategory.PRODUCT_ENGINEERING,
        FindingCategory.FRONTEND_ENGINEERING,
        FindingCategory.AI_LLM_ENGINEERING,
        FindingCategory.HIRING_SIGNALS,
    ],
)
def test_scalability_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = ScalabilityAgent()

    invalid_result = AgentResult(
        agent_name="scalability",
        summary="Found a non-scalability issue.",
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


def test_scalability_prompt_distinguishes_performance() -> None:
    assert "Performance asks whether an operation is efficient." in SYSTEM_PROMPT
    assert "Scalability asks whether the architecture continues to work" in SYSTEM_PROMPT


def test_scalability_prompt_rejects_generic_scaling_advice() -> None:
    assert "Do not report generic scalability advice." in SYSTEM_PROMPT
    assert 'Do not report generic "use sharding"' in SYSTEM_PROMPT


def test_scalability_prompt_covers_domain() -> None:
    prompt = SCALABILITY_REVIEW_PROMPT.lower()

    assert "horizontal scaling" in prompt
    assert "stateful components" in prompt
    assert "database scalability" in prompt
    assert "data growth" in prompt
    assert "traffic growth" in prompt
    assert "concurrency scaling" in prompt
    assert "queue and worker scaling" in prompt
    assert "partitioning and workload distribution" in prompt
    assert "fan-out and amplification" in prompt


def test_scalability_prompt_requires_evidence() -> None:
    combined = f"{SYSTEM_PROMPT}\n{USER_INSTRUCTIONS}".lower()

    assert "concrete repository evidence" in combined
    assert "do not invent" in combined
    assert "evidence" in combined
