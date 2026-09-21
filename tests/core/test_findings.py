import pytest
from pydantic import ValidationError

from erb.core.findings import (
    EvidenceReference,
    Finding,
    FindingCategory,
    FindingSeverity,
)


def test_creates_finding() -> None:
    finding = Finding(
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
        title="Business logic is coupled to HTTP handling",
        description=(
            "The request handler performs validation, business logic, "
            "and persistence operations directly."
        ),
        impact=(
            "Changes to business rules require modifying the HTTP layer, "
            "increasing coupling and reducing test isolation."
        ),
        recommendation=("Move business logic into a dedicated application/service layer."),
        confidence=0.92,
        evidence=[
            EvidenceReference(
                source="src/api/orders.py",
                line_start=42,
                line_end=71,
            ),
        ],
    )

    assert finding.category == FindingCategory.ARCHITECTURE
    assert finding.severity == FindingSeverity.HIGH
    assert finding.confidence == 0.92
    assert len(finding.evidence) == 1


def test_confidence_must_be_between_zero_and_one() -> None:
    with pytest.raises(ValidationError):
        Finding(
            category=FindingCategory.ARCHITECTURE,
            severity=FindingSeverity.MEDIUM,
            title="Example",
            description="Example description",
            impact="Example impact",
            recommendation="Example recommendation",
            confidence=1.5,
        )


def test_finding_serializes_to_json() -> None:
    finding = Finding(
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        title="Example security finding",
        description="Example",
        impact="Example",
        recommendation="Example",
        confidence=0.99,
    )

    data = finding.model_dump(mode="json")

    assert data["category"] == "security"
    assert data["severity"] == "critical"
    assert data["confidence"] == 0.99
