from __future__ import annotations

import pytest

from erboard.core.agent import AgentResult
from erboard.core.evidence_coercion import (
    coerce_finding_evidence_ids,
    normalize_evidence_candidate,
)
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.evidence.models import EvidenceItem, EvidenceType


def test_normalize_evidence_candidate() -> None:
    assert normalize_evidence_candidate("backend/app/main.py") == "backend/app/main.py"
    assert normalize_evidence_candidate("./backend/app/main.py:12-30") == "backend/app/main.py"
    assert normalize_evidence_candidate("ev-backend/app/main.py:45") == "backend/app/main.py"
    assert normalize_evidence_candidate("/backend/app/main.py") == "backend/app/main.py"
    assert normalize_evidence_candidate("ev-68f3b408be484263") == "ev-68f3b408be484263"
    assert normalize_evidence_candidate("src/utils.ts:L10-L25") == "src/utils.ts"


def test_coerce_finding_evidence_ids_exact_and_normalized() -> None:
    item1 = EvidenceItem(
        evidence_id="ev-0123456789abcdef",
        evidence_type=EvidenceType.SOURCE,
        path="backend/app/main.py",
        content="def app(): pass",
        relevance=1.0,
        reason="Entry point",
    )
    item2 = EvidenceItem(
        evidence_id="ev-fedcba9876543210",
        evidence_type=EvidenceType.CONFIGURATION,
        path="config/settings.yaml",
        content="debug: true",
        relevance=0.8,
        reason="App configuration",
    )
    supplied_items = [item1, item2]
    allowed_ids = {item1.evidence_id, item2.evidence_id}

    finding = Finding(
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
        title="Architecture Issue",
        description="Desc",
        impact="Impact",
        recommendation="Rec",
        confidence=0.9,
        evidence_ids=[
            "backend/app/main.py",
            "./config/settings.yaml:10-20",
            "ev-backend/app/main.py",
        ],
    )

    coerce_finding_evidence_ids([finding], supplied_items, allowed_ids)

    # Should coerce to canonical IDs and deduplicate
    assert finding.evidence_ids == ["ev-0123456789abcdef", "ev-fedcba9876543210"]


def test_coerce_finding_evidence_ids_suffix_and_basename() -> None:
    item = EvidenceItem(
        evidence_id="ev-1111222233334444",
        evidence_type=EvidenceType.SOURCE,
        path="services/background/worker.py",
        content="def work(): pass",
        relevance=0.9,
        reason="Worker loop",
    )
    supplied_items = [item]
    allowed_ids = {item.evidence_id}

    # Suffix match
    f1 = Finding(
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.MEDIUM,
        title="Suffix Match",
        description="Desc",
        impact="Impact",
        recommendation="Rec",
        confidence=0.8,
        evidence_ids=["background/worker.py"],
    )
    coerce_finding_evidence_ids([f1], supplied_items, allowed_ids)
    assert f1.evidence_ids == ["ev-1111222233334444"]

    # Basename match
    f2 = Finding(
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.MEDIUM,
        title="Basename Match",
        description="Desc",
        impact="Impact",
        recommendation="Rec",
        confidence=0.8,
        evidence_ids=["worker.py"],
    )
    coerce_finding_evidence_ids([f2], supplied_items, allowed_ids)
    assert f2.evidence_ids == ["ev-1111222233334444"]


def test_coerce_drops_unresolvable_when_valid_exists() -> None:
    item = EvidenceItem(
        evidence_id="ev-aaaa5555bbbb6666",
        evidence_type=EvidenceType.SOURCE,
        path="services/auth.py",
        content="class Auth: pass",
        relevance=0.95,
        reason="Auth logic",
    )
    supplied_items = [item]
    allowed_ids = {item.evidence_id}

    finding = Finding(
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        title="Auth Bug",
        description="Desc",
        impact="Impact",
        recommendation="Rec",
        confidence=0.95,
        evidence_ids=["services/auth.py", "unresolvable/hallucinated.py", "ev-9999888877776666"],
    )

    coerce_finding_evidence_ids([finding], supplied_items, allowed_ids)

    # Only valid ID survives
    assert finding.evidence_ids == ["ev-aaaa5555bbbb6666"]


def test_coerce_leaves_unresolvable_when_no_valid_id() -> None:
    item = EvidenceItem(
        evidence_id="ev-0000111122223333",
        evidence_type=EvidenceType.SOURCE,
        path="src/index.ts",
        content="console.log('hi')",
        relevance=0.5,
        reason="Index file",
    )
    supplied_items = [item]
    allowed_ids = {item.evidence_id}

    finding = Finding(
        category=FindingCategory.CODE_QUALITY,
        severity=FindingSeverity.LOW,
        title="Formatting",
        description="Desc",
        impact="Impact",
        recommendation="Rec",
        confidence=0.5,
        evidence_ids=["totally/unknown/file.ts"],
    )

    coerce_finding_evidence_ids([finding], supplied_items, allowed_ids)

    # Remains unchanged so validator catches it
    assert finding.evidence_ids == ["totally/unknown/file.ts"]

    validator = FindingValidator()
    res = AgentResult(agent_name="code-quality", summary="sum", findings=[finding])
    with pytest.raises(FindingValidationError, match="was not supplied"):
        validator.validate(
            res,
            allowed_categories=frozenset({FindingCategory.CODE_QUALITY}),
            allowed_evidence_ids=allowed_ids,
        )


def test_coerce_captures_line_numbers_in_citations() -> None:
    item = EvidenceItem(
        evidence_id="ev-1234567890abcdef",
        evidence_type=EvidenceType.SOURCE,
        path="src/server.py",
        content="def run(): pass",
        relevance=1.0,
        reason="Server runner",
    )
    finding = Finding(
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
        title="Uncaught exception",
        description="Desc",
        impact="Crash",
        recommendation="Catch exception",
        confidence=0.9,
        evidence_ids=["src/server.py:25-40"],
    )
    coerce_finding_evidence_ids([finding], [item], {item.evidence_id})
    assert finding.evidence_ids == ["ev-1234567890abcdef"]
    assert len(finding.evidence_citations) == 1
    assert finding.evidence_citations[0].evidence_id == "ev-1234567890abcdef"
    assert finding.evidence_citations[0].line_start == 25
    assert finding.evidence_citations[0].line_end == 40
