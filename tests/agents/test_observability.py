from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.observability import ObservabilityAgent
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


def test_observability_agent_name() -> None:
    agent = ObservabilityAgent()
    assert agent.name == "observability"


def test_observability_agent_depends_on_repository_analyst() -> None:
    agent = ObservabilityAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_observability_agent_description() -> None:
    agent = ObservabilityAgent()
    assert len(agent.description) > 0
    assert "observability" in agent.description.lower()
    assert agent.group == AgentGroup.OBSERVABILITY
    assert "logging" in agent.tags
    assert "metrics" in agent.tags
    assert "tracing" in agent.tags


def test_observability_agent_allows_only_observability_findings() -> None:
    agent = ObservabilityAgent()
    assert agent.allowed_finding_categories == frozenset({FindingCategory.OBSERVABILITY})


def test_observability_agent_evidence_policy() -> None:
    agent = ObservabilityAgent()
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
    assert SourceRole.API in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles


def test_observability_agent_provider_agnostic() -> None:
    import erboard.agents.observability.agent as obs_module

    source = Path(obs_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_observability_agent_run_produces_structured_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "worker.py").write_text(
        "def process_job(payload):\n"
        "    try:\n"
        "        do_work(payload)\n"
        "    except Exception:\n"
        "        pass\n",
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
          "summary": "Swallowed exception in worker without diagnostic logging.",
          "findings": [
            {
              "category": "observability",
              "severity": "high",
              "title": "Silent exception swallowing in background job processing",
              "description": "Worker catches and suppresses exceptions without logging or metrics.",
              "impact": "Job failures cannot be detected or diagnosed during incidents.",
              "recommendation": "Log error details and record failure metrics.",
              "confidence": 0.95,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = ObservabilityAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "observability"
    assert result.summary == "Swallowed exception in worker without diagnostic logging."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.OBSERVABILITY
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
        FindingCategory.CACHING,
    ],
)
def test_observability_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
) -> None:
    agent = ObservabilityAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="observability",
        summary="Found non-observability issue.",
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


def test_observability_agent_registry_and_dependency_resolution() -> None:
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("observability")
    assert isinstance(agent, ObservabilityAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only observability resolves to repo_analyst and observability
    plan = resolver.resolve(["observability"])
    assert [a.name for a in plan] == ["repository-analyst", "observability"]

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


def test_observability_agent_run_coerces_operations_category_to_observability(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "worker.py").write_text("def run(): pass\n", encoding="utf-8")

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
          "summary": "Observability issue classified under operations.",
          "findings": [
            {
              "category": "operations",
              "severity": "medium",
              "title": "Missing health metrics",
              "description": "Health metrics are not exposed.",
              "impact": "Operational degradation cannot be tracked.",
              "recommendation": "Expose health metrics.",
              "confidence": 0.9,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = ObservabilityAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    # Category was coerced to OBSERVABILITY
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.OBSERVABILITY

    # Passes FindingValidator cleanly
    validator = FindingValidator()
    validator.validate(
        result,
        allowed_categories=agent.allowed_finding_categories,
        allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
    )
