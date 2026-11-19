from __future__ import annotations

from erboard.core.findings import FindingCategory, FindingPriority, FindingSeverity
from erboard.llm.mock import MockLLMProvider
from erboard.synthesis.agent import ReviewSynthesisAgent
from erboard.synthesis.deduplication import synthesize_deterministically
from erboard.synthesis.models import ReviewSynthesis, SourceFinding, SynthesizedFinding
from erboard.synthesis.validator import SynthesisValidator


def _make_source(
    id: str,
    agent_name: str = "architecture",
    category: FindingCategory = FindingCategory.ARCHITECTURE,
    severity: FindingSeverity = FindingSeverity.MEDIUM,
    title: str | None = None,
    confidence: float = 0.90,
    evidence_ids: list[str] | None = None,
) -> SourceFinding:
    actual_title = title if title is not None else f"Finding {id}"
    return SourceFinding(
        id=id,
        agent_name=agent_name,
        category=category,
        severity=severity,
        title=actual_title,
        description=f"Description for {actual_title}",
        impact="Impact description",
        recommendation="Recommendation description",
        confidence=confidence,
        evidence_ids=evidence_ids or [f"ev-{id}"],
    )


# ---------------------------------------------------------------------------
# Test 2 — Synthesized confidence cannot inflate
# ---------------------------------------------------------------------------


def test_synthesized_confidence_cannot_inflate_llm() -> None:
    """When the LLM suggests confidence=1.0 for sources with 0.80 and 0.90,

    the synthesized confidence must be bounded to <= 0.90.
    """
    s1 = _make_source("architecture:1", confidence=0.80, evidence_ids=["ev-1"])
    s2 = _make_source("maintainability:1", confidence=0.90, evidence_ids=["ev-2"])

    mock_llm_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["architecture:1", "maintainability:1"],
                title="Consolidated structural issue",
                summary="Consolidated summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                confidence=1.0,  # LLM attempts 1.0 inflation
                evidence_ids=["ev-1", "ev-2"],
            )
        ]
    )

    agent = ReviewSynthesisAgent(
        llm=MockLLMProvider(mock_llm_response.model_dump_json()),
    )
    result = agent.synthesize([s1, s2])

    assert len(result.findings) == 1
    synthesized = result.findings[0]
    assert synthesized.confidence <= 0.90
    assert synthesized.confidence == 0.90

    SynthesisValidator().validate(result, [s1, s2])


# ---------------------------------------------------------------------------
# Test 3 — Preserve strongest supported confidence
# ---------------------------------------------------------------------------


def test_preserve_strongest_supported_confidence_deterministic() -> None:
    """Deterministic synthesis must preserve the strongest confidence supported by sources."""
    s1 = _make_source("arch:1", title="Issue", confidence=0.70, evidence_ids=["ev-1"])
    s2 = _make_source("rel:1", title="issue", confidence=0.85, evidence_ids=["ev-1"])
    s3 = _make_source("prod:1", title="Issue", confidence=0.92, evidence_ids=["ev-1"])

    result = synthesize_deterministically([s1, s2, s3])

    assert len(result.findings) == 1
    assert result.findings[0].confidence == 0.92

    SynthesisValidator().validate(result, [s1, s2, s3])


# ---------------------------------------------------------------------------
# Test 4 — Severity and confidence remain independent
# ---------------------------------------------------------------------------


def test_severity_and_confidence_remain_independent() -> None:
    """A finding with CRITICAL severity and 0.55 confidence must not receive

    maximum priority (P0) merely because its severity is CRITICAL.
    """
    speculative_critical = SynthesizedFinding(
        finding_ids=["arch:1"],
        title="Speculative memory leak",
        summary="Potential leak under unverified conditions",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.CRITICAL,
        confidence=0.55,
        evidence_ids=["ev-1"],
    )

    # CRITICAL severity with only 0.55 confidence should be P1, NOT P0 (maximum)
    assert speculative_critical.priority != FindingPriority.P0
    assert speculative_critical.priority == FindingPriority.P1

    # Confirmed CRITICAL with high confidence (>= 0.8) receives P0
    confirmed_critical = SynthesizedFinding(
        finding_ids=["arch:1"],
        title="Confirmed remote code execution",
        summary="Verified exploit path",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        confidence=0.95,
        evidence_ids=["ev-1"],
    )
    assert confirmed_critical.priority == FindingPriority.P0

    # Actionable MEDIUM finding with high confidence receives P2
    actionable_medium = SynthesizedFinding(
        finding_ids=["arch:2"],
        title="Missing connection timeout",
        summary="Explicitly unconfigured timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.MEDIUM,
        confidence=0.90,
        evidence_ids=["ev-2"],
    )
    assert actionable_medium.priority == FindingPriority.P2


# ---------------------------------------------------------------------------
# Test 5 — Missing provenance rescued by post-processing
# ---------------------------------------------------------------------------


def test_missing_provenance_rescued_in_agent() -> None:
    """When the LLM suggests a finding referencing a nonexistent source ID,

    the hallucinated finding is dropped and authentic sources are rescued.
    """
    s1 = _make_source("arch:1", title="Real issue", confidence=0.85, evidence_ids=["ev-1"])

    mock_llm_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["security:999"],  # Nonexistent
                title="Hallucinated finding",
                summary="Hallucinated summary",
                category=FindingCategory.SECURITY,
                severity=FindingSeverity.HIGH,
                confidence=0.90,
                evidence_ids=["ev-fabricated"],
            )
        ]
    )

    agent = ReviewSynthesisAgent(
        llm=MockLLMProvider(mock_llm_response.model_dump_json()),
    )
    result = agent.synthesize([s1])

    # The hallucinated finding must not be present; s1 must be rescued
    assert len(result.findings) == 1
    assert result.findings[0].finding_ids == ["arch:1"]
    assert result.findings[0].confidence == 0.85

    SynthesisValidator().validate(result, [s1])


# ---------------------------------------------------------------------------
# Test 6 — Provider independence
# ---------------------------------------------------------------------------


def test_provider_independence_confidence_and_priority() -> None:
    """Confidence and priority invariants are enforced identically regardless of provider."""
    s1 = _make_source("arch:1", severity=FindingSeverity.CRITICAL, confidence=0.75)
    s2 = _make_source("perf:1", severity=FindingSeverity.HIGH, confidence=0.60)

    # Provider 1 simulation (e.g. Gemini)
    mock_gemini = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1", "perf:1"],
                title="Consolidated",
                summary="Summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.CRITICAL,
                confidence=0.99,  # Inflated
            )
        ]
    )
    agent_gemini = ReviewSynthesisAgent(llm=MockLLMProvider(mock_gemini.model_dump_json()))
    res_gemini = agent_gemini.synthesize([s1, s2])

    # Provider 2 simulation (e.g. OpenRouter / Ollama)
    mock_openrouter = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1", "perf:1"],
                title="Consolidated",
                summary="Summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.CRITICAL,
                confidence=1.0,  # Inflated
            )
        ]
    )
    agent_openrouter = ReviewSynthesisAgent(llm=MockLLMProvider(mock_openrouter.model_dump_json()))
    res_openrouter = agent_openrouter.synthesize([s1, s2])

    # Both must clamp confidence to max(0.75, 0.60) = 0.75
    assert res_gemini.findings[0].confidence == 0.75
    assert res_openrouter.findings[0].confidence == 0.75

    # Both must derive priority P1 (CRITICAL + 0.75 confidence is P1, not P0)
    assert res_gemini.findings[0].priority == FindingPriority.P1
    assert res_openrouter.findings[0].priority == FindingPriority.P1
