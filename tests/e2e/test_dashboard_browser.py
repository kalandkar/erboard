from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api", reason="Playwright is required for browser tests")

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import Page, expect  # noqa: E402

from tests.support.dashboard import ManagedDashboardServer  # noqa: E402

pytestmark = [pytest.mark.e2e, pytest.mark.e2e_browser]


@pytest.fixture(autouse=True)
def verify_browser_available(playwright: Any) -> None:
    """Skip test cleanly if Chromium browser executable is missing or cannot launch."""
    try:
        browser = playwright.chromium.launch()
        browser.close()
    except PlaywrightError as exc:
        pytest.skip(f"Chromium executable not available in environment: {exc}")


def test_dashboard_initial_load_dom_and_zero_errors(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify dashboard loads HTML, renders key DOM metrics, and produces 0 uncaught errors."""
    server, _ = dashboard

    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    page.goto(server.url)

    # 1. Page Title and Project Header
    expect(page).to_have_title(
        re.compile(r"planted-issues.*Engineering Defect Review", re.IGNORECASE)
    )
    project_header = page.locator("#project-name")
    expect(project_header).to_be_visible()
    expect(project_header).to_contain_text("planted-issues", ignore_case=True)
    expect(page.locator("#hero-review-title")).to_contain_text("Engineering Defect Review")

    # 2. Hero Section and KPIs
    expect(page.locator("#review-hero-section")).to_be_visible()
    expect(page.locator("#count-critical")).to_be_visible()
    expect(page.locator("#count-high")).to_be_visible()

    # 3. Findings Container renders findings
    findings_container = page.locator("#findings-container")
    expect(findings_container).to_be_visible()
    finding_cards = findings_container.locator(".finding-card")
    expect(finding_cards.first).to_be_visible()

    # 4. Zero uncaught JavaScript or console errors occurred during load
    assert console_errors == [], f"Console errors detected: {console_errors}"
    assert len(page_errors) == 0, f"Uncaught page errors detected: {page_errors}"


def test_findings_inspection_and_evidence_expansion(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify findings list displays cards with evidence and toggling evidence accordions works."""
    server, _ = dashboard

    page.goto(server.url)

    # Findings container contains at least one finding card
    findings_container = page.locator("#findings-container")
    cards = findings_container.locator(".finding-card")
    expect(cards.first).to_be_visible()

    # Click Expand All Evidence toggle
    toggle_evidence_btn = page.locator("#toggle-all-evidence-btn")
    expect(toggle_evidence_btn).to_be_visible()
    toggle_evidence_btn.click()
    expect(toggle_evidence_btn).to_have_attribute("aria-expanded", "true")

    # Verify details element has opened and code evidence is visible
    open_details = findings_container.locator("details[open]")
    expect(open_details.first).to_be_visible()


def test_interactive_triage_flow_and_disk_persistence(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify triage status change sends API update, persists to disk, and survives reload."""
    server, reports_dir = dashboard

    page.goto(server.url)

    # Select the first triage dropdown inside #findings-container
    triage_select = page.locator("#findings-container .triage-status-select").first
    expect(triage_select).to_be_visible()

    # Change triage status to FALSE_POSITIVE
    triage_select.select_option("FALSE_POSITIVE")

    # Assert single green bottom toast appears (no adjacent .triage-save-badge)
    assert page.locator(".triage-save-badge").count() == 0
    success_toast = page.locator(".toast-notice.toast-success")
    expect(success_toast).to_have_count(1)
    expect(success_toast).to_be_visible()
    expect(success_toast).to_contain_text("Saved to report.json")
    assert "✓" not in (success_toast.text_content() or "")

    # Assert side effects on disk: target report JSON contains false_positive
    report_files = [
        f for f in reports_dir.glob("planted-issues_report_*.json") if "hiring" not in f.name
    ]
    assert report_files, "No report JSON file found on disk"
    report_content = json.loads(report_files[0].read_text(encoding="utf-8"))
    triaged_findings = [
        f for f in report_content.get("findings", []) if f.get("triage_status") == "false_positive"
    ]
    assert len(triaged_findings) >= 1, "Triage status was not persisted to report JSON on disk"

    # Reload page to verify persistence across page reloads
    page.reload()

    reloaded_select = page.locator("#findings-container .triage-status-select").first
    expect(reloaded_select).to_have_value("FALSE_POSITIVE")


def test_readonly_lan_triage_rejection_reverts_ui_and_skips_storage(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify 403 from /api/triage reverts UI dropdowns, skips localStorage, and shows error."""
    from erboard.reporting import server as server_mod

    server, reports_dir = dashboard
    report_files = [
        f for f in reports_dir.glob("planted-issues_report_*.json") if "hiring" not in f.name
    ]
    assert report_files, "No report JSON file found on disk"
    original_report_text = report_files[0].read_text(encoding="utf-8")

    monkeypatch.setattr(server_mod, "_is_loopback_client", lambda _ip: False)
    page.goto(server.url)
    page.evaluate("localStorage.clear()")

    # 1. Card view: select FALSE_POSITIVE -> rejected with 403
    card_select = page.locator("#findings-container .triage-status-select").first
    expect(card_select).to_be_visible()
    expect(card_select).to_have_value("OPEN")
    card_select.select_option("FALSE_POSITIVE")

    error_toast = page.locator(".toast-notice.toast-error")
    expect(error_toast).to_be_visible()
    expect(error_toast).to_contain_text("Cannot edit: read-only mode (LAN)")
    expect(card_select).to_have_value("OPEN")
    assert page.locator(".triage-save-badge").count() == 0

    stored_keys = page.evaluate(
        "Object.keys(localStorage).filter(k => k.startsWith('erb_triage_'))"
    )
    assert stored_keys == []
    assert report_files[0].read_text(encoding="utf-8") == original_report_text
    assert not (reports_dir / "triage_state.json").exists()

    # 2. Table view: select ACKNOWLEDGED -> rejected with 403 and print label stays Open
    table_view_btn = page.locator('#view-mode-switcher button[data-view="table"]')
    table_view_btn.click()
    table_select = page.locator("#findings-container .findings-table .triage-status-select").first
    print_status = page.locator(
        "#findings-container .findings-table .print-only-triage-status"
    ).first
    expect(table_select).to_be_visible()
    expect(table_select).to_have_value("OPEN")
    assert print_status.text_content() == "Open"

    table_select.select_option("ACKNOWLEDGED")
    expect(error_toast).to_be_visible()
    expect(error_toast).to_contain_text("Cannot edit: read-only mode (LAN)")
    expect(table_select).to_have_value("OPEN")
    assert print_status.text_content() == "Open"


def test_view_mode_switching_and_filtering(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify switching between Cards and Table views and applying severity filters."""
    server, _ = dashboard

    page.goto(server.url)

    # 1. Switch to Table view
    table_view_btn = page.locator('#view-mode-switcher button[data-view="table"]')
    expect(table_view_btn).to_be_visible()
    table_view_btn.click()

    # Verify table is rendered inside findings-container
    table = page.locator("#findings-container table, #findings-container .findings-table")
    expect(table).to_be_visible()

    # 2. Switch back to Cards view
    cards_view_btn = page.locator('#view-mode-switcher button[data-view="card"]')
    cards_view_btn.click()
    cards = page.locator("#findings-container .finding-card")
    expect(cards.first).to_be_visible()

    # 3. Filter by Severity: Select CRITICAL
    initial_cards = page.locator("#findings-container .finding-card")
    initial_count = initial_cards.count()
    assert initial_count > 0
    non_critical_badges = page.locator(
        "#findings-container .finding-card span.rounded-full",
        has_text=re.compile(r"^(high|medium|low|info)$", re.IGNORECASE),
    )
    assert non_critical_badges.count() > 0, "Fixture should include non-critical findings"

    severity_select = page.locator("#severity-filter")
    expect(severity_select).to_be_visible()
    severity_select.select_option("CRITICAL")

    # Filtered cards should all be critical and non-critical cards must be hidden
    visible_cards = page.locator("#findings-container .finding-card")
    filtered_count = visible_cards.count()
    assert 0 < filtered_count < initial_count, (
        f"Expected subset of cards for CRITICAL filter, got {filtered_count}/{initial_count}"
    )
    for idx in range(filtered_count):
        card = visible_cards.nth(idx)
        expect(card).to_be_visible()
        expect(
            card.locator(
                "span.rounded-full",
                has_text=re.compile(r"^critical$", re.IGNORECASE),
            )
        ).to_be_visible()
    expect(non_critical_badges).to_have_count(0)

    # Reset filter back to ALL
    severity_select.select_option("ALL")
    expect(page.locator("#findings-container .finding-card")).to_have_count(initial_count)


def test_section_documentation_modal_interaction(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify section guidance docs modal opens, populates content, and closes via all triggers."""
    server, _ = dashboard

    page.goto(server.url)

    info_button = page.locator(".section-info-btn").first
    expect(info_button).to_be_visible()

    modal = page.locator("#section-doc-modal")
    modal_title = page.locator("#doc-modal-title")
    modal_body = page.locator("#doc-modal-body")
    close_btn = page.locator("#doc-modal-close-btn")

    def _open_and_assert_populated() -> None:
        info_button.click()
        expect(modal).not_to_have_class(re.compile(r"\bhidden\b"))
        expect(modal_title).to_be_visible()
        expect(modal_title).not_to_be_empty()
        assert (modal_title.text_content() or "").strip() != "Section Title"
        expect(modal_body).not_to_be_empty()

    # 1. Open and close with Escape key
    _open_and_assert_populated()
    page.keyboard.press("Escape")
    expect(modal).to_have_class(re.compile(r"\bhidden\b"))

    # 2. Re-open and close by clicking the backdrop outside .doc-modal-card
    _open_and_assert_populated()
    modal.click(position={"x": 5, "y": 5})
    expect(modal).to_have_class(re.compile(r"\bhidden\b"))

    # 3. Re-open and close via #doc-modal-close-btn
    _open_and_assert_populated()
    expect(close_btn).to_be_visible()
    close_btn.click()
    expect(modal).to_have_class(re.compile(r"\bhidden\b"))


def test_dashboard_run_comparison_delta_banner(tmp_path: Path, page: Page) -> None:
    """Verify run comparison delta banner renders +New, =Unchanged, and ✓Resolved counts."""
    from erboard.reporting.html_dashboard import refresh_dashboard_ui
    from tests.support.dashboard import serve_dashboard

    reports_dir = tmp_path / "planted-issues"
    reports_dir.mkdir(parents=True, exist_ok=True)

    # Common finding (unchanged across both runs)
    finding_common = {
        "id": "finding-unchanged",
        "category": "security",
        "title": "Hardcoded Secret In Auth Header",
        "severity": "HIGH",
        "description": "Hardcoded token in request header.",
        "evidence": ["src/auth.py:10"],
        "evidence_details": [
            {
                "path": "src/auth.py",
                "location": "src/auth.py:10",
                "line_start": 10,
                "line_end": 10,
            }
        ],
    }

    # Finding only in older run (resolved in newer run)
    finding_resolved = {
        "id": "finding-resolved",
        "category": "performance",
        "title": "N+1 Database Query in Loop",
        "severity": "MEDIUM",
        "description": "Redundant queries inside loop.",
        "evidence": ["src/db.py:55"],
        "evidence_details": [
            {
                "path": "src/db.py",
                "location": "src/db.py:55",
                "line_start": 55,
                "line_end": 55,
            }
        ],
    }

    # Finding only in newer run (new since older run)
    finding_new = {
        "id": "finding-new",
        "category": "quality",
        "title": "Unbounded Stream Processing",
        "severity": "CRITICAL",
        "description": "Infinite memory risk.",
        "evidence": ["src/stream.py:42"],
        "evidence_details": [
            {
                "path": "src/stream.py",
                "location": "src/stream.py:42",
                "line_start": 42,
                "line_end": 42,
            }
        ],
    }

    older_filename = "planted-issues_report_01012026_100000.json"
    newer_filename = "planted-issues_report_01012026_110000.json"

    older_report = {
        "version": "1.0",
        "repository": "planted-issues",
        "review_type": "standard",
        "report_filename": older_filename,
        "generated_at": "2026-01-01T10:00:00Z",
        "duration_seconds": 12.0,
        "findings": [finding_common, finding_resolved],
        "statistics": {
            "total_findings": 2,
            "critical": 0,
            "high": 1,
            "medium": 1,
            "low": 0,
            "info": 0,
        },
        "total_usage": {"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500},
        "repository_overview": {"name": "planted-issues", "git_commit": "1111111"},
    }

    newer_report = {
        "version": "1.0",
        "repository": "planted-issues",
        "review_type": "standard",
        "report_filename": newer_filename,
        "generated_at": "2026-01-01T11:00:00Z",
        "duration_seconds": 15.0,
        "findings": [finding_common, finding_new],
        "statistics": {
            "total_findings": 2,
            "critical": 1,
            "high": 1,
            "medium": 0,
            "low": 0,
            "info": 0,
        },
        "total_usage": {"input_tokens": 1200, "output_tokens": 600, "total_tokens": 1800},
        "repository_overview": {"name": "planted-issues", "git_commit": "2222222"},
    }

    (reports_dir / older_filename).write_text(json.dumps(older_report, indent=2), encoding="utf-8")
    (reports_dir / newer_filename).write_text(json.dumps(newer_report, indent=2), encoding="utf-8")

    refresh_dashboard_ui(reports_dir, project_name="planted-issues", project_types=["python"])

    server = serve_dashboard(reports_dir)
    try:
        console_errors: list[str] = []
        page_errors: list[str] = []
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(server.url)

        expect(page.locator("#project-name")).to_be_visible()

        compare_selector = page.locator("#compare-report-selector")
        expect(compare_selector).to_be_visible()

        # Select the older run as baseline
        compare_selector.select_option(older_filename)

        # Assert banner is visible
        banner = page.locator("#run-comparison-banner")
        expect(banner).to_be_visible()

        # Assert exact + New, = Unchanged, and ✓ Resolved counts
        expect(page.locator("#delta-count-new")).to_have_text("1")
        expect(page.locator("#delta-count-unchanged")).to_have_text("1")
        expect(page.locator("#delta-count-resolved")).to_have_text("1")
        expect(page.locator("#delta-count-active")).to_have_text("2")

        # Zero console / page errors occurred
        assert console_errors == [], f"Console errors: {console_errors}"
        assert len(page_errors) == 0, f"Uncaught page errors: {page_errors}"
    finally:
        server.stop()


def test_hiring_signals_dashboard_consolidated_and_contributor_filter(
    tmp_path: Path,
    page: Page,
) -> None:
    """Verify consolidated view renders verification badges and contributor filter shows banner."""
    from erboard.reporting.html_dashboard import refresh_portfolio_dashboard_ui
    from tests.support.dashboard import serve_dashboard

    reports_dir = tmp_path / "planted-issues"
    reports_dir.mkdir(parents=True, exist_ok=True)

    sig1 = {
        "title": "Rigorous Input Validation",
        "status": "demonstrated",
        "signal_dimension": "SECURITY",
        "summary": "Enforces strict bounds checks on all external inputs.",
        "confidence": 0.95,
        "hiring_relevance": "Demonstrates strong defensive programming mindset.",
        "recommendation": "Maintain input validation patterns.",
        "evidence": ["src/validator.py:15"],
        "evidence_details": [
            {
                "path": "src/validator.py",
                "location": "src/validator.py:15",
                "line_start": 15,
                "line_end": 20,
            }
        ],
        "contributors": [{"name": "Alice Engineer", "email": "alice@example.com"}],
    }

    report1_filename = "planted-issues_hiring-signals_report_01012026_100000.json"
    report2_filename = "planted-issues_hiring-signals_report_01012026_110000.json"

    report1 = {
        "version": "1.0",
        "repository": "planted-issues",
        "report_filename": report1_filename,
        "generated_at": "2026-01-01T10:00:00Z",
        "hiring_signals": {
            "enabled": True,
            "demonstrated_count": 1,
            "signals": [sig1],
        },
        "repository_overview": {
            "name": "planted-issues",
            "git_commit": "aaaaaaa",
            "contributors": [
                {
                    "name": "Alice Engineer",
                    "email": "alice@example.com",
                    "commit_percentage": 80.0,
                    "commits_count": 8,
                },
                {
                    "name": "Bob Reviewer",
                    "email": "bob@example.com",
                    "commit_percentage": 20.0,
                    "commits_count": 2,
                },
            ],
        },
    }

    report2 = {
        "version": "1.0",
        "repository": "planted-issues",
        "report_filename": report2_filename,
        "generated_at": "2026-01-01T11:00:00Z",
        "hiring_signals": {
            "enabled": True,
            "demonstrated_count": 1,
            "signals": [sig1],
        },
        "repository_overview": {
            "name": "planted-issues",
            "git_commit": "bbbbbbb",
            "contributors": [
                {
                    "name": "Alice Engineer",
                    "email": "alice@example.com",
                    "commit_percentage": 85.0,
                    "commits_count": 10,
                },
                {
                    "name": "Bob Reviewer",
                    "email": "bob@example.com",
                    "commit_percentage": 15.0,
                    "commits_count": 2,
                },
            ],
        },
    }

    (reports_dir / report1_filename).write_text(json.dumps(report1, indent=2), encoding="utf-8")
    (reports_dir / report2_filename).write_text(json.dumps(report2, indent=2), encoding="utf-8")

    refresh_portfolio_dashboard_ui(
        reports_dir, project_name="planted-issues", project_types=["python"]
    )

    server = serve_dashboard(reports_dir)
    try:
        console_errors: list[str] = []
        page_errors: list[str] = []
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(f"{server.url}/hiring-signals-report.html")

        expect(page.locator("#project-name")).to_be_visible()

        # Switch view mode to Consolidated
        mode_select = page.locator("#portfolio-view-mode")
        expect(mode_select).to_be_visible()
        mode_select.select_option("consolidated")

        # Assert "Verified in 2 / 2 reports" badges render
        badge = page.locator(".verification-badge").first
        expect(badge).to_be_visible()
        expect(badge).to_contain_text("Verified in 2 / 2 reports")

        # Choose Alice Engineer in #contributor-filter
        contrib_filter = page.locator("#contributor-filter")
        contrib_filter.select_option("Alice Engineer", force=True)

        # Assert #candidate-footprint-banner appears
        footprint_banner = page.locator("#candidate-footprint-banner")
        expect(footprint_banner).to_be_visible()
        expect(footprint_banner).to_contain_text("Alice Engineer")

        # Zero console / page errors
        assert len(page_errors) == 0, f"Uncaught page errors: {page_errors}"
    finally:
        server.stop()


def test_mobile_export_pdf_dropdown_within_viewport(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify #export-pdf-dropdown stays completely within mobile 375x812 viewport."""
    server, _ = dashboard
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(server.url)

    export_btn = page.locator("#export-pdf-menu-btn")
    expect(export_btn).to_be_visible()
    export_btn.click()

    dropdown = page.locator("#export-pdf-dropdown")
    expect(dropdown).to_be_visible()

    box = dropdown.bounding_box()
    assert box is not None
    assert box["x"] >= 0, f"Dropdown clipped off left edge: {box}"
    assert box["x"] + box["width"] <= 375, f"Dropdown clipped off right edge: {box}"


def test_triage_save_zero_layout_shift(
    dashboard: tuple[ManagedDashboardServer, Path],
    page: Page,
) -> None:
    """Verify saving triage status shows a single green bottom toast with zero layout shift."""
    server, _ = dashboard
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(server.url)

    triage_select = page.locator("#findings-container .triage-select").first
    expect(triage_select).to_be_visible()

    before_box = triage_select.bounding_box()
    assert before_box is not None

    triage_select.select_option("ACKNOWLEDGED")

    # No inline/adjacent badge; only a single bottom green toast
    assert page.locator(".triage-save-badge").count() == 0
    toast = page.locator(".toast-notice.toast-success")
    expect(toast).to_have_count(1)
    expect(toast).to_be_visible()
    expect(toast).to_contain_text("Saved to report.json")
    assert "✓" not in (toast.text_content() or "")

    toast_bg = toast.evaluate("el => getComputedStyle(el).backgroundColor")
    rgb_parts = toast_bg.replace("rgba(", "").replace("rgb(", "").replace(")", "").split(",")[:3]
    nums = [int(x) for x in rgb_parts]
    assert nums[1] > nums[0] and nums[1] > nums[2], (
        f"Expected green toast background, got {toast_bg}"
    )

    after_box = triage_select.bounding_box()
    assert after_box is not None
    assert abs(after_box["x"] - before_box["x"]) < 1.0, (
        f"Triage select shifted horizontally from {before_box['x']} to {after_box['x']}"
    )

    # Also verify Impact / Actionable Recommendation body text renders >= 14px
    impact_px = page.locator(".impact-text").first.evaluate(
        "el => parseFloat(getComputedStyle(el).fontSize)"
    )
    rec_px = page.locator(".recommendation-text").first.evaluate(
        "el => parseFloat(getComputedStyle(el).fontSize)"
    )
    assert impact_px >= 14.0, f"Expected Impact body >= 14px, got {impact_px}"
    assert rec_px >= 14.0, f"Expected Recommendation body >= 14px, got {rec_px}"


def test_csp_headers_allow_defects_and_signals_with_zero_console_errors(
    tmp_path: Path,
    page: Page,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /defects and /signals run modals, triage, and PDF export with 0 CSP errors."""
    from erboard.reporting import server as server_mod
    from erboard.reporting.html_dashboard import (
        refresh_dashboard_ui,
        refresh_portfolio_dashboard_ui,
    )
    from tests.support.dashboard import serve_dashboard

    reports_dir = tmp_path / "planted-issues"
    reports_dir.mkdir(parents=True, exist_ok=True)

    defect_report_name = "planted-issues_report_01012026_120000.json"
    defect_report = {
        "version": "1.0",
        "repository": "planted-issues",
        "report_filename": defect_report_name,
        "generated_at": "2026-01-01T12:00:00Z",
        "findings": [
            {
                "id": "sec:1",
                "category": "security",
                "severity": "HIGH",
                "title": "CSP Verification Finding",
                "summary": "Verify strict CSP permits all dashboard flows.",
                "triage_status": "open",
            }
        ],
        "statistics": {"total_findings": 1, "high": 1},
        "repository_overview": {"name": "planted-issues"},
    }
    (reports_dir / defect_report_name).write_text(
        json.dumps(defect_report, indent=2), encoding="utf-8"
    )

    signals_report_name = "planted-issues_hiring-signals_report_01012026_120000.json"
    signals_report = {
        "version": "1.0",
        "repository": "planted-issues",
        "report_filename": signals_report_name,
        "generated_at": "2026-01-01T12:00:00Z",
        "hiring_signals": {
            "enabled": True,
            "demonstrated_count": 1,
            "signals": [
                {
                    "title": "Strict Security Headers",
                    "status": "demonstrated",
                    "signal_dimension": "SECURITY",
                    "summary": "Enforces strict CSP without external requests.",
                    "confidence": 0.95,
                }
            ],
        },
        "repository_overview": {"name": "planted-issues"},
    }
    (reports_dir / signals_report_name).write_text(
        json.dumps(signals_report, indent=2), encoding="utf-8"
    )

    refresh_dashboard_ui(reports_dir, project_name="planted-issues", project_types=["python"])
    refresh_portfolio_dashboard_ui(
        reports_dir, project_name="planted-issues", project_types=["python"]
    )

    monkeypatch.setattr(
        server_mod,
        "render_html_to_pdf_bytes",
        lambda *args, **kwargs: b"%PDF-1.4\n%%EOF",
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    csp_violations: list[str] = []
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    page.add_init_script(
        """(() => {
            window.__cspViolations = [];
            document.addEventListener("securitypolicyviolation", (e) => {
                window.__cspViolations.push(e.violatedDirective + ": " + e.blockedURI);
            });
        })();"""
    )

    server = serve_dashboard(reports_dir)
    try:
        # 1. /defects: load, modal, triage POST, Blob PDF download
        page.goto(f"{server.url}/defects")
        expect(page.locator("#findings-container .finding-card").first).to_be_visible()

        info_btn = page.locator(".section-info-btn").first
        expect(info_btn).to_be_visible()
        info_btn.click()
        expect(page.locator("#section-doc-modal")).not_to_have_class(re.compile(r"\bhidden\b"))
        page.locator("#doc-modal-close-btn").click()

        page.locator("#findings-container .triage-status-select").first.select_option(
            "ACKNOWLEDGED"
        )
        expect(page.locator(".toast-notice.toast-success")).to_be_visible()

        with page.expect_download() as dl_info:
            page.locator("#export-pdf-menu-btn").click()
            page.locator("#export-pdf-standard-btn").click()
        assert dl_info.value.suggested_filename.endswith(".pdf")

        defects_csp = page.evaluate("() => window.__cspViolations")
        assert isinstance(defects_csp, list), (
            f"Expected CSP violations array on /defects, got {defects_csp!r}"
        )
        csp_violations.extend(defects_csp)

        # 2. /signals: load, modal, Blob PDF download
        page.goto(f"{server.url}/signals")
        expect(page.locator("#project-name")).to_be_visible()

        sig_info_btn = page.locator(".section-info-btn").first
        expect(sig_info_btn).to_be_visible()
        sig_info_btn.click()
        expect(page.locator("#section-doc-modal")).not_to_have_class(re.compile(r"\bhidden\b"))
        page.locator("#doc-modal-close-btn").click()

        with page.expect_download() as sig_dl_info:
            page.locator("#export-pdf-menu-btn").click()
            page.locator("#export-pdf-standard-btn").click()
        assert sig_dl_info.value.suggested_filename.endswith(".pdf")

        signals_csp = page.evaluate("() => window.__cspViolations")
        assert isinstance(signals_csp, list), (
            f"Expected CSP violations array on /signals, got {signals_csp!r}"
        )
        csp_violations.extend(signals_csp)

        assert isinstance(csp_violations, list) and csp_violations == [], (
            f"CSP violations detected: {csp_violations}"
        )
        assert page_errors == [], f"Page errors detected: {page_errors}"
        assert console_errors == [], f"Console errors detected: {console_errors}"
    finally:
        server.stop()


def test_signals_chunk_telemetry_and_two_option_pdf_export(
    tmp_path: Path,
    page: Page,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /signals default-collapsed chunk telemetry, consolidated view, and 2-option PDF."""
    from erboard.reporting import server as server_mod
    from erboard.reporting.html_dashboard import refresh_portfolio_dashboard_ui
    from tests.support.dashboard import serve_dashboard

    reports_dir = tmp_path / "telemetry-signals"
    reports_dir.mkdir(parents=True, exist_ok=True)

    captured_html: list[str] = []

    def _fake_pdf(html: str, *args, **kwargs) -> bytes:
        captured_html.append(html)
        return b"%PDF-1.4\n%%EOF"

    monkeypatch.setattr(server_mod, "render_html_to_pdf_bytes", _fake_pdf)

    report_v2_name = "telemetry-signals_hiring-signals_report_02012026_120000.json"
    report_v2 = {
        "repository": "telemetry-signals",
        "report_filename": report_v2_name,
        "generated_at": "2026-01-02T12:00:00Z",
        "duration_seconds": 28.4,
        "provider": "gemini",
        "model": "gemini-3.5-flash-lite",
        "providers": ["gemini"],
        "models": ["gemini-3.5-flash-lite"],
        "total_usage": {"input_tokens": 3000, "output_tokens": 750, "total_tokens": 3750},
        "statistics": {
            "agents_executed": 1,
            "prompt_tokens": 3000,
            "completion_tokens": 750,
            "total_tokens": 3750,
        },
        "hiring_signals": {
            "enabled": True,
            "demonstrated_count": 1,
            "context_tokens": 9000,
            "total_files_analyzed": 10,
            "chunks_analyzed": 2,
            "chunk_executions": [
                {
                    "chunk_index": 1,
                    "total_chunks": 2,
                    "files_count": 5,
                    "estimated_tokens": 4500,
                    "duration_seconds": 5.2,
                    "input_tokens": 1400,
                    "output_tokens": 350,
                    "total_tokens": 1750,
                    "raw_signals_count": 1,
                    "added_signals_count": 1,
                    "deduplicated_signals_count": 0,
                    "resumed": True,
                    "provider": "gemini",
                    "model": "gemini-3.5-flash-lite",
                },
                {
                    "chunk_index": 2,
                    "total_chunks": 2,
                    "files_count": 5,
                    "estimated_tokens": 4500,
                    "duration_seconds": 23.2,
                    "input_tokens": 1600,
                    "output_tokens": 400,
                    "total_tokens": 2000,
                    "raw_signals_count": 2,
                    "added_signals_count": 1,
                    "deduplicated_signals_count": 1,
                    "resumed": False,
                    "provider": "gemini",
                    "model": "gemini-3.5-flash-lite",
                },
            ],
            "signals": [
                {
                    "id": "hiring:1",
                    "title": "Clean Architecture Boundaries",
                    "status": "demonstrated",
                    "signal_dimension": "Architecture",
                    "summary": "Clear domain separation.",
                    "confidence": 0.94,
                }
            ],
        },
        "repository_overview": {"total_files": 10, "languages": ["Python"]},
    }
    report_v1_name = "telemetry-signals_hiring-signals_report_01012026_120000.json"
    report_v1 = {
        "repository": "telemetry-signals",
        "report_filename": report_v1_name,
        "generated_at": "2026-01-01T12:00:00Z",
        "duration_seconds": 8.0,
        "provider": "gemini",
        "model": "gemini-3.5-flash-lite",
        "total_usage": {"input_tokens": 1000, "output_tokens": 250, "total_tokens": 1250},
        "hiring_signals": {
            "enabled": True,
            "demonstrated_count": 1,
            "context_tokens": 4000,
            "chunks_analyzed": 1,
            "signals": [
                {
                    "id": "hiring:1",
                    "title": "Clean Architecture Boundaries",
                    "status": "demonstrated",
                    "signal_dimension": "Architecture",
                    "summary": "Clear domain separation.",
                    "confidence": 0.9,
                }
            ],
        },
        "repository_overview": {"total_files": 8, "languages": ["Python"]},
    }
    (reports_dir / report_v2_name).write_text(json.dumps(report_v2, indent=2), encoding="utf-8")
    (reports_dir / report_v1_name).write_text(json.dumps(report_v1, indent=2), encoding="utf-8")
    refresh_portfolio_dashboard_ui(
        reports_dir, project_name="telemetry-signals", project_types=["python"]
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    server = serve_dashboard(reports_dir)
    try:
        page.goto(f"{server.url}/signals")

        # 1. With chunk_executions: visible & collapsed by default
        sec = page.locator("#chunk-telemetry-section")
        wrapper = page.locator("#chunk-telemetry-table-wrapper")
        toggle_btn = page.locator("#toggle-chunk-telemetry-btn")
        expect(sec).to_be_visible()
        expect(wrapper).to_be_hidden()
        expect(toggle_btn).to_have_attribute("aria-expanded", "false")
        expect(page.locator("#fp-tokens")).to_contain_text("3,750 tokens")

        # 2. Expanding shows chunk rows, badges, dedup detail, outlier, and totals footer
        toggle_btn.click()
        expect(toggle_btn).to_have_attribute("aria-expanded", "true")
        expect(wrapper).to_be_visible()
        body_text = page.locator("#chunk-telemetry-table-body").inner_text()
        assert "Chunk 1 / 2" in body_text
        assert "Chunk 2 / 2" in body_text
        assert "RESUMED" in body_text.upper()
        assert "LIVE" in body_text.upper()
        assert "1 dedup" in body_text
        assert "OUTLIER" in body_text.upper()
        foot_text = page.locator("#chunk-telemetry-table-foot").inner_text()
        assert "3,750" in foot_text
        assert "28.40s" in foot_text

        # 3. Consolidated mode shows per-run rows
        page.locator("#portfolio-view-mode").select_option("consolidated")
        expect(page.locator("#chunk-telemetry-table-body")).to_contain_text("1,250")
        expect(page.locator("#chunk-telemetry-table-body")).to_contain_text("3,750")
        expect(page.locator("#chunk-telemetry-table-foot")).to_contain_text("5,000")

        # Switch back to Individual and collapse telemetry before PDF checks
        page.locator("#portfolio-view-mode").select_option("individual")
        toggle_btn.click()
        expect(wrapper).to_be_hidden()

        # 4. Standard PDF omits #chunk-telemetry-section
        with page.expect_download():
            page.locator("#export-pdf-menu-btn").click()
            page.locator("#export-pdf-standard-btn").click()
        assert len(captured_html) == 1
        assert 'id="chunk-telemetry-section"' not in captured_html[0]
        assert "print-include-telemetry" not in captured_html[0]

        # 5. Full Dossier + Telemetry PDF includes expanded telemetry even when collapsed on screen
        with page.expect_download():
            page.locator("#export-pdf-menu-btn").click()
            page.locator("#export-pdf-with-telemetry-btn").click()
        assert len(captured_html) == 2
        assert 'id="chunk-telemetry-section"' in captured_html[1]
        assert "print-include-telemetry" in captured_html[1]
        assert (
            'id="chunk-telemetry-table-wrapper" class="chunk-telemetry-table-wrapper"'
            in captured_html[1]
        )

        # 6. Mobile 375x812 dropdown stays inside viewport
        page.set_viewport_size({"width": 375, "height": 812})
        page.locator("#export-pdf-menu-btn").click()
        dropdown = page.locator("#export-pdf-dropdown")
        expect(dropdown).to_be_visible()
        box = dropdown.bounding_box()
        assert box is not None
        assert box["x"] >= 0
        assert box["x"] + box["width"] <= 375
        page.keyboard.press("Escape")
        expect(dropdown).to_be_hidden()

        assert page_errors == [], f"Page errors detected: {page_errors}"
        assert console_errors == [], f"Console errors detected: {console_errors}"
    finally:
        server.stop()

    # 7. Older report without chunk_executions hides #chunk-telemetry-section cleanly
    legacy_dir = tmp_path / "legacy-signals"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_name = "legacy-signals_hiring-signals_report_01012026_120000.json"
    legacy_report = {
        "repository": "legacy-signals",
        "report_filename": legacy_name,
        "generated_at": "2026-01-01T12:00:00Z",
        "hiring_signals": {
            "enabled": True,
            "demonstrated_count": 1,
            "context_tokens": 2500,
            "signals": [
                {
                    "id": "hiring:1",
                    "title": "Legacy Signal",
                    "status": "demonstrated",
                    "signal_dimension": "Architecture",
                    "summary": "Legacy report without chunk telemetry.",
                    "confidence": 0.9,
                }
            ],
        },
        "repository_overview": {"total_files": 4, "languages": ["Python"]},
    }
    (legacy_dir / legacy_name).write_text(json.dumps(legacy_report, indent=2), encoding="utf-8")
    refresh_portfolio_dashboard_ui(
        legacy_dir, project_name="legacy-signals", project_types=["python"]
    )

    legacy_errors: list[str] = []
    legacy_console: list[str] = []
    page.on(
        "console",
        lambda msg: legacy_console.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: legacy_errors.append(str(err)))

    legacy_server = serve_dashboard(legacy_dir)
    try:
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(f"{legacy_server.url}/signals")
        expect(page.locator("#project-name")).to_be_visible()
        expect(page.locator("#chunk-telemetry-section")).to_be_hidden()
        expect(page.locator("#fp-tokens")).to_contain_text("2,500 tokens")
        assert legacy_errors == []
        assert legacy_console == []
    finally:
        legacy_server.stop()
