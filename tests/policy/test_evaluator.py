from __future__ import annotations

from copy import deepcopy

import pytest

from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.policy.evaluator import ReviewPolicyEvaluator
from erboard.policy.models import FailureThreshold, PolicyResult, ReviewPolicy
from erboard.synthesis.models import SynthesizedFinding


def _make_finding(
    id: str,
    severity: FindingSeverity,
    category: FindingCategory = FindingCategory.GENERAL,
    title: str = "Test finding",
    finding_ids: list[str] | None = None,
) -> SynthesizedFinding:
    return SynthesizedFinding(
        id=id,
        finding_ids=finding_ids if finding_ids is not None else [id],
        title=title,
        summary=f"Summary of {title}",
        category=category,
        severity=severity,
    )


@pytest.mark.parametrize(
    ("threshold", "severity", "expected_fail"),
    [
        # NONE: quality gate disabled, always passes
        (FailureThreshold.NONE, FindingSeverity.INFO, False),
        (FailureThreshold.NONE, FindingSeverity.LOW, False),
        (FailureThreshold.NONE, FindingSeverity.MEDIUM, False),
        (FailureThreshold.NONE, FindingSeverity.HIGH, False),
        (FailureThreshold.NONE, FindingSeverity.CRITICAL, False),
        # INFO: fails on INFO+
        (FailureThreshold.INFO, FindingSeverity.INFO, True),
        (FailureThreshold.INFO, FindingSeverity.LOW, True),
        (FailureThreshold.INFO, FindingSeverity.MEDIUM, True),
        (FailureThreshold.INFO, FindingSeverity.HIGH, True),
        (FailureThreshold.INFO, FindingSeverity.CRITICAL, True),
        # LOW: fails on LOW+
        (FailureThreshold.LOW, FindingSeverity.INFO, False),
        (FailureThreshold.LOW, FindingSeverity.LOW, True),
        (FailureThreshold.LOW, FindingSeverity.MEDIUM, True),
        (FailureThreshold.LOW, FindingSeverity.HIGH, True),
        (FailureThreshold.LOW, FindingSeverity.CRITICAL, True),
        # MEDIUM: fails on MEDIUM+
        (FailureThreshold.MEDIUM, FindingSeverity.INFO, False),
        (FailureThreshold.MEDIUM, FindingSeverity.LOW, False),
        (FailureThreshold.MEDIUM, FindingSeverity.MEDIUM, True),
        (FailureThreshold.MEDIUM, FindingSeverity.HIGH, True),
        (FailureThreshold.MEDIUM, FindingSeverity.CRITICAL, True),
        # HIGH: fails on HIGH+
        (FailureThreshold.HIGH, FindingSeverity.INFO, False),
        (FailureThreshold.HIGH, FindingSeverity.LOW, False),
        (FailureThreshold.HIGH, FindingSeverity.MEDIUM, False),
        (FailureThreshold.HIGH, FindingSeverity.HIGH, True),
        (FailureThreshold.HIGH, FindingSeverity.CRITICAL, True),
        # CRITICAL: fails only on CRITICAL
        (FailureThreshold.CRITICAL, FindingSeverity.INFO, False),
        (FailureThreshold.CRITICAL, FindingSeverity.LOW, False),
        (FailureThreshold.CRITICAL, FindingSeverity.MEDIUM, False),
        (FailureThreshold.CRITICAL, FindingSeverity.HIGH, False),
        (FailureThreshold.CRITICAL, FindingSeverity.CRITICAL, True),
    ],
)
def test_threshold_semantics(
    threshold: FailureThreshold,
    severity: FindingSeverity,
    expected_fail: bool,
) -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=threshold)
    finding = _make_finding("f1", severity)

    result = evaluator.evaluate([finding], policy)

    assert result.passed == (not expected_fail)
    assert result.threshold == threshold
    assert result.fail_on == threshold
    if expected_fail:
        assert result.matching_finding_ids == ["f1"]
        assert "Policy failed" in result.message
    else:
        assert result.matching_finding_ids == []
        assert "Policy passed" in result.message


@pytest.mark.parametrize(
    ("threshold", "matching_severity", "below_severity"),
    [
        (FailureThreshold.INFO, FindingSeverity.INFO, None),
        (FailureThreshold.LOW, FindingSeverity.LOW, FindingSeverity.INFO),
        (FailureThreshold.MEDIUM, FindingSeverity.MEDIUM, FindingSeverity.LOW),
        (FailureThreshold.HIGH, FindingSeverity.HIGH, FindingSeverity.MEDIUM),
        (FailureThreshold.CRITICAL, FindingSeverity.CRITICAL, FindingSeverity.HIGH),
    ],
)
def test_threshold_boundary_precision(
    threshold: FailureThreshold,
    matching_severity: FindingSeverity,
    below_severity: FindingSeverity | None,
) -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=threshold)

    # threshold == severity -> FAIL
    match_finding = _make_finding("f_match", matching_severity)
    match_result = evaluator.evaluate([match_finding], policy)
    assert match_result.passed is False
    assert match_result.matching_finding_ids == ["f_match"]

    # severity immediately below threshold -> PASS
    if below_severity is not None:
        below_finding = _make_finding("f_below", below_severity)
        below_result = evaluator.evaluate([below_finding], policy)
        assert below_result.passed is True
        assert below_result.matching_finding_ids == []


def test_mixed_severity_policy_evaluation() -> None:
    evaluator = ReviewPolicyEvaluator()
    findings = [
        _make_finding("info:1", FindingSeverity.INFO),
        _make_finding("low:1", FindingSeverity.LOW),
        _make_finding("med:1", FindingSeverity.MEDIUM),
        _make_finding("high:1", FindingSeverity.HIGH),
        _make_finding("crit:1", FindingSeverity.CRITICAL),
    ]

    # --fail-on high: contains exactly HIGH and CRITICAL
    res_high = evaluator.evaluate(findings, ReviewPolicy(fail_on=FailureThreshold.HIGH))
    assert res_high.passed is False
    assert res_high.matching_finding_ids == ["high:1", "crit:1"]
    assert "2 findings meet or exceed" in res_high.message

    # --fail-on medium: contains MEDIUM, HIGH, CRITICAL
    res_med = evaluator.evaluate(findings, ReviewPolicy(fail_on=FailureThreshold.MEDIUM))
    assert res_med.passed is False
    assert res_med.matching_finding_ids == ["med:1", "high:1", "crit:1"]
    assert "3 findings meet or exceed" in res_med.message

    # --fail-on low: contains LOW, MEDIUM, HIGH, CRITICAL
    res_low = evaluator.evaluate(findings, ReviewPolicy(fail_on=FailureThreshold.LOW))
    assert res_low.passed is False
    assert res_low.matching_finding_ids == ["low:1", "med:1", "high:1", "crit:1"]
    assert "4 findings meet or exceed" in res_low.message

    # --fail-on info: contains all 5 findings
    res_info = evaluator.evaluate(findings, ReviewPolicy(fail_on=FailureThreshold.INFO))
    assert res_info.passed is False
    assert res_info.matching_finding_ids == ["info:1", "low:1", "med:1", "high:1", "crit:1"]
    assert "5 findings meet or exceed" in res_info.message

    # --fail-on critical: contains only CRITICAL
    res_crit = evaluator.evaluate(findings, ReviewPolicy(fail_on=FailureThreshold.CRITICAL))
    assert res_crit.passed is False
    assert res_crit.matching_finding_ids == ["crit:1"]
    assert "1 finding meet or exceed" in res_crit.message

    # --fail-on none: passes and empty
    res_none = evaluator.evaluate(findings, ReviewPolicy(fail_on=FailureThreshold.NONE))
    assert res_none.passed is True
    assert res_none.matching_finding_ids == []
    assert "no failure threshold configured" in res_none.message


def test_policy_evaluation_is_immutable() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    findings = [
        SynthesizedFinding(
            id="arch:1",
            finding_ids=["arch:1", "perf:2"],
            title="Database bottleneck",
            summary="Connection pool exhausted",
            category=FindingCategory.ARCHITECTURE,
            severity=FindingSeverity.HIGH,
            confidence=0.85,
            evidence_ids=["ev-1234"],
            evidence=["src/db.py:20-30"],
        ),
        SynthesizedFinding(
            id="code:1",
            finding_ids=["code:1"],
            title="Unused variable",
            summary="Variable x is not used",
            category=FindingCategory.CODE_QUALITY,
            severity=FindingSeverity.LOW,
            confidence=0.95,
            evidence_ids=["ev-5678"],
            evidence=["src/main.py:10"],
        ),
    ]
    snapshot = deepcopy(findings)

    result = evaluator.evaluate(findings, policy)

    assert result.passed is False
    assert result.matching_finding_ids == ["arch:1"]
    assert findings == snapshot
    for orig, curr in zip(snapshot, findings, strict=True):
        assert orig.severity == curr.severity
        assert orig.priority == curr.priority
        assert orig.confidence == curr.confidence
        assert orig.evidence_ids == curr.evidence_ids
        assert orig.evidence == curr.evidence
        assert orig.finding_ids == curr.finding_ids
        assert orig.id == curr.id
        assert orig.title == curr.title
        assert orig.summary == curr.summary


@pytest.mark.parametrize(
    "category",
    [
        FindingCategory.SECURITY,
        FindingCategory.RELIABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.ARCHITECTURE,
        FindingCategory.CODE_QUALITY,
        FindingCategory.MAINTAINABILITY,
        FindingCategory.API,
        FindingCategory.SCALABILITY,
        FindingCategory.DISTRIBUTED_SYSTEMS,
        FindingCategory.EVENT_DRIVEN_SYSTEMS,
    ],
)
def test_policy_independent_of_category(category: FindingCategory) -> None:
    evaluator = ReviewPolicyEvaluator()
    policy_high = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    policy_crit = ReviewPolicy(fail_on=FailureThreshold.CRITICAL)

    finding = _make_finding(f"{category.value}:1", FindingSeverity.HIGH, category=category)

    # All HIGH findings fail --fail-on high regardless of category
    res_high = evaluator.evaluate([finding], policy_high)
    assert res_high.passed is False
    assert res_high.matching_finding_ids == [f"{category.value}:1"]

    # All HIGH findings pass --fail-on critical regardless of category
    res_crit = evaluator.evaluate([finding], policy_crit)
    assert res_crit.passed is True
    assert res_crit.matching_finding_ids == []


def test_finding_identifier_extraction_and_provenance() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)

    # 1. Synthesized finding with explicit id
    f1 = SynthesizedFinding(
        id="syn:1",
        finding_ids=["src:1", "src:2"],
        title="Synthesized Finding",
        summary="Summary",
        severity=FindingSeverity.HIGH,
    )
    # 2. Finding with finding_ids and id=None
    f2 = SynthesizedFinding(
        id=None,
        finding_ids=["sec:1"],
        title="Security Finding",
        summary="Summary",
        severity=FindingSeverity.HIGH,
    )
    # 3. Finding with no id and no finding_ids
    f3 = SynthesizedFinding(
        id=None,
        finding_ids=[],
        title="Fallback Title",
        summary="Summary",
        severity=FindingSeverity.HIGH,
    )

    result = evaluator.evaluate([f1, f2, f3], policy)
    assert result.passed is False
    assert result.matching_finding_ids == ["syn:1", "sec:1", "Fallback Title"]


def test_evaluator_determinism() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.MEDIUM)
    findings = [
        _make_finding("f1", FindingSeverity.CRITICAL),
        _make_finding("f2", FindingSeverity.INFO),
        _make_finding("f3", FindingSeverity.HIGH),
        _make_finding("f4", FindingSeverity.MEDIUM),
    ]

    res1 = evaluator.evaluate(findings, policy)
    res2 = evaluator.evaluate(findings, policy)

    assert res1.passed == res2.passed
    assert res1.threshold == res2.threshold
    assert res1.fail_on == res2.fail_on
    assert res1.matching_finding_ids == res2.matching_finding_ids
    assert res1.message == res2.message
    assert res1.model_dump() == res2.model_dump()


def test_empty_findings_pass_all_thresholds() -> None:
    evaluator = ReviewPolicyEvaluator()
    for threshold in FailureThreshold:
        result = evaluator.evaluate([], ReviewPolicy(fail_on=threshold))
        assert result.passed is True
        assert result.matching_finding_ids == []


def test_policy_evaluator_is_pure_computation() -> None:
    """Verify ReviewPolicyEvaluator produces PolicyResult without OS or exit-code side effects."""
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    findings = [_make_finding("f1", FindingSeverity.HIGH)]
    result = evaluator.evaluate(findings, policy)
    assert isinstance(result, PolicyResult)
    assert result.passed is False
    assert not hasattr(result, "exit_code")
