from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.performance import PerformanceAgent
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.evidence.models import EvidenceType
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


def test_performance_agent_metadata() -> None:
    agent = PerformanceAgent(llm=MockLLMProvider())

    assert agent.name == "performance"
    assert "resource usage" in agent.description.lower()
    assert agent.group == AgentGroup.PERFORMANCE
    assert agent.dependencies == ("repository-analyst",)
    assert agent.allowed_finding_categories == frozenset({FindingCategory.PERFORMANCE})
    assert "latency" in agent.tags
    assert "throughput" in agent.tags
    assert "concurrency" in agent.tags


def test_performance_agent_provider_agnostic() -> None:
    # Verify PerformanceAgent module does not import vendor SDKs directly
    import erboard.agents.performance.agent as perf_module

    source = Path(perf_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_performance_agent_evidence_policy() -> None:
    agent = PerformanceAgent(llm=MockLLMProvider())
    policy = agent.evidence_policy

    assert policy.evidence_types is not None
    assert EvidenceType.SOURCE in policy.evidence_types
    assert EvidenceType.CONFIGURATION in policy.evidence_types
    assert EvidenceType.DOCUMENTATION in policy.evidence_types
    assert policy.max_items == 14
    assert policy.max_source_lines == 180
    assert policy.source_context_lines == 10


def test_performance_agent_run_produces_structured_findings(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "compute.py").write_text(
        "def compute(n: int) -> int:\n    return sum(range(n))\n",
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
          "summary": "Identified potential repeated allocation in hot loop.",
          "findings": [
            {
              "category": "performance",
              "severity": "medium",
              "title": "Avoidable allocation in compute loop",
              "description": "Repeated range generation causes avoidable memory allocations.",
              "impact": "Higher garbage collection pressure and request latency under load.",
              "recommendation": "Use generator or reuse preallocated buffers.",
              "confidence": 0.85,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = PerformanceAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "performance"
    assert result.summary == "Identified potential repeated allocation in hot loop."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.PERFORMANCE
    assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]

    # Verify deterministic validation passes for valid findings
    validator = FindingValidator()
    validator.validate(
        result,
        allowed_categories=agent.allowed_finding_categories,
        allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
    )


def test_performance_agent_rejects_disallowed_finding_category() -> None:
    agent = PerformanceAgent(llm=MockLLMProvider())
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="performance",
        summary="Found security issue.",
        findings=[
            Finding(
                category=FindingCategory.SECURITY,
                severity=FindingSeverity.HIGH,
                title="SQL Injection vulnerability",
                description="Unsanitized user input.",
                impact="Data leakage.",
                recommendation="Use parameterized queries.",
                confidence=0.9,
                evidence_ids=["ev-7c9d2f4a8b31e612"],
            ),
        ],
    )

    with pytest.raises(FindingValidationError, match="not allowed for this agent"):
        validator.validate(
            invalid_result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )


def test_performance_agent_dependency_resolution() -> None:
    from erboard.agents.architecture.agent import ArchitectureAgent
    from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent

    repo_analyst = RepositoryAnalystAgent()
    architecture = ArchitectureAgent()
    performance = PerformanceAgent()

    resolver = AgentDependencyResolver([repo_analyst, architecture, performance])

    # Requesting only performance should resolve to repo_analyst and performance, not architecture
    plan = resolver.resolve(["performance"])
    assert [a.name for a in plan] == ["repository-analyst", "performance"]

    # Architecture and Performance are independent siblings
    assert performance.dependencies == ("repository-analyst",)
    assert architecture.dependencies == ("repository-analyst",)
