from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.documentation import DocumentationAgent
from erboard.agents.documentation.prompt import DOCUMENTATION_REVIEW_PROMPT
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


def test_documentation_agent_identity() -> None:
    agent = DocumentationAgent()

    assert agent.name == "documentation"
    assert agent.dependencies == ("repository-analyst",)


def test_documentation_agent_name() -> None:
    agent = DocumentationAgent()
    assert agent.name == "documentation"


def test_documentation_agent_depends_on_repository_analyst() -> None:
    agent = DocumentationAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_documentation_agent_description() -> None:
    agent = DocumentationAgent()
    assert len(agent.description) > 0
    assert "documentation" in agent.description.lower()
    assert agent.group == AgentGroup.DOCUMENTATION
    assert "documentation" in agent.tags
    assert "readme" in agent.tags
    assert "api-docs" in agent.tags
    assert "accuracy" in agent.tags


def test_documentation_agent_allows_only_documentation() -> None:
    agent = DocumentationAgent()
    assert agent.allowed_categories == {
        FindingCategory.DOCUMENTATION,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.DOCUMENTATION},
    )


def test_documentation_agent_is_registered() -> None:
    registry = create_default_agent_registry()
    matches = [agent for agent in registry.all() if agent.name == "documentation"]
    assert len(matches) == 1


def test_documentation_prompt_covers_core_documentation_areas() -> None:
    prompt = DOCUMENTATION_REVIEW_PROMPT

    assert "Project setup" in prompt
    assert "API documentation" in prompt
    assert "Architecture documentation" in prompt
    assert "Configuration documentation" in prompt
    assert "Operational documentation" in prompt


def test_documentation_prompt_rejects_generic_documentation_findings() -> None:
    prompt = DOCUMENTATION_REVIEW_PROMPT

    assert "Do NOT report a finding merely because" in prompt
    assert "a README is short" in prompt
    assert "a wiki" in prompt


def test_documentation_prompt_requires_implementation_comparison() -> None:
    prompt = DOCUMENTATION_REVIEW_PROMPT

    assert "actual repository implementation" in prompt
    assert "documentation drift" in prompt
    assert "cite both sides of the discrepancy" in prompt


def test_documentation_agent_evidence_policy() -> None:
    agent = DocumentationAgent()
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


def test_documentation_agent_provider_agnostic() -> None:
    import erboard.agents.documentation.agent as doc_module

    source = Path(doc_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_documentation_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text(
        "# My Project\n\nRun `python start.py` to launch.\n",
        encoding="utf-8",
    )
    (tmp_path / "main.py").write_text(
        "def main():\n    print('Running')\n",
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
          "summary": "README startup command references non-existent start.py script.",
          "findings": [
            {
              "category": "documentation",
              "severity": "medium",
              "title": "Obsolete startup command in README documentation",
              "description": "README instructs running start.py which does not exist.",
              "impact": "New engineers cannot start the application following instructions.",
              "recommendation": "Update README startup instructions to run main.py.",
              "confidence": 0.95,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = DocumentationAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "documentation"
    assert result.summary == ("README startup command references non-existent start.py script.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.DOCUMENTATION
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
    ],
)
def test_documentation_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = DocumentationAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="documentation",
        summary="Found non-documentation issue.",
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


def test_documentation_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("documentation")
    assert isinstance(agent, DocumentationAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only documentation resolves to repo_analyst and documentation
    plan = resolver.resolve(["documentation"])
    assert [a.name for a in plan] == ["repository-analyst", "documentation"]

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
