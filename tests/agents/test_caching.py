from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.caching import CachingAgent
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


def _create_context(tmp_path: Path, state: ReviewState) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


def test_caching_agent_name() -> None:
    agent = CachingAgent()
    assert agent.name == "caching"


def test_caching_agent_depends_on_repository_analyst() -> None:
    agent = CachingAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_caching_agent_description() -> None:
    agent = CachingAgent()
    assert len(agent.description) > 0
    assert "caching" in agent.description.lower()
    assert agent.group == AgentGroup.CACHING
    assert "cache" in agent.tags


def test_caching_agent_allows_only_caching_findings() -> None:
    agent = CachingAgent()
    assert agent.allowed_finding_categories == frozenset({FindingCategory.CACHING})


def test_caching_agent_evidence_policy() -> None:
    agent = CachingAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is True
    assert policy.include_dependencies is False
    assert policy.include_ci is False
    assert policy.max_files == 16
    assert policy.max_source_lines == 180
    assert policy.source_context_lines == 12
    assert SourceRole.SERVICE in policy.source_roles


def test_caching_agent_provider_agnostic() -> None:
    import erboard.agents.caching.agent as caching_module

    source = Path(caching_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_caching_agent_run_produces_structured_findings(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "cache.py").write_text(
        "import redis\n\nr = redis.Redis()\ndef get(key):\n    return r.get(key)\n",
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
          "summary": "Identified cache key collision risk across tenants.",
          "findings": [
            {
              "category": "caching",
              "severity": "high",
              "title": "Unnamespaced cache keys allow cross-tenant collision",
              "description": "Cache keys lack tenant prefix or namespace isolation.",
              "impact": "Tenants can read or overwrite each other's cached data.",
              "recommendation": "Prefix cache keys with tenant ID and entity namespace.",
              "confidence": 0.92,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = CachingAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "caching"
    assert result.summary == "Identified cache key collision risk across tenants."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.CACHING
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
    ],
)
def test_caching_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = CachingAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="caching",
        summary="Found non-caching issue.",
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


def test_caching_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("caching")
    assert isinstance(agent, CachingAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only caching resolves to repo_analyst and caching
    plan = resolver.resolve(["caching"])
    assert [a.name for a in plan] == ["repository-analyst", "caching"]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "architecture" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
