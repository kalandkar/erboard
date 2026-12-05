from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from erboard.core.agent import AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.llm.models import LLMUsage
from erboard.policy.models import FailureThreshold, PolicyResult
from erboard.reporting import (
    DIVIDER,
    AgentExecutionReport,
    FinalReviewReport,
    OutputFormat,
    ReportFormatter,
    ReportRepositoryOverview,
    ReviewStatistics,
)
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.execution import AgentExecution, AgentExecutionStatus, ReviewExecution
from erboard.review.state import ReviewState
from erboard.synthesis.models import ReviewSynthesis, ReviewTheme, SynthesizedFinding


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
        evidence=["src/erboard/llm/client.py:84-91"],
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
    assert "src/erboard/llm/client.py:84-91" in terminal_output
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
        "src/erboard/llm/client.py:84-91",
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
    from erboard.repository.application_context import ApplicationContext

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
    from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent
    from erboard.context.builder import ReviewContextBuilder
    from erboard.llm.mock import MockLLMProvider
    from erboard.llm.service import LLMService
    from erboard.repository.analyzer import RepositoryAnalyzer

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
    from erboard.evidence.models import EvidenceItem, EvidenceType
    from erboard.reporting import ReportFinding, ResolvedEvidence, ReviewReport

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


def test_from_review_state_auto_assigns_deterministic_ids_when_none() -> None:
    """Verify findings with id=None receive canonical category-prefixed sequential IDs."""
    intel = RepositoryIntelligence(
        repository_path="/tmp/mock-service",
        repository_name="mock-service",
    )
    state = ReviewState(repository=intel)

    f_sec1 = SynthesizedFinding(
        id=None,
        finding_ids=["security:1"],
        title="SQL Injection",
        summary="Injection in query.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    f_sec2 = SynthesizedFinding(
        id=None,
        finding_ids=["security:2"],
        title="XSS vulnerability",
        summary="Reflected XSS.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )
    f_arch = SynthesizedFinding(
        id=None,
        finding_ids=["architecture:1"],
        title="Layer violation",
        summary="Controller calls DB directly.",
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
    )
    f_rel = SynthesizedFinding(
        id=None,
        finding_ids=["reliability:1"],
        title="Missing timeout",
        summary="HTTP client has no timeout.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.MEDIUM,
    )
    f_test = SynthesizedFinding(
        id=None,
        finding_ids=["testing:1"],
        title="Untested auth helper",
        summary="No unit tests.",
        category=FindingCategory.TESTING,
        severity=FindingSeverity.LOW,
    )
    f_obs = SynthesizedFinding(
        id=None,
        finding_ids=["observability:1"],
        title="Missing trace context",
        summary="No span IDs.",
        category=FindingCategory.OBSERVABILITY,
        severity=FindingSeverity.LOW,
    )
    f_dep = SynthesizedFinding(
        id=None,
        finding_ids=["dependency-security:1"],
        title="Outdated lib",
        summary="Known CVE.",
        category=FindingCategory.DEPENDENCY_SECURITY,
        severity=FindingSeverity.HIGH,
    )

    state.synthesis = ReviewSynthesis(
        findings=[f_test, f_obs, f_dep, f_rel, f_arch, f_sec2, f_sec1]
    )

    report = FinalReviewReport.from_review_state(state)
    id_map = {f.title: f.id for f in report.findings}

    # Verify deterministic prefixes and numbering
    assert id_map["SQL Injection"] == "sec:1"
    assert id_map["XSS vulnerability"] == "sec:2"
    assert id_map["Layer violation"] == "arch:1"
    assert id_map["Missing timeout"] == "rel:1"
    assert id_map["Untested auth helper"] == "test:1"
    assert id_map["Missing trace context"] == "obs:1"
    assert id_map["Outdated lib"] == "dep-sec:1"

    # Specialist source finding_ids must remain intact
    sec1_finding = next(f for f in report.findings if f.title == "SQL Injection")
    assert sec1_finding.finding_ids == ["security:1"]


def test_from_review_state_preserves_explicit_ids_and_avoids_collisions() -> None:
    """Explicit finding IDs must be preserved, and auto-assignment must avoid collision."""
    intel = RepositoryIntelligence(
        repository_path="/tmp/mock-service",
        repository_name="mock-service",
    )
    state = ReviewState(repository=intel)

    # Finding 1 has explicit id="sec:1"
    f_explicit_sec = SynthesizedFinding(
        id="sec:1",
        finding_ids=["security:1"],
        title="Explicit Security Finding",
        summary="Explicit ID preserved.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    # Finding 2 is also security with id=None -> must get sec:2 without colliding with sec:1
    f_auto_sec = SynthesizedFinding(
        id=None,
        finding_ids=["security:2"],
        title="Auto Assigned Security Finding",
        summary="Should be assigned sec:2.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )
    # Finding 3 has explicit arbitrary string ID
    f_custom_id = SynthesizedFinding(
        id="CUSTOM-REL-99",
        finding_ids=["reliability:1"],
        title="Custom ID Reliability Finding",
        summary="Arbitrary ID preserved.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )

    state.synthesis = ReviewSynthesis(findings=[f_auto_sec, f_custom_id, f_explicit_sec])

    report = FinalReviewReport.from_review_state(state)
    id_map = {f.title: f.id for f in report.findings}

    assert id_map["Explicit Security Finding"] == "sec:1"
    assert id_map["Auto Assigned Security Finding"] == "sec:2"
    assert id_map["Custom ID Reliability Finding"] == "CUSTOM-REL-99"


def test_multi_agent_consensus_and_corroboration_extraction() -> None:
    """Verify source_agents and corroboration_count are correctly computed from finding_ids."""
    intel = RepositoryIntelligence(
        repository_path="/tmp/mock-service",
        repository_name="mock-service",
    )
    state = ReviewState(repository=intel)

    # Finding corroborated by 4 distinct agents
    f_multi = SynthesizedFinding(
        id=None,
        finding_ids=[
            "architecture:1",
            "code-quality:1",
            "reliability:2",
            "testing:2",
            "architecture:2",  # Duplicate agent name check
        ],
        title="Suppressed Exception in Worker Loop",
        summary="Bare except suppresses critical failures.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    # Single agent finding
    f_single = SynthesizedFinding(
        id=None,
        finding_ids=["security:1"],
        title="Insecure Cookie Flag",
        summary="Missing HttpOnly flag.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.LOW,
    )

    state.synthesis = ReviewSynthesis(findings=[f_multi, f_single])
    report = FinalReviewReport.from_review_state(state)

    f_multi_res = next(
        f for f in report.findings if f.title == "Suppressed Exception in Worker Loop"
    )
    assert f_multi_res.source_agents == [
        "architecture",
        "code-quality",
        "reliability",
        "testing",
    ]
    assert f_multi_res.corroboration_count == 4

    f_single_res = next(f for f in report.findings if f.title == "Insecure Cookie Flag")
    assert f_single_res.source_agents == ["security"]
    assert f_single_res.corroboration_count == 1


def test_bidirectional_theme_and_finding_resolution() -> None:
    """Verify bidirectional theme matching handles specialist and consolidated IDs."""
    intel = RepositoryIntelligence(
        repository_path="/tmp/mock-service",
        repository_name="mock-service",
    )
    state = ReviewState(repository=intel)

    # Finding 1 matches Theme 1 via specialist ID "security:1"
    f1 = SynthesizedFinding(
        id="sec:1",
        finding_ids=["security:1", "data-architecture:1"],
        title="SQL Injection in DAO",
        summary="Dynamic SQL construction.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    # Finding 2 matches Theme 2 via consolidated ID "rel:1"
    f2 = SynthesizedFinding(
        id="rel:1",
        finding_ids=["reliability:2"],
        title="Timeout Omission",
        summary="Missing timeout.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    # Finding 3 matches both Theme 1 and Theme 2
    f3 = SynthesizedFinding(
        id="code:1",
        finding_ids=["security:1", "reliability:2"],
        title="Cross Cutting Flaw",
        summary="Contributes to both themes.",
        category=FindingCategory.CODE_QUALITY,
        severity=FindingSeverity.MEDIUM,
    )

    theme1 = ReviewTheme(
        title="Defensive Coding & Security",
        summary="Defensive practices.",
        finding_ids=["security:1"],
    )
    theme2 = ReviewTheme(
        title="Resilience & Recovery",
        summary="Resilience.",
        finding_ids=["rel:1"],
    )

    state.synthesis = ReviewSynthesis(
        findings=[f1, f2, f3],
        themes=[theme1, theme2],
    )
    report = FinalReviewReport.from_review_state(state)

    f1_res = next(f for f in report.findings if f.id == "sec:1")
    f2_res = next(f for f in report.findings if f.id == "rel:1")
    f3_res = next(f for f in report.findings if f.id == "code:1")

    assert f1_res.matched_themes == ["Defensive Coding & Security"]
    assert f2_res.matched_themes == ["Resilience & Recovery"]
    assert "Defensive Coding & Security" in f3_res.matched_themes
    assert "Resilience & Recovery" in f3_res.matched_themes


def test_json_and_terminal_serialization_includes_phase2_metadata() -> None:
    """Verify JSON and terminal outputs contain ID, consensus, and matched themes."""
    finding = SynthesizedFinding(
        id="sec:1",
        finding_ids=["security:1", "architecture:1"],
        source_agents=["architecture", "security"],
        corroboration_count=2,
        matched_themes=["Security Hardening"],
        title="Hardcoded JWT Secret",
        summary="Secret stored in plaintext source code.",
        impact="Compromises all user sessions.",
        recommendation="Use environment variables or vault.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )
    theme = ReviewTheme(
        title="Security Hardening",
        summary="Theme summary.",
        finding_ids=["sec:1"],
    )
    report = FinalReviewReport(
        repository="test-auth-service",
        themes=[theme],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=5,
            raw_findings=2,
            consolidated_findings=1,
            themes=1,
        ),
    )
    formatter = ReportFormatter()

    # JSON serialization check
    json_str = formatter.format_json(report)
    data = json.loads(json_str)
    assert len(data["findings"]) == 1
    f_json = data["findings"][0]
    assert f_json["id"] == "sec:1"
    assert f_json["corroboration_count"] == 2
    assert f_json["source_agents"] == ["architecture", "security"]
    assert f_json["matched_themes"] == ["Security Hardening"]

    # Terminal output check
    term_str = formatter.format_terminal(report)
    assert "ID:          sec:1" in term_str
    assert "Consensus:   2 agents (architecture, security)" in term_str
    assert "Themes:      Security Hardening" in term_str


def test_from_review_state_populates_agent_executions_telemetry() -> None:
    """Verify from_review_state captures per-agent status, findings, timing, and token usage."""
    now = datetime.now(UTC)
    intel = RepositoryIntelligence(
        repository_path="/tmp/test-service",
        repository_name="test-service",
    )
    state = ReviewState(repository=intel)

    f1 = Finding(
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
        title="Connection Leak in Pool",
        description="Pool connection is not returned on error.",
        impact="Exhausts available DB connections.",
        recommendation="Use try/finally to release connection.",
        confidence=0.95,
        evidence_ids=["ev-leak1234567890ab"],
    )
    f2 = Finding(
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.MEDIUM,
        title="Missing Read Timeout",
        description="Socket read call lacks timeout.",
        impact="Thread blocks indefinitely.",
        recommendation="Configure socket timeout.",
        confidence=0.9,
        evidence_ids=["ev-timeout12345678"],
    )
    rel_result = AgentResult(
        agent_name="reliability",
        summary="Reliability analysis identified 2 connection issues.",
        findings=[f1, f2],
        usage=LLMUsage(input_tokens=1500, output_tokens=350, total_tokens=1850),
    )
    sec_result = AgentResult(
        agent_name="security",
        summary="Security verified clean: 0 vulnerabilities found.",
        findings=[],
        usage=LLMUsage(input_tokens=900, output_tokens=120, total_tokens=1020),
    )
    state.add_result(rel_result)
    state.add_result(sec_result)

    state.execution = ReviewExecution(
        repository_name="test-service",
        repository_path="/tmp/test-service",
        provider="gemini",
        model="gemini-2.5-flash",
        started_at=now,
        completed_at=now,
        duration_ms=4500.0,
        status=AgentExecutionStatus.COMPLETED,
        total_usage=LLMUsage(input_tokens=2400, output_tokens=470, total_tokens=2870),
        agents=[
            AgentExecution(
                agent_name="reliability",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=2,
                duration_ms=2100.0,
                usage=LLMUsage(input_tokens=1500, output_tokens=350, total_tokens=1850),
                result=rel_result,
            ),
            AgentExecution(
                agent_name="security",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=0,
                duration_ms=1450.0,
                usage=LLMUsage(input_tokens=900, output_tokens=120, total_tokens=1020),
                result=sec_result,
            ),
            AgentExecution(
                agent_name="frontend-engineering",
                status=AgentExecutionStatus.SKIPPED,
                finding_count=0,
            ),
        ],
    )

    report = FinalReviewReport.from_review_state(state)

    # 1. Total disciplines covered (24 defect disciplines when hiring-signals is not run)
    assert len(report.agent_executions) == 24

    # 2. Executed with findings
    rel_exec = next(ae for ae in report.agent_executions if ae.name == "reliability")
    assert rel_exec.status == "findings"
    assert rel_exec.findings_count == 2
    assert rel_exec.duration_seconds == 2.1
    assert rel_exec.input_tokens == 1500
    assert rel_exec.output_tokens == 350
    assert rel_exec.total_tokens == 1850
    assert rel_exec.summary == "Reliability analysis identified 2 connection issues."
    assert rel_exec.group == "reliability"

    # 3. Verified clean (0 findings)
    sec_exec = next(ae for ae in report.agent_executions if ae.name == "security")
    assert sec_exec.status == "clean"
    assert sec_exec.findings_count == 0
    assert sec_exec.duration_seconds == 1.45
    assert sec_exec.input_tokens == 900
    assert sec_exec.output_tokens == 120
    assert sec_exec.total_tokens == 1020
    assert sec_exec.summary == "Security verified clean: 0 vulnerabilities found."
    assert sec_exec.group == "security"

    # 4. Explicitly skipped
    fe_exec = next(ae for ae in report.agent_executions if ae.name == "frontend-engineering")
    assert fe_exec.status == "skipped"
    assert fe_exec.findings_count == 0

    # 5. Out of scope / unselected default discipline
    devops_exec = next(ae for ae in report.agent_executions if ae.name == "devops")
    assert devops_exec.status == "skipped"
    assert devops_exec.group == "devops"


def test_from_review_state_populates_repository_overview() -> None:
    """Verify from_review_state populates repository and git intelligence overview."""
    from erboard.repository.intelligence import FileStatistics

    intel = RepositoryIntelligence(
        repository_path="/tmp/my-polyglot-repo",
        repository_name="my-polyglot-repo",
        files=["src/main.py", "frontend/app.ts", "uv.lock", "pyproject.toml"],
        languages=["Python", "TypeScript"],
        frameworks=["FastAPI", "React"],
        package_managers=["uv", "npm"],
        dependency_manifests=["pyproject.toml", "uv.lock"],
        test_files=["tests/test_main.py", "tests/test_api.py"],
        ci_files=[".github/workflows/ci.yml"],
        infrastructure_files=["Dockerfile", "docker-compose.yml"],
        statistics=FileStatistics(
            total_files=28,
            total_lines=4200,
        ),
        git={
            "branch": "feature/review-board",
            "commit": "a1b2c3d4e5f67890",
            "is_dirty": False,
        },
    )
    state = ReviewState(repository=intel)

    report = FinalReviewReport.from_review_state(state)

    overview = report.repository_overview
    assert overview is not None
    assert overview.total_files == 28
    assert overview.total_lines == 4200
    assert overview.languages == ["Python", "TypeScript"]
    assert overview.frameworks == ["FastAPI", "React"]
    assert overview.package_managers == ["uv", "npm"]
    assert overview.has_lockfile is True
    assert "uv.lock" in overview.lockfiles
    assert overview.test_files_count == 2
    assert overview.ci_files_count == 1
    assert overview.infrastructure_files_count == 2
    assert overview.git_branch == "feature/review-board"
    assert overview.git_commit == "a1b2c3d4e5f67890"
    assert overview.git_is_dirty is False


def test_from_review_state_graceful_degradation_without_repository() -> None:
    """Verify from_review_state leaves repository_overview as None when repository is absent."""
    state = ReviewState(repository=None)

    report = FinalReviewReport.from_review_state(state)
    assert report.repository == "unknown"
    assert report.repository_overview is None
    assert len(report.agent_executions) == 24


def test_format_json_includes_agent_executions_and_repository_overview() -> None:
    """Verify ReportFormatter.format_json() serializes telemetry and overview fields."""
    overview = ReportRepositoryOverview(
        total_files=15,
        total_lines=1200,
        languages=["Python"],
        frameworks=["FastAPI"],
        package_managers=["uv"],
        has_lockfile=True,
        lockfiles=["uv.lock"],
        test_files_count=3,
        ci_files_count=1,
        infrastructure_files_count=1,
        git_branch="main",
        git_commit="fedcba9876543210",
        git_is_dirty=True,
    )
    agent_exec = AgentExecutionReport(
        name="security",
        group="security",
        status="clean",
        findings_count=0,
        duration_seconds=1.2,
        input_tokens=500,
        output_tokens=50,
        total_tokens=550,
        summary="Security clean",
    )
    report = FinalReviewReport(
        repository="test-telemetry-app",
        findings=[],
        statistics=ReviewStatistics(agents_executed=1),
        agent_executions=[agent_exec],
        repository_overview=overview,
    )

    formatter = ReportFormatter()
    payload = json.loads(formatter.format_json(report))

    assert "agent_executions" in payload
    assert len(payload["agent_executions"]) == 1
    assert payload["agent_executions"][0]["name"] == "security"
    assert payload["agent_executions"][0]["status"] == "clean"

    assert "repository_overview" in payload
    assert payload["repository_overview"]["has_lockfile"] is True
    assert payload["repository_overview"]["git_is_dirty"] is True
    assert payload["repository_overview"]["total_lines"] == 1200


def test_from_review_state_hiring_signals_and_evidence() -> None:
    """Verify from_review_state() builds hiring_signals with 4 states and resolved evidence."""
    from erboard.evidence.models import EvidenceItem, EvidenceType

    item = EvidenceItem(
        evidence_id="ev-1234567890abcdef",
        evidence_type=EvidenceType.SOURCE,
        path="src/service/core.py",
        line_start=10,
        line_end=25,
        content="class CoreEngine:\n    def execute(self): pass",
        relevance=0.95,
        reason="Core engine architectural module",
    )
    state = ReviewState()
    state.register_evidence("hiring-signals", [item])

    summary_text = (
        "Executive Summary:\n"
        "Demonstrates solid architecture and clean engineering craft.\n\n"
        "Technical Reviewer Perspective:\n"
        "Senior engineers will appreciate modular domain separation.\n\n"
        "Non-Technical Hiring Perspective:\n"
        "Recruiters will find the project scope and documentation clear.\n\n"
        "Assessment Limitations & Verification Notes:\n"
        "Requires live execution to verify throughput claims."
    )
    port_findings = [
        Finding(
            category=FindingCategory.HIRING_SIGNALS,
            severity=FindingSeverity.INFO,
            title="[DEMONSTRATED] Clean domain separation in core engine",
            description="The core engine separates business logic from transport layers.",
            impact="Shows candidate writes maintainable, decoupled code.",
            recommendation="Highlight this architecture during the technical system design round.",
            confidence=0.95,
            evidence_ids=["ev-1234567890abcdef"],
        ),
        Finding(
            category=FindingCategory.HIRING_SIGNALS,
            severity=FindingSeverity.LOW,
            title="[POTENTIAL] High throughput claims",
            description="Code appears optimized for batch processing.",
            impact="Could indicate strong systems knowledge.",
            recommendation="Prepare benchmark harness to verify in interview.",
            confidence=0.85,
            evidence_ids=["ev-1234567890abcdef"],
        ),
        Finding(
            category=FindingCategory.HIRING_SIGNALS,
            severity=FindingSeverity.MEDIUM,
            title="[GAP] Missing integration test harness",
            description="No integration tests exercising DB boundaries.",
            impact="Leaves test discipline open to question.",
            recommendation="Add integration test suite.",
            confidence=0.90,
            evidence_ids=["ev-1234567890abcdef"],
        ),
        Finding(
            category=FindingCategory.HIRING_SIGNALS,
            severity=FindingSeverity.INFO,
            title="[UNKNOWN] Production operational telemetry",
            description="No metric exporter present in static code.",
            impact="Cannot evaluate monitoring craft.",
            recommendation="Discuss observability philosophy in interview.",
            confidence=0.80,
            evidence_ids=["ev-1234567890abcdef"],
        ),
    ]
    state.add_result(
        AgentResult(
            agent_name="hiring-signals",
            summary=summary_text,
            findings=port_findings,
        )
    )

    report = FinalReviewReport.from_review_state(state)
    assert report.hiring_signals is not None
    ph = report.hiring_signals
    assert ph.enabled is True
    assert ph.executive_summary == "Demonstrates solid architecture and clean engineering craft."
    assert "Senior engineers will appreciate" in ph.technical_perspective
    assert "Recruiters will find" in ph.nontechnical_perspective
    assert "Requires live execution" in ph.limitations

    assert ph.demonstrated_count == 1
    assert ph.potential_count == 1
    assert ph.gap_count == 1
    assert ph.unknown_count == 1
    assert len(ph.signals) == 4

    # Verify signals and stripped titles
    sig_by_status = {s.status: s for s in ph.signals}
    assert sig_by_status["demonstrated"].title == "Clean domain separation in core engine"
    assert sig_by_status["demonstrated"].signal_dimension == "Architecture"
    assert sig_by_status["demonstrated"].severity == FindingSeverity.INFO
    assert len(sig_by_status["demonstrated"].evidence_details) == 1
    assert sig_by_status["demonstrated"].evidence_details[0].location == "src/service/core.py:10-25"

    assert sig_by_status["potential"].title == "High throughput claims"
    assert sig_by_status["potential"].severity == FindingSeverity.LOW

    assert sig_by_status["gap"].title == "Missing integration test harness"
    assert sig_by_status["gap"].severity == FindingSeverity.MEDIUM

    assert sig_by_status["unknown"].title == "Production operational telemetry"
    assert sig_by_status["unknown"].severity == FindingSeverity.INFO


def test_from_review_state_hiring_signals_prevents_defect_pollution() -> None:
    """Verify demonstrated and unknown signals do not inflate defect findings or fail-on gates."""
    state = ReviewState()
    # Add a real specialist with 1 medium finding
    state.add_result(
        AgentResult(
            agent_name="architecture",
            summary="Architecture review.",
            findings=[
                Finding(
                    category=FindingCategory.ARCHITECTURE,
                    severity=FindingSeverity.MEDIUM,
                    title="Circular module dependency",
                    description="Cyclic dependency between auth and user.",
                    impact="Reduces modularity.",
                    recommendation="Decouple with interface.",
                    confidence=0.9,
                    evidence_ids=["ev-1234567890abcdef"],
                )
            ],
        )
    )
    # Add hiring-signals with demonstrated and unknown signals
    state.add_result(
        AgentResult(
            agent_name="hiring-signals",
            summary="Hiring signals assessment.",
            findings=[
                Finding(
                    category=FindingCategory.HIRING_SIGNALS,
                    severity=FindingSeverity.INFO,
                    title="[DEMONSTRATED] Excellent code craft",
                    description="Clean code everywhere.",
                    impact="Positive impression.",
                    recommendation="Discuss in interview.",
                    confidence=0.95,
                    evidence_ids=["ev-1234567890abcdef"],
                ),
                Finding(
                    category=FindingCategory.HIRING_SIGNALS,
                    severity=FindingSeverity.INFO,
                    title="[UNKNOWN] Benchmark reproducibility",
                    description="Unknown benchmark harness.",
                    impact="Cannot verify.",
                    recommendation="Ask in interview.",
                    confidence=0.8,
                    evidence_ids=["ev-1234567890abcdef"],
                ),
            ],
        )
    )

    report = FinalReviewReport.from_review_state(state)
    assert report.hiring_signals is not None
    assert len(report.hiring_signals.signals) == 2

    # Defect findings list must NOT include the demonstrated or unknown signals
    defect_titles = [f.title for f in report.findings]
    assert "Circular module dependency" in defect_titles
    assert not any("DEMONSTRATED" in t or "Excellent code craft" in t for t in defect_titles)
    assert not any("UNKNOWN" in t or "Benchmark reproducibility" in t for t in defect_titles)
    assert len(report.findings) == 1


def test_hiring_signals_terminal_and_json_formatting() -> None:
    """Verify terminal and JSON formatters include Hiring Signals Assessment."""
    from erboard.reporting.models import HiringSignalItem, HiringSignalsReport

    sig = HiringSignalItem(
        id="hiring:1",
        status="demonstrated",
        signal_dimension="Architecture",
        title="Decoupled Domain Layer",
        severity=FindingSeverity.INFO,
        confidence=0.95,
        summary="Clean hexagonal architecture.",
        hiring_relevance="Shows staff-level architectural maturity.",
        recommendation="Walk through the ports and adapters in technical interview.",
        evidence=["src/core.py:10-30"],
        evidence_ids=["ev-1"],
    )
    ph_report = HiringSignalsReport(
        enabled=True,
        project_types=["service"],
        executive_summary="Solid architectural execution.",
        technical_perspective="Senior engineers will appreciate modularity.",
        nontechnical_perspective="Hiring teams will see clear engineering standards.",
        limitations="Static analysis only.",
        signals=[sig],
        demonstrated_count=1,
        potential_count=0,
        gap_count=0,
        unknown_count=0,
    )
    report = FinalReviewReport(
        repository="test-repo",
        findings=[],
        hiring_signals=ph_report,
    )

    formatter = ReportFormatter()

    # Terminal formatting
    terminal_out = formatter.format_terminal(report)
    assert "Hiring Signals Assessment" in terminal_out
    assert "Executive Summary:" in terminal_out
    assert "Solid architectural execution." in terminal_out
    assert "Technical Reviewer Perspective:" in terminal_out
    assert "Senior engineers will appreciate modularity." in terminal_out
    assert "Non-Technical Hiring Perspective:" in terminal_out
    assert "Hiring teams will see clear engineering standards." in terminal_out
    assert (
        "Summary Counts: 1 Demonstrated Strengths | 0 Potential / Verify | 0 Actionable Gaps | 0"
        " Unknowns" in terminal_out
    )
    assert "[DEMONSTRATED] Decoupled Domain Layer" in terminal_out
    assert "Dimension:       Architecture" in terminal_out
    assert "Locations:       src/core.py:10-30" in terminal_out

    # JSON formatting
    json_out = formatter.format_json(report)
    data = json.loads(json_out)
    assert "hiring_signals" in data
    assert data["hiring_signals"]["enabled"] is True
    assert data["hiring_signals"]["demonstrated_count"] == 1
    assert data["hiring_signals"]["signals"][0]["title"] == "Decoupled Domain Layer"


def test_git_contributor_attribution_and_bot_filtering(tmp_path: Path) -> None:
    """Verify GitContributorResolver, bot exclusion, alias merging, and line blame slicing."""
    import subprocess

    from erboard.evidence.models import ContributorAttribution
    from erboard.repository.git import GitContributorResolver, collect_repository_contributors

    # 1. Non-git directory gracefully returns empty
    non_git_dir = tmp_path / "not-a-git-repo"
    non_git_dir.mkdir()
    assert collect_repository_contributors(non_git_dir) == []
    resolver_empty = GitContributorResolver(non_git_dir)
    assert resolver_empty.resolve_for_location("foo.py", 1, 10) == []

    # 2. Initialize a real git repo
    repo = tmp_path / "sample-repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Initial Author"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "author@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # Commit 1: Alice creates core.py (lines 1..5)
    core_file = repo / "core.py"
    core_file.write_text(
        "def auth():\n    token = read_token()\n    validate(token)\n    return token\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "core.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Alice Smith",
            "-c",
            "user.email=alice@example.com",
            "commit",
            "-m",
            "Add auth",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # Commit 2: Automated bot commits a dependency update
    bot_file = repo / "deps.txt"
    bot_file.write_text("package==1.0.0\n", encoding="utf-8")
    subprocess.run(["git", "add", "deps.txt"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=dependabot[bot]",
            "-c",
            "user.email=dependabot[bot]@users.noreply.github.com",
            "commit",
            "-m",
            "Bump deps",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # Commit 3: Alice commits with a GitHub noreply email (alias deduplication)
    readme = repo / "README.md"
    readme.write_text("# Core Library\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Alice S.",
            "-c",
            "user.email=123456+alice@users.noreply.github.com",
            "commit",
            "-m",
            "Add docs",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # Commit 4: Bob modifies core.py lines 2..3
    core_file.write_text(
        "def auth():\n    # Bob patch\n    token = read_secure_token()\n    return token\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "core.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Bob Hacker",
            "-c",
            "user.email=bob@company.org",
            "commit",
            "-m",
            "Patch auth token",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # 3. Verify repository-wide contributor collection
    contribs = collect_repository_contributors(repo)
    # Dependabot bot MUST be excluded
    assert not any("dependabot" in c["name"].lower() for c in contribs)
    # Alice's 2 commits (normal email + noreply handle) must be canonicalized under one person
    alice_matches = [c for c in contribs if "alice" in c["name"].lower()]
    assert len(alice_matches) == 1
    alice_summary = alice_matches[0]
    assert alice_summary["commits_count"] == 2
    assert alice_summary["email"] == "alice@example.com"

    # Bob's 1 commit
    bob_matches = [c for c in contribs if "bob" in c["name"].lower()]
    assert len(bob_matches) == 1
    bob_summary = bob_matches[0]
    assert bob_summary["commits_count"] == 1
    assert bob_summary["commit_percentage"] > 0

    # 4. Verify GitContributorResolver line-range blame
    resolver = GitContributorResolver(repo)

    # Slicing lines 2..3 (authored by Bob)
    blamed_bob = resolver.resolve_for_location("core.py", line_start=2, line_end=3)
    assert len(blamed_bob) >= 1
    assert blamed_bob[0]["name"] == "Bob Hacker"
    assert blamed_bob[0]["lines_owned"] == 2
    assert blamed_bob[0]["ownership_percentage"] == 100.0
    assert blamed_bob[0]["latest_commit_sha"] is not None

    # Slicing line 1 (authored by Alice)
    blamed_alice = resolver.resolve_for_location("core.py", line_start=1, line_end=1)
    assert len(blamed_alice) >= 1
    assert blamed_alice[0]["name"] == alice_summary["name"]
    assert blamed_alice[0]["lines_owned"] == 1

    # Whole-file aggregation across all lines in core.py
    blamed_all = resolver.resolve_for_location("core.py")
    assert len(blamed_all) == 2
    names = {b["name"] for b in blamed_all}
    assert "Bob Hacker" in names
    assert alice_summary["name"] in names

    # 5. Verify aggregate_for_evidence_list
    class MockEvidence:
        def __init__(self, contributors: list[ContributorAttribution]) -> None:
            self.contributors = contributors

    mock_ev1 = MockEvidence(
        [ContributorAttribution(name="Alice Smith", ownership_percentage=100.0, lines_owned=10)]
    )
    mock_ev2 = MockEvidence(
        [ContributorAttribution(name="Bob Hacker", ownership_percentage=100.0, lines_owned=30)]
    )
    agg = resolver.aggregate_for_evidence_list([mock_ev1, mock_ev2])
    assert len(agg) == 2
    assert agg[0]["name"] == "Bob Hacker"
    assert agg[0]["ownership_percentage"] == 75.0
    assert agg[1]["name"] == "Alice Smith"
    assert agg[1]["ownership_percentage"] == 25.0


def test_resolve_evidence_exact_line_range_slicing() -> None:
    from erboard.evidence.models import EvidenceCitation, EvidenceItem, EvidenceType
    from erboard.reporting.models import resolve_evidence_for_finding
    from erboard.review.state import ReviewState

    content_lines = [f"line {i} code" for i in range(1, 101)]
    item = EvidenceItem(
        evidence_id="ev-0000000000000100",
        path="src/service.py",
        evidence_type=EvidenceType.SOURCE,
        content="\n".join(content_lines),
        line_start=1,
        line_end=100,
        is_excerpt=False,
        relevance=1.0,
        reason="Test file",
    )
    state = ReviewState()
    state.register_evidence_items([item])

    finding = SynthesizedFinding(
        title="Issue at line 30-35",
        summary="Defect occurs in lines 30 to 35",
        finding_ids=["rel:1"],
        evidence_ids=[item.evidence_id],
        evidence_citations=[
            EvidenceCitation(evidence_id=item.evidence_id, line_start=30, line_end=35)
        ],
    )

    details, locations = resolve_evidence_for_finding(finding, state)
    assert len(details) == 1
    d = details[0]
    # Slices with padding (2 lines before and after): 28 to 37
    assert d.line_start == 28
    assert d.line_end == 37
    assert d.location == "src/service.py:28-37"
    assert d.is_excerpt is True
    assert d.excerpt == "\n".join(content_lines[27:37])
    assert locations == ["src/service.py:28-37"]


def test_resolve_evidence_inverted_line_bounds_slices_full_range() -> None:
    """Verify inverted citation bounds (30, 10) slice lines 10..30 rather than collapsing."""
    from erboard.evidence.models import EvidenceCitation, EvidenceItem, EvidenceType
    from erboard.reporting.models import resolve_evidence_for_finding
    from erboard.review.state import ReviewState

    content_lines = [f"line {i} code" for i in range(1, 101)]
    item = EvidenceItem(
        evidence_id="ev-0000000000000101",
        path="src/service.py",
        evidence_type=EvidenceType.SOURCE,
        content="\n".join(content_lines),
        line_start=1,
        line_end=100,
        is_excerpt=False,
        relevance=1.0,
        reason="Test file",
    )
    state = ReviewState()
    state.register_evidence_items([item])

    finding = SynthesizedFinding(
        title="Inverted line citation range",
        summary="Defect spans lines 10 to 30",
        finding_ids=["rel:2"],
        evidence_ids=[item.evidence_id],
        evidence_citations=[
            EvidenceCitation(evidence_id=item.evidence_id, line_start=30, line_end=10)
        ],
    )

    details, locations = resolve_evidence_for_finding(finding, state)
    assert len(details) == 1
    d = details[0]
    assert d.line_start == 8
    assert d.line_end == 32
    assert d.location == "src/service.py:8-32"
    assert d.is_excerpt is True
    assert d.excerpt == "\n".join(content_lines[7:32])
    assert "line 10 code" in d.excerpt
    assert "line 30 code" in d.excerpt
    assert locations == ["src/service.py:8-32"]


def test_resolve_evidence_fallback_large_file_keyword_anchor() -> None:
    from erboard.evidence.models import EvidenceItem, EvidenceType
    from erboard.reporting.models import MAX_EVIDENCE_EXCERPT_LINES, resolve_evidence_for_finding
    from erboard.review.state import ReviewState

    content_lines = [f"dummy line {i}" for i in range(1, 501)]
    content_lines[249] = "ERB_OPENROUTER_ZDR = 'secret_key_value'"
    item = EvidenceItem(
        evidence_id="ev-0000000000000500",
        path="config/settings.py",
        evidence_type=EvidenceType.CONFIGURATION,
        content="\n".join(content_lines),
        line_start=1,
        line_end=500,
        is_excerpt=False,
        relevance=1.0,
        reason="Large config file",
    )
    state = ReviewState()
    state.register_evidence_items([item])

    # Agent cites un-scoped full file (1-500)
    finding = SynthesizedFinding(
        title="Leaked token `ERB_OPENROUTER_ZDR` in settings",
        summary="Config exposes `ERB_OPENROUTER_ZDR` in plaintext.",
        finding_ids=["sec:1"],
        evidence_ids=[item.evidence_id],
    )

    details, locations = resolve_evidence_for_finding(finding, state)
    assert len(details) == 1
    d = details[0]
    # Centered around line 250, capped at MAX_EVIDENCE_EXCERPT_LINES
    assert d.is_excerpt is True
    excerpt_lines = d.excerpt.splitlines()
    assert len(excerpt_lines) <= MAX_EVIDENCE_EXCERPT_LINES
    assert "ERB_OPENROUTER_ZDR = 'secret_key_value'" in d.excerpt
    assert d.line_start <= 250 <= d.line_end
    assert d.location == f"config/settings.py:{d.line_start}-{d.line_end}"
    assert locations == [f"config/settings.py:{d.line_start}-{d.line_end}"]


def test_resolve_evidence_fallback_large_file_head_cap_lockfile() -> None:
    from erboard.evidence.models import EvidenceItem, EvidenceType
    from erboard.reporting.models import resolve_evidence_for_finding
    from erboard.review.state import ReviewState

    content_lines = [f"package-{i}@1.0.0:\n  version '1.0.0'" for i in range(1, 501)]
    item = EvidenceItem(
        evidence_id="ev-0000000000000800",
        path="yarn.lock",
        evidence_type=EvidenceType.DEPENDENCY,
        content="\n".join(content_lines),
        line_start=1,
        line_end=len(content_lines),
        is_excerpt=False,
        relevance=0.8,
        reason="Lockfile",
    )
    state = ReviewState()
    state.register_evidence_items([item])

    finding = SynthesizedFinding(
        title="Unpinned transitive dependency",
        summary="A transitive dependency is missing hash verification.",
        finding_ids=["dep:1"],
        evidence_ids=[item.evidence_id],
    )

    details, locations = resolve_evidence_for_finding(finding, state)
    assert len(details) == 1
    d = details[0]
    # Dependency lockfile head cap is 25 lines
    excerpt_lines = d.excerpt.splitlines()
    assert len(excerpt_lines) == 25
    assert d.line_start == 1
    assert d.line_end == 25
    assert d.is_excerpt is True
    assert d.location == "yarn.lock:1-25"
    assert locations == ["yarn.lock:1-25"]


def test_resolve_evidence_multiple_ranges_same_file() -> None:
    from erboard.evidence.models import EvidenceCitation, EvidenceItem, EvidenceType
    from erboard.reporting.models import resolve_evidence_for_finding
    from erboard.review.state import ReviewState

    content_lines = [f"line {i}" for i in range(1, 1001)]
    item = EvidenceItem(
        evidence_id="ev-0000000000001000",
        path="README.md",
        evidence_type=EvidenceType.DOCUMENTATION,
        content="\n".join(content_lines),
        line_start=1,
        line_end=1000,
        is_excerpt=False,
        relevance=0.7,
        reason="Documentation",
    )
    state = ReviewState()
    state.register_evidence_items([item])

    finding = SynthesizedFinding(
        title="Broken links in documentation",
        summary="Multiple sections have dead hyperlinks.",
        finding_ids=["doc:1"],
        evidence_ids=[item.evidence_id],
        evidence_citations=[
            EvidenceCitation(evidence_id=item.evidence_id, line_start=382, line_end=395),
            EvidenceCitation(evidence_id=item.evidence_id, line_start=835, line_end=848),
        ],
    )

    details, locations = resolve_evidence_for_finding(finding, state)
    assert len(details) == 2
    assert details[0].location == "README.md:380-397"
    assert details[1].location == "README.md:833-850"
    assert locations == ["README.md:380-397", "README.md:833-850"]


def test_final_review_report_traces_per_finding_and_run_level_provenance() -> None:
    intel = RepositoryIntelligence(
        repository_path="/tmp/prov-repo",
        repository_name="prov-repo",
    )
    state = ReviewState(repository=intel)
    sec_res = AgentResult(agent_name="security", summary="sec", findings=[])
    devex_res = AgentResult(agent_name="developer-experience", summary="devex", findings=[])
    state.add_result(sec_res)
    state.add_result(devex_res)
    state.mark_skipped("frontend-engineering")

    now = datetime.now(UTC)
    state.execution = ReviewExecution(
        repository_name="prov-repo",
        repository_path="/tmp/prov-repo",
        provider="openrouter",
        model="gemini-3.5-flash-lite",
        started_at=now,
        completed_at=now,
        duration_ms=5000.0,
        status=AgentExecutionStatus.COMPLETED,
        synthesis_provider="openrouter",
        synthesis_model="gemini-3.5-flash-lite",
        agents=[
            AgentExecution(
                agent_name="security",
                status=AgentExecutionStatus.COMPLETED,
                duration_ms=4000.0,
                finding_count=1,
                provider="gemini",
                model="gemini-4-hydrogen",
                result=sec_res,
            ),
            AgentExecution(
                agent_name="developer-experience",
                status=AgentExecutionStatus.COMPLETED,
                duration_ms=1000.0,
                finding_count=1,
                provider="openrouter",
                model="gemini-3.5-flash-lite",
                result=devex_res,
            ),
            AgentExecution(
                agent_name="frontend-engineering",
                status=AgentExecutionStatus.SKIPPED,
                finding_count=0,
            ),
        ],
    )

    state.synthesis = ReviewSynthesis(
        executive_summary="Mixed provider synthesis.",
        findings=[
            SynthesizedFinding(
                finding_ids=["security:1", "developer-experience:1"],
                title="Cross-agent consensus finding",
                summary="Observed by both models.",
                category=FindingCategory.SECURITY,
                severity=FindingSeverity.HIGH,
            ),
            SynthesizedFinding(
                finding_ids=["security:2"],
                title="Single-model finding",
                summary="Observed by gemini-4-hydrogen only.",
                category=FindingCategory.SECURITY,
                severity=FindingSeverity.MEDIUM,
            ),
        ],
    )

    report = FinalReviewReport.from_review_state(state)
    assert report.provider == "openrouter"
    assert report.model == "gemini-3.5-flash-lite"
    assert report.providers == ["gemini", "openrouter"]
    assert report.models == ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]

    exec_by_name = {ae.name: ae for ae in report.agent_executions}
    assert exec_by_name["security"].provider == "gemini"
    assert exec_by_name["security"].model == "gemini-4-hydrogen"
    assert exec_by_name["developer-experience"].provider == "openrouter"
    assert exec_by_name["developer-experience"].model == "gemini-3.5-flash-lite"
    assert exec_by_name["frontend-engineering"].provider is None
    assert exec_by_name["frontend-engineering"].model is None

    by_title = {f.title: f for f in report.findings}
    assert by_title["Cross-agent consensus finding"].models == [
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
    ]
    assert by_title["Cross-agent consensus finding"].providers == ["gemini", "openrouter"]
    assert by_title["Single-model finding"].models == ["gemini-4-hydrogen"]
    assert by_title["Single-model finding"].providers == ["gemini"]

    payload = json.loads(ReportFormatter().format_json(report))
    assert payload["providers"] == ["gemini", "openrouter"]
    assert payload["models"] == ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]
    assert payload["findings"][0]["models"] == ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]
