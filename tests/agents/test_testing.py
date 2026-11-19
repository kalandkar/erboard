from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.testing import TestingAgent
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


def test_testing_agent_name() -> None:
    agent = TestingAgent()
    assert agent.name == "testing"


def test_testing_agent_depends_on_repository_analyst() -> None:
    agent = TestingAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_testing_agent_description() -> None:
    agent = TestingAgent()
    assert len(agent.description) > 0
    assert "test" in agent.description.lower()
    assert agent.group == AgentGroup.TESTING
    assert "coverage" in agent.tags
    assert "isolation" in agent.tags


def test_testing_agent_allows_only_testing_findings() -> None:
    agent = TestingAgent()
    assert agent.allowed_finding_categories == frozenset({FindingCategory.TESTING})


def test_testing_agent_evidence_policy() -> None:
    agent = TestingAgent()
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
    assert SourceRole.TEST in policy.source_roles


def test_testing_agent_provider_agnostic() -> None:
    import erboard.agents.testing.agent as testing_module

    source = Path(testing_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_testing_agent_run_produces_structured_findings(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "service.py").write_text(
        "def transfer(from_acc, to_acc, amount):\n    db.debit(from_acc, amount)\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_service.py").write_text(
        "def test_transfer_success():\n    assert True\n",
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
          "summary": "Identified critical omission of rollback testing on partial failure.",
          "findings": [
            {
              "category": "testing",
              "severity": "high",
              "title": "Missing rollback and error-path coverage in fund transfer",
              "description": "Tests only assert happy path; failure during transfer is untested.",
              "impact": "Regressions in debit rollback logic would go undetected.",
              "recommendation": "Add integration test asserting rollback when credit fails.",
              "confidence": 0.92,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = TestingAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "testing"
    assert result.summary == "Identified critical omission of rollback testing on partial failure."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.TESTING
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
        FindingCategory.SECURITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.ARCHITECTURE,
        FindingCategory.CACHING,
        FindingCategory.DEPENDENCY_SECURITY,
    ],
)
def test_testing_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = TestingAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="testing",
        summary="Found non-testing issue.",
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


def test_testing_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("testing")
    assert isinstance(agent, TestingAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only testing resolves to repo_analyst and testing
    plan = resolver.resolve(["testing"])
    assert [a.name for a in plan] == ["repository-analyst", "testing"]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "security" not in agent.dependencies
    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "caching" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
    assert "dependency-security" not in agent.dependencies
