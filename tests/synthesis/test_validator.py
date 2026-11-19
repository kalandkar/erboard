from __future__ import annotations

import pytest
from pydantic import ValidationError

from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.synthesis.models import ReviewSynthesis, SourceFinding, SynthesizedFinding
from erboard.synthesis.validator import SynthesisValidationError, SynthesisValidator


def _make_source(
    id: str,
    agent_name: str = "architecture",
    category: FindingCategory = FindingCategory.ARCHITECTURE,
    severity: FindingSeverity = FindingSeverity.MEDIUM,
    confidence: float = 0.90,
    evidence_ids: list[str] | None = None,
) -> SourceFinding:
    return SourceFinding(
        id=id,
        agent_name=agent_name,
        category=category,
        severity=severity,
        title=f"Finding {id}",
        description=f"Description for {id}",
        impact="Impact description",
        recommendation="Recommendation description",
        confidence=confidence,
        evidence_ids=evidence_ids or [f"ev-{id}"],
    )


# ---------------------------------------------------------------------------
# Test 1 — Confidence Range Invariants
# ---------------------------------------------------------------------------


def test_confidence_range_rejected_in_model() -> None:
    """Model must reject confidence values outside [0.0, 1.0]."""
    with pytest.raises(ValidationError):
        Finding(
            category=FindingCategory.ARCHITECTURE,
            severity=FindingSeverity.HIGH,
            title="Invalid finding",
            description="Description",
            impact="Impact",
            recommendation="Fix",
            confidence=-0.1,
            evidence_ids=["ev-1"],
        )

    with pytest.raises(ValidationError):
        Finding(
            category=FindingCategory.ARCHITECTURE,
            severity=FindingSeverity.HIGH,
            title="Invalid finding",
            description="Description",
            impact="Impact",
            recommendation="Fix",
            confidence=1.1,
            evidence_ids=["ev-1"],
        )

    with pytest.raises(ValidationError):
        SynthesizedFinding(
            finding_ids=["arch:1"],
            title="Invalid synthesized finding",
            summary="Summary",
            confidence=-0.1,
        )

    with pytest.raises(ValidationError):
        SynthesizedFinding(
            finding_ids=["arch:1"],
            title="Invalid synthesized finding",
            summary="Summary",
            confidence=1.1,
        )


def test_confidence_range_accepted_in_model() -> None:
    """Model must accept confidence values within [0.0, 1.0]."""
    for val in (0.0, 0.5, 1.0):
        f = Finding(
            category=FindingCategory.ARCHITECTURE,
            severity=FindingSeverity.HIGH,
            title="Valid finding",
            description="Description",
            impact="Impact",
            recommendation="Fix",
            confidence=val,
            evidence_ids=["ev-1"],
        )
        assert f.confidence == val

        sf = SynthesizedFinding(
            finding_ids=["arch:1"],
            title="Valid synthesized finding",
            summary="Summary",
            confidence=val,
        )
        assert sf.confidence == val


def test_validator_rejects_confidence_out_of_range() -> None:
    """Validator raises SynthesisValidationError when confidence is outside [0.0, 1.0]."""
    source = _make_source("arch:1", confidence=0.8)
    validator = SynthesisValidator()

    # Construct synthesized finding bypassing standard validation
    finding = SynthesizedFinding.model_construct(
        finding_ids=["arch:1"],
        title="Out of range",
        summary="Summary",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.MEDIUM,
        confidence=1.2,
        evidence_ids=["ev-arch:1"],
    )
    synthesis = ReviewSynthesis(findings=[finding])

    with pytest.raises(SynthesisValidationError, match="outside the valid range"):
        validator.validate(synthesis, [source])


# ---------------------------------------------------------------------------
# Test 2 & 3 — Confidence Bounded by Contributing Sources
# ---------------------------------------------------------------------------


def test_validator_rejects_synthesized_confidence_inflating_beyond_sources() -> None:
    """Synthesized confidence cannot exceed the maximum confidence of referenced sources."""
    s1 = _make_source("architecture:1", confidence=0.80)
    s2 = _make_source("maintainability:1", confidence=0.90)

    validator = SynthesisValidator()

    # Synthesis attempts confidence 0.95 or 1.0 when sources only support 0.90
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["architecture:1", "maintainability:1"],
                title="Consolidated architecture issue",
                summary="Consolidated summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                confidence=1.0,
                evidence_ids=["ev-architecture:1", "ev-maintainability:1"],
            )
        ]
    )

    with pytest.raises(SynthesisValidationError, match="exceeds maximum source confidence 0.9"):
        validator.validate(synthesis, [s1, s2])


def test_validator_accepts_confidence_bounded_by_sources() -> None:
    """Synthesized confidence <= max(source confidences) is valid."""
    s1 = _make_source("s:1", confidence=0.70)
    s2 = _make_source("s:2", confidence=0.85)
    s3 = _make_source("s:3", confidence=0.92)

    validator = SynthesisValidator()

    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["s:1", "s:2", "s:3"],
                title="Consolidated",
                summary="Summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                confidence=0.92,
                evidence_ids=["ev-s:1", "ev-s:2", "ev-s:3"],
            )
        ]
    )

    validator.validate(synthesis, [s1, s2, s3])


# ---------------------------------------------------------------------------
# Severity Bounds Invariant
# ---------------------------------------------------------------------------


def test_validator_rejects_severity_inflation_beyond_sources() -> None:
    """Synthesized severity cannot exceed the strongest source severity."""
    s1 = _make_source("arch:1", severity=FindingSeverity.LOW)
    s2 = _make_source("rel:1", severity=FindingSeverity.MEDIUM)

    validator = SynthesisValidator()

    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1", "rel:1"],
                title="Inflated severity finding",
                summary="Summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.CRITICAL,
                confidence=0.90,
                evidence_ids=["ev-arch:1", "ev-rel:1"],
            )
        ]
    )

    with pytest.raises(SynthesisValidationError, match="exceeds strongest source severity"):
        validator.validate(synthesis, [s1, s2])


# ---------------------------------------------------------------------------
# Test 5 — Missing Provenance Invariant
# ---------------------------------------------------------------------------


def test_validator_rejects_missing_provenance_source_id() -> None:
    """A synthesized finding referencing a nonexistent source ID must be rejected."""
    s1 = _make_source("arch:1")
    validator = SynthesisValidator()

    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["security:999"],
                title="Hallucinated finding",
                summary="Summary",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                confidence=0.90,
                evidence_ids=["ev-arch:1"],
            )
        ]
    )

    with pytest.raises(
        SynthesisValidationError,
        match="references nonexistent source finding ID 'security:999'",
    ):
        validator.validate(synthesis, [s1])
