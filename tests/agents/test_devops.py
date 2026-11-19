from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.devops import DevOpsAgent
from erboard.agents.devops.prompt import DEVOPS_REVIEW_PROMPT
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


def test_devops_agent_identity() -> None:
    agent = DevOpsAgent()

    assert agent.name == "devops"
    assert agent.dependencies == ("repository-analyst",)


def test_devops_agent_name() -> None:
    agent = DevOpsAgent()
    assert agent.name == "devops"


def test_devops_agent_depends_on_repository_analyst() -> None:
    agent = DevOpsAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_devops_agent_description() -> None:
    agent = DevOpsAgent()
    assert len(agent.description) > 0
    assert "ci/cd" in agent.description.lower()
    assert agent.group == AgentGroup.DEVOPS
    assert "devops" in agent.tags
    assert "ci-cd" in agent.tags
    assert "deployment" in agent.tags
    assert "rollback" in agent.tags


def test_devops_agent_allows_only_devops_category() -> None:
    agent = DevOpsAgent()
    assert agent.allowed_categories == {FindingCategory.DEVOPS}
    assert agent.allowed_finding_categories == frozenset({FindingCategory.DEVOPS})


def test_devops_agent_is_registered() -> None:
    registry = create_default_agent_registry()
    matches = [agent for agent in registry.all() if agent.name == "devops"]
    assert len(matches) == 1


def test_devops_prompt_focuses_on_delivery() -> None:
    assert "CI/CD" in DEVOPS_REVIEW_PROMPT
    assert "deployment" in DEVOPS_REVIEW_PROMPT
    assert "rollback" in DEVOPS_REVIEW_PROMPT


def test_devops_agent_evidence_policy() -> None:
    agent = DevOpsAgent()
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


def test_devops_agent_provider_agnostic() -> None:
    import erboard.agents.devops.agent as devops_module

    source = Path(devops_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_devops_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "deploy.yml").write_text(
        "name: Deploy\n"
        "on: push\n"
        "jobs:\n"
        "  deploy:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: ./deploy.sh\n",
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
          "summary": "Deployment workflow lacks failure recovery or rollback mechanism.",
          "findings": [
            {
              "category": "devops",
              "severity": "high",
              "title": "Missing automated rollback in deployment pipeline",
              "description": "Deployment workflow executes deploy script without rollback.",
              "impact": "Failed deployments leave the application in an unrecoverable state.",
              "recommendation": "Implement automated rollback or canary deployment gates.",
              "confidence": 0.95,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = DevOpsAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "devops"
    assert result.summary == "Deployment workflow lacks failure recovery or rollback mechanism."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.DEVOPS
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
        FindingCategory.CACHING,
    ],
)
def test_devops_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = DevOpsAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="devops",
        summary="Found non-devops issue.",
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


def test_devops_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("devops")
    assert isinstance(agent, DevOpsAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only devops resolves to repo_analyst and devops
    plan = resolver.resolve(["devops"])
    assert [a.name for a in plan] == ["repository-analyst", "devops"]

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
