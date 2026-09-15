import pytest
from pydantic import ValidationError

from erb.core.finding import (
    Evidence,
    Finding,
    Priority,
    Severity,
)


def test_valid_finding() -> None:
    finding = Finding(
        id="ARCH-001",
        category="architecture",
        severity=Severity.HIGH,
        priority=Priority.P1,
        confidence=0.95,
        title="Example finding",
        problem="Example architectural problem.",
        evidence=[
            Evidence(
                file="src/example.py",
                line_start=10,
                line_end=20,
                observation="Example evidence.",
            )
        ],
        impact="Example impact.",
        why_industry_cares="Example industry relevance.",
        recommendation="Example recommendation.",
    )

    assert finding.id == "ARCH-001"
    assert finding.confidence == 0.95


def test_confidence_must_be_between_zero_and_one() -> None:
    with pytest.raises(ValidationError):
        Finding(
            id="ARCH-001",
            category="architecture",
            severity=Severity.HIGH,
            priority=Priority.P1,
            confidence=1.5,
            title="Example",
            problem="Example",
            impact="Example",
            why_industry_cares="Example",
            recommendation="Example",
        )
