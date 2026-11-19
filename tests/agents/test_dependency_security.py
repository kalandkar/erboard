from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.dependency_security import DependencySecurityAgent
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


def test_dependency_security_agent_name() -> None:
    agent = DependencySecurityAgent()
    assert agent.name == "dependency-security"


def test_dependency_security_agent_depends_on_repository_analyst() -> None:
    agent = DependencySecurityAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_dependency_security_agent_description() -> None:
    agent = DependencySecurityAgent()
    assert len(agent.description) > 0
    assert "dependency" in agent.description.lower()
    assert agent.group == AgentGroup.DEPENDENCY_SECURITY
    assert "supply-chain" in agent.tags
    assert "lockfiles" in agent.tags


def test_dependency_security_agent_allows_only_dependency_security_findings() -> None:
    agent = DependencySecurityAgent()
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.DEPENDENCY_SECURITY},
    )


def test_dependency_security_agent_evidence_policy() -> None:
    agent = DependencySecurityAgent()
    policy = agent.evidence_policy

    assert policy.include_dependencies is True
    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is True
    assert policy.include_ci is True
    assert policy.max_files == 24
    assert policy.max_source_lines == 200
    assert policy.source_context_lines == 10
    assert SourceRole.CONFIGURATION in policy.source_roles


def test_dependency_security_agent_provider_agnostic() -> None:
    import erboard.agents.dependency_security.agent as dep_sec_module

    source = Path(dep_sec_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_dependency_security_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        'dependencies = ["untrusted-pkg @ http://insecure-host/pkg.tar.gz"]\n',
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
          "summary": "Identified untrusted HTTP package source without integrity verification.",
          "findings": [
            {
              "category": "dependency-security",
              "severity": "high",
              "title": "Insecure HTTP dependency download",
              "description": "Dependency is retrieved over plaintext HTTP with no checksum.",
              "impact": "Man-in-the-middle attacks could compromise build and execution.",
              "recommendation": "Use HTTPS registries or pin cryptographic package hashes.",
              "confidence": 0.94,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = DependencySecurityAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "dependency-security"
    assert (
        result.summary == "Identified untrusted HTTP package source without integrity verification."
    )
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.DEPENDENCY_SECURITY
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
        FindingCategory.PERFORMANCE,
        FindingCategory.ARCHITECTURE,
        FindingCategory.RELIABILITY,
        FindingCategory.CACHING,
    ],
)
def test_dependency_security_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = DependencySecurityAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="dependency-security",
        summary="Found non-dependency-security issue.",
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


def test_dependency_security_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("dependency-security")
    assert isinstance(agent, DependencySecurityAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only dependency-security resolves to repo_analyst and dependency-security
    plan = resolver.resolve(["dependency-security"])
    assert [a.name for a in plan] == [
        "repository-analyst",
        "dependency-security",
    ]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "security" not in agent.dependencies
    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "caching" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
