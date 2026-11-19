from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.security import SecurityAgent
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


def test_security_agent_name() -> None:
    agent = SecurityAgent()
    assert agent.name == "security"


def test_security_agent_depends_on_repository_analyst() -> None:
    agent = SecurityAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_security_agent_description() -> None:
    agent = SecurityAgent()
    assert len(agent.description) > 0
    assert "security" in agent.description.lower()
    assert agent.group == AgentGroup.SECURITY
    assert "auth" in agent.tags
    assert "vulnerabilities" in agent.tags


def test_security_agent_allows_only_security_findings() -> None:
    agent = SecurityAgent()
    assert agent.allowed_finding_categories == frozenset({FindingCategory.SECURITY})


def test_security_agent_evidence_policy() -> None:
    agent = SecurityAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is True
    assert policy.include_dependencies is False
    assert policy.include_ci is False
    assert policy.max_files == 20
    assert policy.max_source_lines == 200
    assert policy.source_context_lines == 14
    assert SourceRole.API in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles


def test_security_agent_provider_agnostic() -> None:
    import erboard.agents.security.agent as security_module

    source = Path(security_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_security_agent_run_produces_structured_findings(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "api.py").write_text(
        "def get_user_doc(doc_id: str):\n"
        "    return db.query(f'SELECT * FROM docs WHERE id={doc_id}')\n",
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
          "summary": "Identified SQL injection vulnerability in document retrieval endpoint.",
          "findings": [
            {
              "category": "security",
              "severity": "critical",
              "title": "SQL Injection in document retrieval",
              "description": "Unsanitized user input is interpolated directly into query.",
              "impact": "Attackers can bypass access control and exfiltrate database records.",
              "recommendation": "Use parameterized queries or ORM query builders.",
              "confidence": 0.95,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = SecurityAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "security"
    assert (
        result.summary == "Identified SQL injection vulnerability in document retrieval endpoint."
    )
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.SECURITY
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
        FindingCategory.PERFORMANCE,
        FindingCategory.RELIABILITY,
        FindingCategory.ARCHITECTURE,
        FindingCategory.CACHING,
        FindingCategory.DATA_ARCHITECTURE,
    ],
)
def test_security_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = SecurityAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="security",
        summary="Found non-security issue.",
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


def test_security_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("security")
    assert isinstance(agent, SecurityAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only security resolves to repo_analyst and security
    plan = resolver.resolve(["security"])
    assert [a.name for a in plan] == ["repository-analyst", "security"]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
    assert "caching" not in agent.dependencies
