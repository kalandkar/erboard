import pytest

from erboard.core.agent import AgentResult
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError

KNOWN_EVIDENCE_ID = "ev-7c9d2f4a8b31e612"


def _make_finding(
    *,
    category: FindingCategory = FindingCategory.ARCHITECTURE,
    evidence_ids: list[str] | None = None,
    title: str = "Example finding",
) -> Finding:
    return Finding(
        category=category,
        severity=FindingSeverity.MEDIUM,
        title=title,
        description="Example description.",
        impact="Example impact.",
        recommendation="Example recommendation.",
        confidence=0.9,
        evidence_ids=evidence_ids or [KNOWN_EVIDENCE_ID],
    )


def _make_result(*findings: Finding) -> AgentResult:
    return AgentResult(
        agent_name="architecture",
        summary="Architecture review completed.",
        findings=list(findings),
    )


def _allowed_categories() -> frozenset[FindingCategory]:
    return frozenset({FindingCategory.ARCHITECTURE})


def _validate(result: AgentResult) -> None:
    FindingValidator().validate(
        result,
        allowed_categories=_allowed_categories(),
        allowed_evidence_ids={KNOWN_EVIDENCE_ID},
    )


def test_accepts_valid_finding() -> None:
    _validate(_make_result(_make_finding()))


def test_rejects_disallowed_category() -> None:
    with pytest.raises(FindingValidationError, match="category"):
        _validate(_make_result(_make_finding(category=FindingCategory.SECURITY)))


def test_rejects_duplicate_titles() -> None:
    first = _make_finding(title="Duplicate finding")
    second = _make_finding(title="duplicate finding")

    with pytest.raises(FindingValidationError, match="Duplicate finding title"):
        _validate(_make_result(first, second))


def test_rejects_unknown_evidence_id() -> None:
    result = _make_result(
        _make_finding(evidence_ids=["ev-doesnotexist1234"]),
    )

    with pytest.raises(FindingValidationError, match="was not supplied"):
        _validate(result)


def test_rejects_duplicate_evidence_ids() -> None:
    result = _make_result(
        _make_finding(evidence_ids=[KNOWN_EVIDENCE_ID, KNOWN_EVIDENCE_ID]),
    )

    with pytest.raises(FindingValidationError, match="duplicate evidence ID"):
        _validate(result)
