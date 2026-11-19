from __future__ import annotations

from unittest.mock import MagicMock

from erboard.agents.architecture.agent import ArchitectureAgent
from erboard.agents.registry import AgentRegistry
from erboard.agents.reliability.agent import ReliabilityAgent
from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent
from erboard.agents.security.agent import SecurityAgent
from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.llm.provider import LLMProvider
from erboard.reporting.formatter import ReportFormatter
from erboard.reporting.models import FinalReviewReport
from erboard.review.profile_resolver import ReviewProfileResolver
from erboard.review.profiles import ReviewProfile
from erboard.synthesis.models import SynthesizedFinding


def _create_test_registry(provider: LLMProvider | None = None) -> AgentRegistry:
    return AgentRegistry(
        [
            RepositoryAnalystAgent(provider),
            ArchitectureAgent(provider),
            SecurityAgent(provider),
            ReliabilityAgent(provider),
        ]
    )


# Test 1 — Single profile
def test_single_profile_resolution() -> None:
    registry = _create_test_registry()
    resolver = ReviewProfileResolver(registry)

    arch_agents = resolver.resolve(ReviewProfile.ARCHITECTURE)
    assert arch_agents == ["architecture"]

    sec_agents = resolver.resolve(ReviewProfile.SECURITY)
    assert sec_agents == ["security"]

    quality_agents = resolver.resolve(ReviewProfile.QUALITY)
    assert quality_agents == ["architecture"]


# Test 2 — Multiple profiles
def test_multiple_profiles_union() -> None:
    registry = _create_test_registry()
    resolver = ReviewProfileResolver(registry)

    combined = resolver.resolve_many([ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY])
    assert set(combined) == {"architecture", "security"}
    assert len(combined) == 2


# Test 3 — Duplicate agent deduplication
def test_duplicate_agent_deduplication() -> None:
    registry = _create_test_registry()
    resolver = ReviewProfileResolver(registry)

    # Selecting ARCHITECTURE twice or via overlapping profiles
    resolved = resolver.resolve_many(
        [ReviewProfile.ARCHITECTURE, ReviewProfile.QUALITY, ReviewProfile.ARCHITECTURE]
    )
    # architecture is selected by both, must occur once
    assert resolved == ["architecture"]

    # Overlapping with security
    resolved_multi = resolver.resolve_many(
        [ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY, ReviewProfile.ARCHITECTURE]
    )
    assert resolved_multi.count("architecture") == 1
    assert resolved_multi.count("security") == 1


# Test 4 — Profile isolation
def test_profile_isolation_in_report() -> None:
    finding_sec = SynthesizedFinding(
        id="security:1",
        finding_ids=["security:1"],
        title="SQL injection risk",
        summary="Potential SQL injection in query builder",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )

    # State constructed with only the selected security scope
    report = FinalReviewReport(
        repository="test-repo",
        summary="Security review completed",
        findings=[finding_sec],
    )

    formatter = ReportFormatter()
    term_output = formatter.format_terminal(report)
    json_output = formatter.format_json(report)

    assert "SQL injection risk" in term_output
    assert "security" in term_output
    assert "architecture" not in term_output
    assert "reliability" not in term_output

    assert "security:1" in json_output
    assert "architecture" not in json_output


# Test 5 — Synthesized finding provenance preservation
def test_synthesized_finding_provenance_preserved() -> None:
    finding = SynthesizedFinding(
        id="syn:1",
        finding_ids=["architecture:1", "reliability:2"],
        title="Unbounded connection queue",
        summary="Database pool connection queue unbounded causing latency",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
        confidence=0.88,
        evidence_ids=["ev-101", "ev-102"],
    )

    report = FinalReviewReport(
        repository="test-repo",
        summary="Review complete",
        findings=[finding],
    )

    formatter = ReportFormatter()
    json_data = formatter.format_json(report)

    assert "syn:1" in json_data
    assert "architecture:1" in json_data
    assert "reliability:2" in json_data
    assert "ev-101" in json_data
    assert "ev-102" in json_data


# Test 6 — Deterministic ordering across argument permutation
def test_deterministic_agent_ordering() -> None:
    registry = _create_test_registry()
    resolver = ReviewProfileResolver(registry)

    order1 = resolver.resolve_many([ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY])
    order2 = resolver.resolve_many([ReviewProfile.SECURITY, ReviewProfile.ARCHITECTURE])

    assert order1 == order2
    assert order1 == ["architecture", "security"]

    # When resolved into execution plans
    plan1 = resolver.resolve_profiles([ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY])
    plan2 = resolver.resolve_profiles([ReviewProfile.SECURITY, ReviewProfile.ARCHITECTURE])

    names1 = [agent.name for agent in plan1]
    names2 = [agent.name for agent in plan2]
    assert names1 == names2


# Test 7 — Provider independence
def test_provider_independence() -> None:
    mock_provider = MagicMock(spec=LLMProvider)
    registry_with_mock = _create_test_registry(provider=mock_provider)
    registry_without_provider = _create_test_registry(provider=None)

    resolver_mock = ReviewProfileResolver(registry_with_mock)
    resolver_none = ReviewProfileResolver(registry_without_provider)

    res_mock = resolver_mock.resolve_many([ReviewProfile.ARCHITECTURE, ReviewProfile.RELIABILITY])
    res_none = resolver_none.resolve_many([ReviewProfile.ARCHITECTURE, ReviewProfile.RELIABILITY])

    assert res_mock == res_none
    # No LLM calls during profile resolution
    assert mock_provider.generate.call_count == 0
    assert mock_provider.generate_structured.call_count == 0


# Test 8 — Empty profile result
def test_empty_profile_result() -> None:

    report = FinalReviewReport(
        repository="clean-repo",
        summary="No findings",
        findings=[],
    )

    formatter = ReportFormatter()
    term = formatter.format_terminal(report)
    raw_json = formatter.format_json(report)

    assert "No findings identified." in term
    assert '"findings": []' in raw_json


# Test 9 — Default behavior
def test_default_profile_behavior() -> None:
    registry = _create_test_registry()
    resolver = ReviewProfileResolver(registry)

    # FULL profile default returns all registered agents
    all_agents = resolver.resolve(ReviewProfile.FULL)
    assert all_agents == ["repository-analyst", "architecture", "security", "reliability"]
