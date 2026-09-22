from pathlib import Path

import pytest

from erb.core.agent import AgentResult
from erb.core.finding_validator import FindingValidator
from erb.core.findings import (
    EvidenceReference,
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erb.core.validation import FindingValidationError


def _make_finding(
    *,
    category: FindingCategory = FindingCategory.ARCHITECTURE,
    source: str = "src/orders/service.py",
    line_start: int | None = 10,
    line_end: int | None = 20,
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
        evidence=[
            EvidenceReference(
                source=source,
                line_start=line_start,
                line_end=line_end,
            ),
        ],
    )


def _make_result(*findings: Finding) -> AgentResult:
    return AgentResult(
        agent_name="architecture",
        summary="Architecture review completed.",
        findings=list(findings),
    )


def _allowed_categories() -> frozenset[FindingCategory]:
    return frozenset({FindingCategory.ARCHITECTURE})


def test_accepts_valid_finding(tmp_path: Path) -> None:
    FindingValidator().validate(
        _make_result(_make_finding()),
        repository_path=tmp_path,
        allowed_categories=_allowed_categories(),
    )


def test_rejects_disallowed_category(tmp_path: Path) -> None:
    with pytest.raises(
        FindingValidationError,
        match="category",
    ):
        FindingValidator().validate(
            _make_result(
                _make_finding(category=FindingCategory.SECURITY),
            ),
            repository_path=tmp_path,
            allowed_categories=_allowed_categories(),
        )


def test_rejects_missing_evidence(tmp_path: Path) -> None:
    finding = _make_finding()
    finding.evidence = []

    with pytest.raises(
        FindingValidationError,
        match="no evidence",
    ):
        FindingValidator().validate(
            _make_result(finding),
            repository_path=tmp_path,
            allowed_categories=_allowed_categories(),
        )


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("/etc/passwd", "repository-relative"),
        ("../outside.py", "parent-directory traversal"),
    ],
)
def test_rejects_unsafe_evidence_path(
    tmp_path: Path,
    source: str,
    message: str,
) -> None:
    with pytest.raises(FindingValidationError, match=message):
        FindingValidator().validate(
            _make_result(_make_finding(source=source)),
            repository_path=tmp_path,
            allowed_categories=_allowed_categories(),
        )


@pytest.mark.parametrize(
    ("line_start", "line_end", "message"),
    [
        (0, 20, "invalid line_start"),
        (10, 0, "invalid line_end"),
        (30, 20, "line_start greater"),
    ],
)
def test_rejects_invalid_line_ranges(
    tmp_path: Path,
    line_start: int,
    line_end: int,
    message: str,
) -> None:
    with pytest.raises(FindingValidationError, match=message):
        FindingValidator().validate(
            _make_result(
                _make_finding(
                    line_start=line_start,
                    line_end=line_end,
                )
            ),
            repository_path=tmp_path,
            allowed_categories=_allowed_categories(),
        )


def test_rejects_duplicate_titles(tmp_path: Path) -> None:
    first = _make_finding(title="Duplicate finding")
    second = _make_finding(
        title="duplicate finding",
        source="src/other/service.py",
    )

    with pytest.raises(
        FindingValidationError,
        match="Duplicate finding title",
    ):
        FindingValidator().validate(
            _make_result(first, second),
            repository_path=tmp_path,
            allowed_categories=_allowed_categories(),
        )


def test_rejects_evidence_not_supplied_to_agent(tmp_path: Path) -> None:
    with pytest.raises(
        FindingValidationError,
        match="was not supplied",
    ):
        FindingValidator().validate(
            _make_result(_make_finding()),
            repository_path=tmp_path,
            allowed_categories=_allowed_categories(),
            evidence_sources={"README.md"},
        )
