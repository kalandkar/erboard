from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from erboard.cli import app
from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.policy import (
    FailureThreshold,
    PolicyResult,
    ReviewPolicy,
    ReviewPolicyEvaluator,
)
from erboard.reporting import FinalReviewReport, ReportFormatter, ReviewStatistics
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.execution import AgentExecutionStatus, ReviewExecution
from erboard.review.state import ReviewState
from erboard.synthesis.models import ReviewSynthesis, SynthesizedFinding

runner = CliRunner()


def _make_finding(
    id: str,
    severity: FindingSeverity,
    category: FindingCategory = FindingCategory.GENERAL,
    title: str = "Test finding",
) -> SynthesizedFinding:
    return SynthesizedFinding(
        id=id,
        finding_ids=[id],
        title=title,
        summary="Summary of finding",
        category=category,
        severity=severity,
    )


def test_no_threshold_always_passes() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.NONE)
    findings = [
        _make_finding("crit:1", FindingSeverity.CRITICAL),
        _make_finding("high:1", FindingSeverity.HIGH),
        _make_finding("med:1", FindingSeverity.MEDIUM),
    ]

    result = evaluator.evaluate(findings, policy)
    assert result.passed is True
    assert result.threshold == FailureThreshold.NONE
    assert result.fail_on == FailureThreshold.NONE
    assert result.matching_finding_ids == []


def test_exact_threshold_fails() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    findings = [
        _make_finding("high:1", FindingSeverity.HIGH, title="High finding"),
    ]

    result = evaluator.evaluate(findings, policy)
    assert result.passed is False
    assert result.matching_finding_ids == ["high:1"]


def test_lower_severity_passes() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    findings = [
        _make_finding("med:1", FindingSeverity.MEDIUM, title="Medium finding"),
        _make_finding("low:1", FindingSeverity.LOW, title="Low finding"),
    ]

    result = evaluator.evaluate(findings, policy)
    assert result.passed is True
    assert result.matching_finding_ids == []


def test_higher_severity_fails() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    findings = [
        _make_finding("crit:1", FindingSeverity.CRITICAL, title="Critical finding"),
    ]

    result = evaluator.evaluate(findings, policy)
    assert result.passed is False
    assert result.matching_finding_ids == ["crit:1"]


def test_multiple_findings_only_matching_ids_returned() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    f_crit = _make_finding("crit:1", FindingSeverity.CRITICAL, title="Critical")
    f_high = _make_finding("high:1", FindingSeverity.HIGH, title="High")
    f_med = _make_finding("med:1", FindingSeverity.MEDIUM, title="Medium")
    f_low = _make_finding("low:1", FindingSeverity.LOW, title="Low")

    result = evaluator.evaluate([f_med, f_high, f_crit, f_low], policy)
    assert result.passed is False
    assert set(result.matching_finding_ids) == {"crit:1", "high:1"}


def test_empty_findings_always_passes() -> None:
    evaluator = ReviewPolicyEvaluator()
    for threshold in [
        FailureThreshold.NONE,
        FailureThreshold.LOW,
        FailureThreshold.MEDIUM,
        FailureThreshold.HIGH,
        FailureThreshold.CRITICAL,
    ]:
        policy = ReviewPolicy(fail_on=threshold)
        result = evaluator.evaluate([], policy)
        assert result.passed is True
        assert result.matching_finding_ids == []


def test_determinism() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.MEDIUM)
    findings = [
        _make_finding("f1", FindingSeverity.HIGH),
        _make_finding("f2", FindingSeverity.LOW),
        _make_finding("f3", FindingSeverity.MEDIUM),
    ]

    res1 = evaluator.evaluate(findings, policy)
    res2 = evaluator.evaluate(findings, policy)
    assert res1.model_dump() == res2.model_dump()


def test_policy_does_not_mutate_findings() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.HIGH)
    findings = [
        _make_finding("f1", FindingSeverity.HIGH),
        _make_finding("f2", FindingSeverity.LOW),
    ]
    snapshot = deepcopy(findings)

    evaluator.evaluate(findings, policy)
    assert findings == snapshot


def test_category_independent_severity() -> None:
    evaluator = ReviewPolicyEvaluator()
    policy = ReviewPolicy(fail_on=FailureThreshold.CRITICAL)

    sec_high = _make_finding("sec:1", FindingSeverity.HIGH, category=FindingCategory.SECURITY)
    result = evaluator.evaluate([sec_high], policy)
    assert result.passed is True
    assert result.matching_finding_ids == []


def test_report_formatter_with_passed_policy() -> None:
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[],
        statistics=ReviewStatistics(
            agents_executed=5,
            raw_findings=0,
            consolidated_findings=0,
            themes=0,
        ),
        policy=PolicyResult(
            passed=True,
            threshold=FailureThreshold.HIGH,
            matching_finding_ids=[],
            message="Policy passed",
        ),
    )
    formatter = ReportFormatter()
    terminal_output = formatter.format_terminal(report)

    assert "Review Policy" in terminal_output
    assert "Threshold: HIGH" in terminal_output
    assert "Status:    PASSED" in terminal_output
    assert "0 findings meet the configured threshold." in terminal_output

    json_output = formatter.format_json(report)
    data = json.loads(json_output)
    assert "policy" in data
    assert data["policy"]["fail_on"] == "high"
    assert data["policy"]["passed"] is True
    assert data["policy"]["matching_finding_ids"] == []


def test_report_formatter_with_failed_policy() -> None:
    finding = _make_finding(
        "rel:1",
        FindingSeverity.HIGH,
        FindingCategory.RELIABILITY,
        "Missing timeout",
    )
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=5,
            raw_findings=1,
            consolidated_findings=1,
            themes=0,
        ),
        policy=PolicyResult(
            passed=False,
            threshold=FailureThreshold.HIGH,
            matching_finding_ids=["rel:1"],
            message="Policy failed",
        ),
    )
    formatter = ReportFormatter()
    terminal_output = formatter.format_terminal(report)

    assert "Review Policy" in terminal_output
    assert "Threshold: HIGH" in terminal_output
    assert "Status:    FAILED" in terminal_output
    assert "1 finding meets the configured threshold." in terminal_output
    assert "- [HIGH] Missing timeout (rel:1)" in terminal_output

    json_output = formatter.format_json(report)
    data = json.loads(json_output)
    assert "policy" in data
    assert data["policy"]["fail_on"] == "high"
    assert data["policy"]["passed"] is False
    assert data["policy"]["matching_finding_ids"] == ["rel:1"]


def _mock_state_with_finding(repository_path: Path, severity: FindingSeverity) -> ReviewState:
    now = datetime.now(UTC)
    intel = RepositoryIntelligence(
        repository_path=str(repository_path),
        repository_name=repository_path.name,
    )
    state = ReviewState(repository=intel)
    state.execution = ReviewExecution(
        repository_name=intel.repository_name,
        repository_path=str(repository_path),
        provider="gemini",
        model="gemini-3.1-flash-lite",
        started_at=now,
        completed_at=now,
        duration_ms=10.0,
        status=AgentExecutionStatus.COMPLETED,
    )
    finding = _make_finding("f:1", severity, title="Test finding")
    state.synthesis = ReviewSynthesis(
        findings=[finding],
        themes=[],
        executive_summary="Review complete",
    )
    return state


def test_cli_fail_on_high_passes_when_only_medium(tmp_path: Path) -> None:
    mock_state = _mock_state_with_finding(tmp_path, FindingSeverity.MEDIUM)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high"],
        )

        assert result.exit_code == 0
        assert "Threshold: HIGH" in result.stdout
        assert "Status:    PASSED" in result.stdout


def test_cli_fail_on_high_fails_when_high_finding(tmp_path: Path) -> None:
    mock_state = _mock_state_with_finding(tmp_path, FindingSeverity.HIGH)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high"],
        )

        assert result.exit_code == 1
        assert "Threshold: HIGH" in result.stdout
        assert "Status:    FAILED" in result.stdout
        assert "1 finding meets the configured threshold." in result.stdout


def test_cli_fail_on_critical_passes_when_high_finding(tmp_path: Path) -> None:
    mock_state = _mock_state_with_finding(tmp_path, FindingSeverity.HIGH)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "critical"],
        )

        assert result.exit_code == 0
        assert "Threshold: CRITICAL" in result.stdout
        assert "Status:    PASSED" in result.stdout


def test_cli_default_fail_on_none_passes_even_with_critical(tmp_path: Path) -> None:
    mock_state = _mock_state_with_finding(tmp_path, FindingSeverity.CRITICAL)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code == 0
        assert "Review Policy" not in result.stdout


def test_cli_fail_on_json_output(tmp_path: Path) -> None:
    mock_state = _mock_state_with_finding(tmp_path, FindingSeverity.HIGH)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high", "--format", "json"],
        )

        assert result.exit_code == 1
        payload = json.loads(result.stdout)
        assert "policy" in payload
        assert payload["policy"]["fail_on"] == "high"
        assert payload["policy"]["passed"] is False
        assert payload["policy"]["matching_finding_ids"] == ["f:1"]
