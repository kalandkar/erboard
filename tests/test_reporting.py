from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from erb.core.agent import AgentResult
from erb.core.findings import Finding, FindingCategory, FindingSeverity
from erb.policy.models import FailureThreshold, PolicyResult
from erb.reporting import (
    DIVIDER,
    FinalReviewReport,
    OutputFormat,
    ReportFormatter,
    ReviewStatistics,
)
from erb.repository.intelligence import RepositoryIntelligence
from erb.review.execution import AgentExecution, AgentExecutionStatus, ReviewExecution
from erb.review.state import ReviewState
from erb.synthesis.models import ReviewSynthesis, ReviewTheme, SynthesizedFinding


def test_empty_report() -> None:
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Everything looks clean.",
        themes=[],
        findings=[],
        statistics=ReviewStatistics(
            agents_executed=5,
            raw_findings=0,
            consolidated_findings=0,
            themes=0,
        ),
        duration_seconds=1.23,
    )
    formatter = ReportFormatter()

    terminal_output = formatter.format_terminal(report)
    assert "Engineering Review Board" in terminal_output
    assert DIVIDER in terminal_output
    assert "Repository: test-repo" in terminal_output
    assert "Agents:     5" in terminal_output
    assert "Duration:   1.23s" in terminal_output
    assert "Everything looks clean." in terminal_output
    assert "No key themes identified." in terminal_output
    assert "No findings identified." in terminal_output
    assert "Raw findings:          0" in terminal_output
    assert "Consolidated findings: 0" in terminal_output
    assert "Themes:                 0" in terminal_output

    json_output = formatter.format_json(report)
    data = json.loads(json_output)
    assert data["repository"] == "test-repo"
    assert data["summary"] == "Everything looks clean."
    assert data["themes"] == []
    assert data["findings"] == []
    assert data["statistics"]["agents_executed"] == 5
    assert data["statistics"]["raw_findings"] == 0
    assert data["statistics"]["consolidated_findings"] == 0
    assert data["statistics"]["themes"] == 0
    assert data["duration_seconds"] == 1.23


def test_single_finding() -> None:
    finding = SynthesizedFinding(
        finding_ids=["reliability:1", "ai-llm-engineering:2"],
        title="Missing timeout on external model requests",
        summary="The external request does not configure a timeout.",
        impact="May hang indefinitely under high load.",
        recommendation="Configure an explicit timeout appropriate for the operation.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
        evidence=["src/erb/llm/client.py:84-91"],
    )
    report = FinalReviewReport(
        repository="engineering-review-board",
        executive_summary="Review identified operational concerns.",
        themes=[
            ReviewTheme(
                title="Error handling and recovery",
                summary="Theme description",
                finding_ids=["reliability:1"],
            )
        ],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=19,
            raw_findings=2,
            consolidated_findings=1,
            themes=1,
        ),
        duration_seconds=31.25,
    )
    formatter = ReportFormatter()
    terminal_output = formatter.format_terminal(report)

    assert "[HIGH | P1 | 100%] Missing timeout on external model requests" in terminal_output
    assert "Category:    reliability" in terminal_output
    assert "Sources:     reliability:1, ai-llm-engineering:2" in terminal_output
    assert "src/erb/llm/client.py:84-91" in terminal_output
    assert "The external request does not configure a timeout." in terminal_output
    rec_text = "Recommendation: Configure an explicit timeout appropriate for the operation."
    assert rec_text in terminal_output
    assert "1. Error handling and recovery" in terminal_output


def test_multiple_findings_deterministic_ordering() -> None:
    f_low = SynthesizedFinding(
        finding_ids=["general:1"],
        title="Zeta low finding",
        summary="Low summary",
        category=FindingCategory.GENERAL,
        severity=FindingSeverity.LOW,
    )
    f_critical = SynthesizedFinding(
        finding_ids=["security:1"],
        title="SQL injection risk",
        summary="Critical summary",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    f_high_rel = SynthesizedFinding(
        finding_ids=["reliability:1"],
        title="Timeout issue",
        summary="High summary",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    f_high_arch = SynthesizedFinding(
        finding_ids=["architecture:1"],
        title="Circular dependency",
        summary="High arch summary",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
    )
    f_med = SynthesizedFinding(
        finding_ids=["performance:1"],
        title="Unindexed query",
        summary="Medium summary",
        category=FindingCategory.PERFORMANCE,
        severity=FindingSeverity.MEDIUM,
    )

    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Multi finding summary.",
        themes=[],
        findings=[f_low, f_critical, f_high_rel, f_high_arch, f_med],
        statistics=ReviewStatistics(
            agents_executed=5,
            raw_findings=5,
            consolidated_findings=5,
            themes=0,
        ),
    )
    formatter = ReportFormatter()

    output1 = formatter.format_terminal(report)
    output2 = formatter.format_terminal(report)
    assert output1 == output2

    pos_critical = output1.find("[CRITICAL | P0 | 100%] SQL injection risk")
    pos_high_arch = output1.find("[HIGH | P1 | 100%] Circular dependency")
    pos_high_rel = output1.find("[HIGH | P1 | 100%] Timeout issue")
    pos_med = output1.find("[MEDIUM | P2 | 100%] Unindexed query")
    pos_low = output1.find("[LOW | P3 | 100%] Zeta low finding")

    assert pos_critical < pos_high_arch < pos_high_rel < pos_med < pos_low

    json_output1 = formatter.format_json(report)
    json_output2 = formatter.format_json(report)
    assert json_output1 == json_output2

    data = json.loads(json_output1)
    titles = [f["title"] for f in data["findings"]]
    assert titles == [
        "SQL injection risk",
        "Circular dependency",
        "Timeout issue",
        "Unindexed query",
        "Zeta low finding",
    ]


def test_json_validity() -> None:
    theme = ReviewTheme(
        title="Validation boundaries",
        summary="Theme summary",
        finding_ids=["arch:1"],
    )
    finding = SynthesizedFinding(
        finding_ids=["arch:1"],
        title="Missing input validation",
        summary="Input not sanitized.",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
    )
    report = FinalReviewReport(
        repository="my-repo",
        summary="A concise summary.",
        themes=[theme],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=10,
            raw_findings=1,
            consolidated_findings=1,
            themes=1,
        ),
    )
    formatter = ReportFormatter()
    raw_json = formatter.format_json(report)

    parsed = json.loads(raw_json)
    assert parsed["repository"] == "my-repo"
    assert parsed["summary"] == "A concise summary."
    assert len(parsed["themes"]) == 1
    assert parsed["themes"][0]["title"] == "Validation boundaries"
    assert len(parsed["findings"]) == 1
    assert parsed["findings"][0]["title"] == "Missing input validation"
    assert parsed["statistics"]["agents_executed"] == 10
    assert parsed["statistics"]["raw_findings"] == 1
    assert parsed["statistics"]["consolidated_findings"] == 1
    assert parsed["statistics"]["themes"] == 1


def test_special_characters_preservation() -> None:
    special_title = "<Security & Privacy> \"Risk\" 'alert' & [custom] \u26a0\ufe0f"
    special_summary = 'Encountered <xml> tag & "quotes" with Unicode: \u2764 and &amp;'
    special_rec = "Use <safe> parser & 'escape' \"strictly\""
    special_evidence = "src/modules/<special>&/app.py:10-25"

    finding = SynthesizedFinding(
        finding_ids=["security:1"],
        title=special_title,
        summary=special_summary,
        recommendation=special_rec,
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
        evidence=[special_evidence],
    )
    report = FinalReviewReport(
        repository="special-characters-repo",
        executive_summary='Summary with <brackets> & "quotes" and \u26a0\ufe0f',
        themes=[
            ReviewTheme(
                title="Special & <Theme>",
                summary="Theme summary",
                finding_ids=["security:1"],
            )
        ],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=1,
            raw_findings=1,
            consolidated_findings=1,
            themes=1,
        ),
    )
    formatter = ReportFormatter()

    terminal_output = formatter.format_terminal(report)
    assert special_title in terminal_output
    assert special_summary in terminal_output
    assert special_rec in terminal_output
    assert special_evidence in terminal_output
    assert 'Summary with <brackets> & "quotes" and \u26a0\ufe0f' in terminal_output
    assert "Special & <Theme>" in terminal_output

    json_output = formatter.format_json(report)
    data = json.loads(json_output)
    assert data["findings"][0]["title"] == special_title
    assert data["findings"][0]["summary"] == special_summary
    assert data["findings"][0]["recommendation"] == special_rec
    assert data["findings"][0]["evidence"] == [special_evidence]
    assert data["themes"][0]["title"] == "Special & <Theme>"


def test_evidence_paths_and_line_ranges() -> None:
    evidence_items = [
        "src/erb/llm/client.py:84-91",
        "tests/fixtures/config.json:1-15",
    ]
    finding = SynthesizedFinding(
        finding_ids=["reliability:1"],
        title="Connection leak",
        summary="Connection not closed.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.MEDIUM,
        evidence=evidence_items,
    )
    report = FinalReviewReport(
        repository="evidence-repo",
        executive_summary="Evidence summary.",
        themes=[],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=2,
            raw_findings=1,
            consolidated_findings=1,
            themes=0,
        ),
    )
    formatter = ReportFormatter()
    terminal_output = formatter.format_terminal(report)

    for item in evidence_items:
        assert item in terminal_output

    json_output = formatter.format_json(report)
    data = json.loads(json_output)
    assert data["findings"][0]["evidence"] == evidence_items


def test_no_mutation() -> None:
    f_low = SynthesizedFinding(
        finding_ids=["b:1"],
        title="B finding",
        summary="B summary",
        category=FindingCategory.GENERAL,
        severity=FindingSeverity.LOW,
    )
    f_high = SynthesizedFinding(
        finding_ids=["a:1"],
        title="A finding",
        summary="A summary",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
    )
    theme_z = ReviewTheme(
        title="Z Theme",
        summary="Z",
        finding_ids=["b:1"],
    )
    theme_a = ReviewTheme(
        title="A Theme",
        summary="A",
        finding_ids=["a:1"],
    )

    report = FinalReviewReport(
        repository="immutability-repo",
        executive_summary="Original summary",
        themes=[theme_z, theme_a],
        findings=[f_low, f_high],
        statistics=ReviewStatistics(
            agents_executed=2,
            raw_findings=2,
            consolidated_findings=2,
            themes=2,
        ),
    )

    findings_snapshot = deepcopy(report.findings)
    themes_snapshot = deepcopy(report.themes)

    formatter = ReportFormatter()
    formatter.format_terminal(report)

    assert report.findings == findings_snapshot
    assert report.themes == themes_snapshot

    formatter.format_json(report)

    assert report.findings == findings_snapshot
    assert report.themes == themes_snapshot


def test_format_dispatch() -> None:
    report = FinalReviewReport(
        repository="dispatch-repo",
        executive_summary="Dispatch summary",
        themes=[],
        findings=[],
        statistics=ReviewStatistics(
            agents_executed=1,
            raw_findings=0,
            consolidated_findings=0,
            themes=0,
        ),
    )
    formatter = ReportFormatter()

    term_enum = formatter.format(report, OutputFormat.TERMINAL)
    assert "Engineering Review Board" in term_enum

    term_str = formatter.format(report, "terminal")
    assert term_str == term_enum

    json_enum = formatter.format(report, OutputFormat.JSON)
    assert json.loads(json_enum)["repository"] == "dispatch-repo"

    json_str = formatter.format(report, "json")
    assert json_str == json_enum


def test_from_review_state() -> None:
    now = datetime.now(UTC)
    intel = RepositoryIntelligence(
        repository_path="/tmp/test-repo",
        repository_name="test-repo",
    )
    state = ReviewState(repository=intel)

    f1 = Finding(
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
        title="Missing timeout",
        description="External call missing timeout",
        impact="Hangs",
        recommendation="Add timeout",
        confidence=0.9,
        evidence_ids=["ev-1234567890abcdef"],
    )
    result = AgentResult(
        agent_name="reliability",
        summary="Reliability check completed",
        findings=[f1],
    )
    state.add_result(result)
    state.execution = ReviewExecution(
        repository_name="test-repo",
        repository_path="/tmp/test-repo",
        provider="gemini",
        model="gemini-3.1-flash-lite",
        started_at=now,
        completed_at=now,
        duration_ms=2500.0,
        status=AgentExecutionStatus.COMPLETED,
        agents=[
            AgentExecution(
                agent_name="reliability",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=1,
                result=result,
            ),
            AgentExecution(
                agent_name="security",
                status=AgentExecutionStatus.SKIPPED,
                finding_count=0,
            ),
        ],
    )

    state.synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["reliability:1"],
                title="Missing timeout",
                summary="External call missing timeout",
                category=FindingCategory.RELIABILITY,
                severity=FindingSeverity.HIGH,
                recommendation="Add timeout",
                evidence=["src/client.py:10-20"],
            )
        ],
        themes=[
            ReviewTheme(
                title="Operational resilience",
                summary="Resilience summary",
                finding_ids=["reliability:1"],
            )
        ],
        executive_summary="Review complete.",
    )

    final_report = FinalReviewReport.from_review_state(state)
    assert final_report.repository == "test-repo"
    assert final_report.executive_summary == "Review complete."
    assert final_report.duration_seconds == 2.5
    assert final_report.statistics.agents_executed == 1
    assert final_report.statistics.raw_findings == 1
    assert final_report.statistics.consolidated_findings == 1
    assert final_report.statistics.themes == 1


def test_terminal_exposes_severity_priority_confidence() -> None:
    finding = SynthesizedFinding(
        finding_ids=["security:1"],
        title="Confirmed security issue",
        summary="Concrete issue.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        confidence=0.95,
        evidence_ids=["ev-1234567890abcdef"],
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding],
    )
    formatter = ReportFormatter()
    output = formatter.format_terminal(report)

    assert "CRITICAL" in output
    assert "P0" in output
    assert "95%" in output
    assert "security" in output
    assert "security:1" in output
    assert "ev-1234567890abcdef" in output


def test_json_exposes_all_finding_metadata() -> None:
    finding = SynthesizedFinding(
        finding_ids=["security:1"],
        title="Confirmed security issue",
        summary="Concrete issue.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        confidence=0.95,
        evidence_ids=["ev-1234567890abcdef"],
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding],
    )
    formatter = ReportFormatter()
    raw_json = formatter.format_json(report)
    data = json.loads(raw_json)

    assert data["findings"][0]["category"] == "security"
    assert data["findings"][0]["severity"] == "critical"
    assert data["findings"][0]["priority"] == "p0"
    assert data["findings"][0]["confidence"] == 0.95
    assert data["findings"][0]["finding_ids"] == ["security:1"]
    assert data["findings"][0]["evidence_ids"] == ["ev-1234567890abcdef"]


def test_terminal_and_json_use_same_priority() -> None:
    finding = SynthesizedFinding(
        finding_ids=["security:1"],
        title="Critical finding with moderate confidence",
        summary="Potential issue.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        confidence=0.55,
        evidence_ids=["ev-1234567890abcdef"],
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding],
    )
    formatter = ReportFormatter()
    term_out = formatter.format_terminal(report)
    json_out = formatter.format_json(report)
    data = json.loads(json_out)

    assert "P1" in term_out
    assert data["findings"][0]["priority"] == "p1"


def test_confidence_numeric_in_json() -> None:
    finding = SynthesizedFinding(
        finding_ids=["security:1"],
        title="Issue",
        summary="Summary",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
        confidence=0.90,
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding],
    )
    formatter = ReportFormatter()
    raw_json = formatter.format_json(report)
    data = json.loads(raw_json)

    assert data["findings"][0]["confidence"] == 0.90
    assert isinstance(data["findings"][0]["confidence"], float)
    assert data["findings"][0]["confidence"] != "90%"


def test_provenance_survives_reporting() -> None:
    finding = SynthesizedFinding(
        finding_ids=[
            "architecture:1",
            "maintainability:2",
        ],
        title="Cross-cutting issue",
        summary="Summary",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
        confidence=0.85,
        evidence_ids=[
            "ev-1234567890abcdef",
            "ev-91a8c2d4e5f60718",
        ],
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding],
    )
    formatter = ReportFormatter()
    raw_json = formatter.format_json(report)
    data = json.loads(raw_json)

    assert data["findings"][0]["finding_ids"] == [
        "architecture:1",
        "maintainability:2",
    ]
    assert data["findings"][0]["evidence_ids"] == [
        "ev-1234567890abcdef",
        "ev-91a8c2d4e5f60718",
    ]


def test_deterministic_output() -> None:
    finding1 = SynthesizedFinding(
        finding_ids=["security:1"],
        title="Finding 1",
        summary="Summary 1",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
        confidence=0.9,
    )
    finding2 = SynthesizedFinding(
        finding_ids=["architecture:1"],
        title="Finding 2",
        summary="Summary 2",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.MEDIUM,
        confidence=0.8,
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding1, finding2],
    )
    formatter = ReportFormatter()

    output1 = formatter.format_terminal(report)
    output2 = formatter.format_terminal(report)
    assert output1 == output2

    json1 = formatter.format_json(report)
    json2 = formatter.format_json(report)
    assert json1 == json2


def test_low_confidence_critical_finding() -> None:
    finding = SynthesizedFinding(
        finding_ids=["security:1"],
        title="Potential RCE",
        summary="Unconfirmed remote code execution vulnerability.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        confidence=0.55,
    )
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Summary",
        findings=[finding],
    )
    formatter = ReportFormatter()
    term_out = formatter.format_terminal(report)

    assert "CRITICAL | P1 | 55%" in term_out
    assert "CRITICAL | P0 | 55%" not in term_out


def test_report_terminal_policy_passed() -> None:
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[],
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


def test_report_terminal_policy_failed() -> None:
    finding = SynthesizedFinding(
        id="rel:1",
        finding_ids=["rel:1"],
        title="Missing timeout",
        summary="Summary of timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[finding],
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


def test_report_terminal_policy_none_omits_section() -> None:
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[],
        policy=PolicyResult(
            passed=True,
            threshold=FailureThreshold.NONE,
            matching_finding_ids=[],
            message="Policy passed: no failure threshold configured.",
        ),
    )
    formatter = ReportFormatter()
    terminal_output = formatter.format_terminal(report)

    assert "Review Policy" not in terminal_output


def test_report_json_policy_contract() -> None:
    finding1 = SynthesizedFinding(
        id="sec:1",
        finding_ids=["sec:1"],
        title="Security finding",
        summary="Summary",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )
    finding2 = SynthesizedFinding(
        id="rel:2",
        finding_ids=["rel:2"],
        title="Reliability finding",
        summary="Summary",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.CRITICAL,
    )
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[finding1, finding2],
        policy=PolicyResult(
            passed=False,
            threshold=FailureThreshold.HIGH,
            matching_finding_ids=["sec:1", "rel:2"],
            message="Policy failed",
        ),
    )
    formatter = ReportFormatter()
    raw_json = formatter.format_json(report)
    data = json.loads(raw_json)

    assert "policy" in data
    assert data["policy"] == {
        "fail_on": "high",
        "matching_finding_ids": ["sec:1", "rel:2"],
        "passed": False,
    }


def test_report_policy_formatting_determinism() -> None:
    finding = SynthesizedFinding(
        id="sec:1",
        finding_ids=["sec:1"],
        title="Security finding",
        summary="Summary",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )
    report = FinalReviewReport(
        repository="test-repo",
        summary="Summary",
        findings=[finding],
        policy=PolicyResult(
            passed=False,
            threshold=FailureThreshold.HIGH,
            matching_finding_ids=["sec:1"],
            message="Policy failed",
        ),
    )
    formatter = ReportFormatter()

    term1 = formatter.format_terminal(report)
    term2 = formatter.format_terminal(report)
    assert term1 == term2

    json1 = formatter.format_json(report)
    json2 = formatter.format_json(report)
    assert json1 == json2


def test_report_filtering_respects_selected_scope() -> None:
    finding_arch = SynthesizedFinding(
        id="arch:1",
        finding_ids=["arch:1"],
        title="Architecture issue",
        summary="Service boundary violation",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
    )
    report = FinalReviewReport(
        repository="test-repo",
        summary="Scoped review",
        findings=[finding_arch],
        statistics=ReviewStatistics(
            agents_executed=2,
            raw_findings=1,
            consolidated_findings=1,
            themes=0,
        ),
    )
    formatter = ReportFormatter()
    term = formatter.format_terminal(report)
    data = json.loads(formatter.format_json(report))

    assert "Architecture issue" in term
    assert "architecture" in term
    assert "security" not in term
    assert len(data["findings"]) == 1
    assert data["findings"][0]["finding_ids"] == ["arch:1"]


def test_formatter_does_not_determine_exit_code() -> None:
    """Verify that ReportFormatter is purely a renderer without exit decision logic."""
    report = FinalReviewReport(
        repository="test-repo",
        summary="Test summary",
        findings=[],
        statistics=ReviewStatistics(
            agents_executed=1,
            raw_findings=0,
            consolidated_findings=0,
            themes=0,
        ),
        policy=PolicyResult(
            threshold=FailureThreshold.HIGH,
            fail_on="high",
            matching_finding_ids=["high:1"],
            passed=False,
            message="Policy check failed.",
        ),
    )
    formatter = ReportFormatter()
    # Rendering either format must not have exit side-effects or exit code attributes
    json_out = formatter.format_json(report)
    term_out = formatter.format_terminal(report)
    assert not hasattr(formatter, "exit_code")
    assert not hasattr(report, "exit_code")
    assert "FAILED" in term_out
    parsed = json.loads(json_out)
    assert parsed["policy"]["passed"] is False


def test_terminal_report_displays_project_types() -> None:
    """Verify that format_terminal includes Type: below Repository: when present."""
    report = FinalReviewReport(
        repository="engineering-review-board",
        project_types=["cli", "tooling"],
        summary="Clean repo.",
        findings=[],
        statistics=ReviewStatistics(agents_executed=13),
    )
    formatter = ReportFormatter()
    term_out = formatter.format_terminal(report)

    assert (
        "Repository: engineering-review-board\nType:       cli, tooling\nAgents:     13" in term_out
    )


def test_terminal_report_displays_unknown_or_omitted_project_types() -> None:
    """Verify that unknown project types display 'Type: unknown' and None omits Type:."""
    formatter = ReportFormatter()

    # Unknown
    report_unknown = FinalReviewReport(
        repository="unknown-repo",
        project_types=["unknown"],
        findings=[],
        statistics=ReviewStatistics(agents_executed=5),
    )
    term_unknown = formatter.format_terminal(report_unknown)
    assert "Type:       unknown" in term_unknown

    # None (omitted)
    report_none = FinalReviewReport(
        repository="synthetic-repo",
        project_types=None,
        findings=[],
        statistics=ReviewStatistics(agents_executed=5),
    )
    term_none = formatter.format_terminal(report_none)
    assert "Type:" not in term_none


def test_from_review_state_with_application_context() -> None:
    """Verify from_review_state extracts project_types from application_context."""
    from erb.repository.application_context import ApplicationContext

    intel = RepositoryIntelligence(
        repository_path="/tmp/test-service",
        repository_name="test-service",
        application_context=ApplicationContext(types=["service", "worker"]),
    )
    state = ReviewState(repository=intel)
    report = FinalReviewReport.from_review_state(state)

    assert report.project_types == ["service", "worker"]

    formatter = ReportFormatter()
    term_out = formatter.format_terminal(report)
    assert "Type:       service, worker" in term_out

    json_out = formatter.format_json(report)
    data = json.loads(json_out)
    assert data["project_types"] == ["service", "worker"]


def test_review_context_builder_registers_evidence_items(tmp_path: Path) -> None:
    """Verify ReviewContextBuilder registers full EvidenceItem instances in ReviewState."""
    from erb.agents.repository_analyst.agent import RepositoryAnalystAgent
    from erb.context.builder import ReviewContextBuilder
    from erb.llm.mock import MockLLMProvider
    from erb.llm.service import LLMService
    from erb.repository.analyzer import RepositoryAnalyzer

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "database.py").write_text(
        "import sqlite3\n\ndef connect():\n    pass\n",
        encoding="utf-8",
    )

    agent = RepositoryAnalystAgent(LLMService(MockLLMProvider()))
    intel = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intel)

    ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Analyze the repository.",
        intelligence=intel,
        review_state=state,
    )

    catalog = state.evidence_catalog
    assert len(catalog) > 0
    for ev_id, item in catalog.items():
        assert ev_id.startswith("ev-")
        assert state.get_evidence_item(ev_id) is item
        assert item.path
        assert item.content is not None


def test_from_review_state_resolves_evidence_ids() -> None:
    """Verify from_review_state resolves evidence_ids into evidence and evidence_details."""
    from erb.evidence.models import EvidenceItem, EvidenceType
    from erb.reporting import ReportFinding, ResolvedEvidence, ReviewReport

    intel = RepositoryIntelligence(
        repository_path="/tmp/mock-service",
        repository_name="mock-service",
    )
    state = ReviewState(repository=intel)

    ev1 = EvidenceItem(
        evidence_id="ev-68f3b408be484263",
        path="src/planted_service/database.py",
        evidence_type=EvidenceType.SOURCE,
        content="def get_connection():\n    return db.connect()",
        line_start=1,
        line_end=10,
        is_excerpt=True,
        relevance=0.9,
        reason="Database connection setup",
    )
    ev2 = EvidenceItem(
        evidence_id="ev-1234567890abcdef",
        path="pyproject.toml",
        evidence_type=EvidenceType.CONFIGURATION,
        content="[project]\nname = 'mock-service'",
        line_start=None,
        line_end=None,
        is_excerpt=False,
        relevance=0.8,
        reason="Project metadata",
    )
    state.register_evidence_items([ev1, ev2])

    finding = SynthesizedFinding(
        finding_ids=["reliability:1"],
        title="Unclosed database connection",
        summary="Database connection pool is leaked under load.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
        confidence=0.95,
        evidence_ids=[ev1.evidence_id, ev2.evidence_id],
        evidence=[],
    )
    state.synthesis = ReviewSynthesis(
        findings=[finding],
        executive_summary="Review identified connection leak.",
    )

    # Use ReviewReport alias
    report = ReviewReport.from_review_state(state)
    assert len(report.findings) == 1
    rf = report.findings[0]

    # Verify ReportFinding alias compatibility
    assert isinstance(rf, ReportFinding)

    # Verify human-readable location list populated
    assert rf.evidence == [
        "src/planted_service/database.py:1-10",
        "pyproject.toml",
    ]

    # Verify structured evidence_details
    assert len(rf.evidence_details) == 2
    ed1 = rf.evidence_details[0]
    assert isinstance(ed1, ResolvedEvidence)
    assert ed1.evidence_id == "ev-68f3b408be484263"
    assert ed1.path == "src/planted_service/database.py"
    assert ed1.line_start == 1
    assert ed1.line_end == 10
    assert ed1.location == "src/planted_service/database.py:1-10"
    assert ed1.role == "data"
    assert ed1.excerpt == "def get_connection():\n    return db.connect()"
    assert ed1.is_excerpt is True

    ed2 = rf.evidence_details[1]
    assert ed2.evidence_id == "ev-1234567890abcdef"
    assert ed2.path == "pyproject.toml"
    assert ed2.line_start is None
    assert ed2.location == "pyproject.toml"
    assert ed2.role == "configuration"
    assert ed2.is_excerpt is False

    # Verify JSON output includes both evidence and evidence_details
    formatter = ReportFormatter()
    json_str = formatter.format_json(report)
    json_data = json.loads(json_str)
    f_json = json_data["findings"][0]
    assert f_json["evidence"] == [
        "src/planted_service/database.py:1-10",
        "pyproject.toml",
    ]
    assert len(f_json["evidence_details"]) == 2
    assert f_json["evidence_details"][0]["location"] == "src/planted_service/database.py:1-10"
    assert f_json["evidence_details"][0]["role"] == "data"
    assert f_json["evidence_details"][1]["location"] == "pyproject.toml"

    # Verify Terminal output displays resolved locations and evidence IDs
    term_str = formatter.format_terminal(report)
    assert "src/planted_service/database.py:1-10" in term_str
    assert "pyproject.toml" in term_str
    assert "ev-68f3b408be484263" in term_str


def test_from_review_state_unregistered_evidence_ids_degrades_gracefully() -> None:
    """Verify unregistered evidence IDs in synthetic test fixtures degrade gracefully."""
    intel = RepositoryIntelligence(
        repository_path="/tmp/mock-service",
        repository_name="mock-service",
    )
    state = ReviewState(repository=intel)

    finding = SynthesizedFinding(
        finding_ids=["general:1"],
        title="Synthetic finding with fake evidence ID",
        summary="Summary of fake finding.",
        category=FindingCategory.GENERAL,
        severity=FindingSeverity.LOW,
        evidence_ids=["ev-9999999999999999"],
        evidence=[],
    )
    state.synthesis = ReviewSynthesis(findings=[finding])

    report = FinalReviewReport.from_review_state(state)
    rf = report.findings[0]

    # Should not fail, evidence should remain empty (not polluted with raw hashes)
    assert rf.evidence == []
    assert rf.evidence_details == []
    assert rf.evidence_ids == ["ev-9999999999999999"]
