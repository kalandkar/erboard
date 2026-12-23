from __future__ import annotations

import json
import re
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from erboard.cli import app
from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.policy.models import FailureThreshold, PolicyResult
from erboard.reporting import (
    DASHBOARD_UI_VERSION,
    FinalReviewReport,
    ResolvedEvidence,
    ReviewStatistics,
    _ensure_project_docs_json,
    persist_hiring_signals_dashboard,
    persist_html_dashboard,
    refresh_all_dashboards_ui,
    refresh_dashboard_ui,
    run_dashboard_server,
    scan_reports_dir,
)
from erboard.reporting.html_dashboard import (
    DEFECT_REVIEW_HERO_SUBTITLE,
    DEFECT_REVIEW_HERO_TITLE,
    TEMPLATES_DIR,
    generate_report_html,
    get_archetype_profile,
    get_reports_root_dir,
    list_available_projects,
    resolve_primary_project_type,
    sanitize_project_name,
)
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.config import resolve_review_config
from erboard.review.execution import AgentExecutionStatus, ReviewExecution
from erboard.review.state import ReviewState
from erboard.synthesis.models import ReviewSynthesis, ReviewTheme, SynthesizedFinding

runner = CliRunner()


def _create_sample_report(
    repo_name: str = "my-service",
    project_types: list[str] | None = None,
    fail_threshold: FailureThreshold = FailureThreshold.NONE,
    passed_gate: bool = True,
) -> FinalReviewReport:
    finding = SynthesizedFinding(
        id="finding-1",
        title="Insecure Token Validation",
        summary="JWT tokens are decoded without signature verification.",
        severity=FindingSeverity.HIGH,
        category=FindingCategory.SECURITY,
        confidence=0.95,
        impact="Unauthorized access to admin routes.",
        recommendation="Verify token signature with public key.",
        finding_ids=["security:1"],
        evidence_ids=["auth/jwt.py:42"],
    )
    theme = ReviewTheme(
        title="Authentication Hardening",
        summary="Authentication and token handling need cryptographic rigor.",
        finding_ids=["security:1"],
    )

    policy_res = PolicyResult(
        threshold=fail_threshold,
        matching_finding_ids=["security:1"] if not passed_gate else [],
        passed=passed_gate,
    )
    return FinalReviewReport(
        repository=repo_name,
        project_types=project_types or ["service"],
        executive_summary="Executive summary for architectural review.",
        themes=[theme],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=8,
            raw_findings=1,
            consolidated_findings=1,
            themes=1,
            total_tokens=15000,
            prompt_tokens=10000,
            completion_tokens=5000,
        ),
        duration_seconds=3.45,
        policy=policy_res,
    )


def test_archetype_resolution_and_profiles() -> None:
    # Exact mappings
    assert resolve_primary_project_type(["service"]) == "service"
    assert resolve_primary_project_type(["cli"]) == "cli"
    assert resolve_primary_project_type(["worker"]) == "worker"
    assert resolve_primary_project_type(["frontend"]) == "frontend"
    assert resolve_primary_project_type(["library"]) == "library"
    assert resolve_primary_project_type(["tooling"]) == "tooling"
    assert resolve_primary_project_type(["unknown"]) == "unknown"
    assert resolve_primary_project_type([]) == "unknown"
    assert resolve_primary_project_type(None) == "unknown"

    # Multi-type priority check
    assert resolve_primary_project_type(["cli", "tooling"]) == "cli"
    assert resolve_primary_project_type(["tooling", "cli"]) == "cli"
    assert resolve_primary_project_type(["service", "worker"]) == "service"

    # Profile lookup
    service_profile = get_archetype_profile("service")
    assert service_profile.project_type == "service"
    assert "Backend Service" in service_profile.title
    assert "Reliability" in service_profile.focus_categories
    assert service_profile.primary_color == "#6366f1"

    cli_profile = get_archetype_profile("cli")
    assert cli_profile.project_type == "cli"
    assert "CLI & Developer Tooling" in cli_profile.title
    assert "Developer Experience" in cli_profile.focus_categories
    assert cli_profile.primary_color == "#10b981"

    unknown_profile = get_archetype_profile("nonexistent")
    assert unknown_profile.project_type == "unknown"


def test_sanitize_project_name(tmp_path: Path) -> None:
    assert sanitize_project_name("my-repo") == "my-repo"
    assert sanitize_project_name("/path/to/my-repo") == "my-repo"
    assert sanitize_project_name("repo with spaces") == "repo_with_spaces"
    assert sanitize_project_name(None) == "engineering-review-board"

    sub_dir = tmp_path / "custom-project"
    sub_dir.mkdir()
    assert sanitize_project_name(str(sub_dir)) == "custom-project"


def test_html_dashboard_persistence_creates_directory_and_files(tmp_path: Path) -> None:
    mock_home = tmp_path / "home"
    mock_home.mkdir()

    report = _create_sample_report(
        repo_name="demo-cli",
        project_types=["cli", "tooling"],
    )
    review_cfg = resolve_review_config(
        repository=tmp_path,
        provider="gemini",
        model="gemini-2.5-flash",
    )

    t = datetime(2026, 10, 24, 13, 30, 15)
    target_dir, json_path = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=mock_home / ".erboard" / "reports",
        timestamp=t,
    )

    assert target_dir is not None
    assert json_path is not None
    assert target_dir.name == "demo-cli"
    assert json_path.name == "demo-cli_report_24102026_133015.json"
    assert json_path.exists()

    # Verify JSON structure and enriched metadata
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["repository"] == "demo-cli"
    assert payload["report_filename"] == "demo-cli_report_24102026_133015.json"
    assert payload["generated_at"] == t.isoformat()
    assert payload["provider"] == "gemini"
    assert payload["model"] == "gemini-2.5-flash"
    assert payload["detected_project_types"] == ["cli", "tooling"]
    assert len(payload["findings"]) == 1
    assert payload["findings"][0]["title"] == "Insecure Token Validation"
    assert payload["statistics"]["agents_executed"] == 8

    # Verify UI files generated once
    html_file = target_dir / "report.html"
    css_file = target_dir / "style.css"
    js_file = target_dir / "main.js"
    manifest_file = target_dir / "manifest.json"

    assert html_file.exists()
    assert css_file.exists()
    assert js_file.exists()
    assert manifest_file.exists()

    # Verify offline zero-CDN mandate and static intent-based hero title
    html_content = html_file.read_text(encoding="utf-8")
    assert "cdn.tailwindcss.com" not in html_content
    assert "https://" not in html_content  # Zero external assets in HTML
    assert "demo-cli" in html_content
    assert DEFECT_REVIEW_HERO_TITLE in html_content
    assert DEFECT_REVIEW_HERO_SUBTITLE in html_content
    assert "CLI & Developer Tooling View" not in html_content

    css_content = css_file.read_text(encoding="utf-8")
    assert "@media print" in css_content
    assert "print-color-adjust: exact" in css_content
    assert "--archetype-primary: #10b981" in css_content

    js_content = js_file.read_text(encoding="utf-8")
    assert "exportAsPdf" in js_content
    assert "window.print()" in js_content

    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest["project_name"] == "demo-cli"
    assert manifest["latest"] == "demo-cli_report_24102026_133015.json"
    assert len(manifest["reports"]) == 1
    assert manifest["reports"][0]["timestamp"] == "24102026_133015"
    assert manifest["reports"][0]["label"] == "24-10-2026 13:30:15"


def test_html_dashboard_never_overwrites_existing_ui_files(tmp_path: Path) -> None:
    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="stable-app")
    review_cfg = resolve_review_config(repository=tmp_path)

    t1 = datetime(2026, 10, 24, 10, 0, 0)
    target_dir, json1 = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t1,
    )
    assert target_dir is not None

    html_file = target_dir / "report.html"
    css_file = target_dir / "style.css"
    js_file = target_dir / "main.js"

    # Inject custom edits into UI files
    marker = "/* USER CUSTOM MODIFICATION */"
    html_file.write_text(f"<!-- {marker} -->\n" + html_file.read_text(encoding="utf-8"))
    css_file.write_text(f"{marker}\n" + css_file.read_text(encoding="utf-8"))
    js_file.write_text(f"{marker}\n" + js_file.read_text(encoding="utf-8"))

    # Run second review
    t2 = datetime(2026, 10, 24, 11, 0, 0)
    target_dir2, json2 = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t2,
    )

    assert target_dir2 == target_dir
    assert json2 is not None and json2 != json1
    assert json2.exists()
    assert json1.exists()

    # Verify custom user modifications were strictly preserved and not overwritten
    assert marker in html_file.read_text(encoding="utf-8")
    assert marker in css_file.read_text(encoding="utf-8")
    assert marker in js_file.read_text(encoding="utf-8")

    # Verify manifest has both reports sorted newest-first
    manifest = json.loads((target_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["latest"] == json2.name
    assert len(manifest["reports"]) == 2
    assert manifest["reports"][0]["filename"] == json2.name
    assert manifest["reports"][1]["filename"] == json1.name


def test_html_dashboard_refresh_ui_overwrites_existing_files(tmp_path: Path) -> None:
    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="refresh-app")
    review_cfg = resolve_review_config(repository=tmp_path)

    # Initial generation
    target_dir, _ = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
    )
    assert target_dir is not None

    html_file = target_dir / "report.html"
    css_file = target_dir / "style.css"
    js_file = target_dir / "main.js"

    # Inject custom edits into UI files
    marker = "/* USER CUSTOM MODIFICATION */"
    html_file.write_text(f"<!-- {marker} -->\n" + html_file.read_text(encoding="utf-8"))
    css_file.write_text(f"{marker}\n" + css_file.read_text(encoding="utf-8"))
    js_file.write_text(f"{marker}\n" + js_file.read_text(encoding="utf-8"))

    assert marker in html_file.read_text(encoding="utf-8")

    # Run with refresh_ui=True
    persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        refresh_ui=True,
    )

    # Verify custom user modifications were overwritten with fresh templates
    assert marker not in html_file.read_text(encoding="utf-8")
    assert marker not in css_file.read_text(encoding="utf-8")
    assert marker not in js_file.read_text(encoding="utf-8")


def test_html_dashboard_persists_evidence_details_and_resolved_evidence(
    tmp_path: Path,
) -> None:
    base_reports_dir = tmp_path / "reports"
    finding = SynthesizedFinding(
        id="finding-resolved-1",
        title="Unclosed Database Connection",
        summary="Pool exhaustion vulnerability.",
        severity=FindingSeverity.HIGH,
        category=FindingCategory.RELIABILITY,
        confidence=0.95,
        finding_ids=["reliability:1"],
        evidence_ids=["ev-68f3b408be484263"],
        evidence=["src/planted_service/database.py:1-10"],
        evidence_details=[
            ResolvedEvidence(
                evidence_id="ev-68f3b408be484263",
                path="src/planted_service/database.py",
                line_start=1,
                line_end=10,
                location="src/planted_service/database.py:1-10",
                role="data",
                excerpt="def get_connection():\n    return db.connect()",
                is_excerpt=True,
            )
        ],
    )
    report = FinalReviewReport(
        repository="evidence-app",
        project_types=["service"],
        executive_summary="Executive summary.",
        themes=[],
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=1,
            raw_findings=1,
            consolidated_findings=1,
        ),
    )
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, json_file = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
    )

    assert target_dir is not None
    assert json_file is not None and json_file.exists()

    data = json.loads(json_file.read_text(encoding="utf-8"))
    persisted_finding = data["findings"][0]

    assert persisted_finding["evidence"] == ["src/planted_service/database.py:1-10"]
    assert persisted_finding["evidence_ids"] == ["ev-68f3b408be484263"]
    assert len(persisted_finding["evidence_details"]) == 1
    ed = persisted_finding["evidence_details"][0]
    assert ed["evidence_id"] == "ev-68f3b408be484263"
    assert ed["path"] == "src/planted_service/database.py"
    assert ed["line_start"] == 1
    assert ed["line_end"] == 10
    assert ed["location"] == "src/planted_service/database.py:1-10"
    assert ed["role"] == "data"
    assert ed["excerpt"] == "def get_connection():\n    return db.connect()"
    assert ed["is_excerpt"] is True


def test_manifest_chronological_ordering(tmp_path: Path) -> None:
    target_dir = tmp_path / "ordering_test"
    target_dir.mkdir(parents=True)

    # Create 3 report files with varying timestamps
    f1 = target_dir / "ordering_test_report_24102026_090000.json"
    f2 = target_dir / "ordering_test_report_24102026_143000.json"
    f3 = target_dir / "ordering_test_report_25102026_080000.json"

    for f in (f1, f2, f3):
        f.write_text("{}", encoding="utf-8")

    manifest = scan_reports_dir(target_dir, project_name="ordering_test")
    assert manifest["latest"] == f3.name
    reports = manifest["reports"]
    assert len(reports) == 3
    assert reports[0]["filename"] == f3.name
    assert reports[1]["filename"] == f2.name
    assert reports[2]["filename"] == f1.name


def test_readonly_environment_graceful_handling(tmp_path: Path) -> None:
    report = _create_sample_report(repo_name="readonly-repo")
    review_cfg = resolve_review_config(repository=tmp_path)

    with patch("pathlib.Path.mkdir", side_effect=PermissionError("Read-only filesystem")):
        target_dir, json_path = persist_html_dashboard(
            report=report,
            review_config=review_cfg,
            base_dir=tmp_path / "readonly_dir",
        )
        assert target_dir is None
        assert json_path is None


def test_dashboard_server_static_and_api(tmp_path: Path) -> None:
    project_dir = tmp_path / "server_test"
    project_dir.mkdir()

    # Populate project directory with dashboard assets
    (project_dir / "report.html").write_text("<!DOCTYPE html><html><body>Dashboard</body></html>")
    (project_dir / "style.css").write_text("body { margin: 0; }")
    (project_dir / "main.js").write_text("console.log('dashboard');")
    (project_dir / "server_test_report_24102026_120000.json").write_text(
        json.dumps({"repository": "server_test"})
    )
    (project_dir / "manifest.json").write_text(
        json.dumps(
            {
                "project_name": "server_test",
                "latest": "server_test_report_24102026_120000.json",
                "reports": [
                    {
                        "filename": "server_test_report_24102026_120000.json",
                        "label": "24-10-2026 12:00:00",
                        "timestamp": "24102026_120000",
                    }
                ],
            }
        )
    )

    # Start server in non-blocking daemon thread
    server, port = run_dashboard_server(project_dir, port=0, open_browser=False, block=False)
    assert server.server_address[0] == "127.0.0.1"
    base_url = f"http://127.0.0.1:{port}"

    try:
        # Test /report.html
        with urllib.request.urlopen(f"{base_url}/report.html") as resp:
            assert resp.status == 200
            assert b"Dashboard" in resp.read()

        # Test / (redirect to report.html)
        with urllib.request.urlopen(f"{base_url}/") as resp:
            assert resp.status == 200
            assert b"Dashboard" in resp.read()

        # Test /style.css
        with urllib.request.urlopen(f"{base_url}/style.css") as resp:
            assert resp.status == 200
            assert b"margin: 0" in resp.read()

        # Test /api/reports endpoint
        with urllib.request.urlopen(f"{base_url}/api/reports") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["project_name"] == "server_test"
            assert data["latest"] == "server_test_report_24102026_120000.json"
            assert len(data["reports"]) == 1

    finally:
        server.shutdown()
        server.server_close()


def test_api_file_content_endpoint_security_and_reading(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    project_dir = tmp_path / "dashboard"
    project_dir.mkdir()

    # Create test files
    src_file = repo_dir / "src" / "app.py"
    src_file.parent.mkdir()
    src_file.write_text("print('hello')\nprint('world')\n", encoding="utf-8")

    env_file = repo_dir / ".env"
    env_file.write_text("SECRET_KEY=12345\n", encoding="utf-8")

    env_example = repo_dir / ".env.example"
    env_example.write_text("SECRET_KEY=dummy\n", encoding="utf-8")

    pem_file = repo_dir / "certs" / "server.pem"
    pem_file.parent.mkdir()
    pem_file.write_text("-----BEGIN RSA PRIVATE KEY-----\n", encoding="utf-8")

    ssh_file = repo_dir / ".ssh" / "id_rsa"
    ssh_file.parent.mkdir()
    ssh_file.write_text("ssh-private-key\n", encoding="utf-8")

    server, port = run_dashboard_server(
        project_dir, port=0, open_browser=False, block=False, repo_path=repo_dir
    )
    base_url = f"http://127.0.0.1:{port}"

    try:
        # 1. Normal file read
        with urllib.request.urlopen(f"{base_url}/api/file-content?path=src/app.py") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["path"] == "src/app.py"
            assert data["total_lines"] == 2
            assert "print('hello')" in data["content"]

        # 2. .env.example is allowed
        with urllib.request.urlopen(f"{base_url}/api/file-content?path=.env.example") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["path"] == ".env.example"

        # 3. Path traversal blocked (403)
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/file-content?path=../other.txt")
        assert exc_info.value.code == 403

        # 4. Sensitive .env blocked (403)
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/file-content?path=.env")
        assert exc_info.value.code == 403

        # 5. Sensitive .pem blocked (403)
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/file-content?path=certs/server.pem")
        assert exc_info.value.code == 403

        # 6. Sensitive .ssh/ path blocked (403)
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/file-content?path=.ssh/id_rsa")
        assert exc_info.value.code == 403

        # 7. Nonexistent file (404)
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/file-content?path=src/nonexistent.py")
        assert exc_info.value.code == 404

        # 8. Missing path parameter (400)
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/file-content")
        assert exc_info.value.code == 400

    finally:
        server.shutdown()
        server.server_close()


def test_cli_review_serve_flag_and_json_safety(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)
    state.execution = ReviewExecution(
        repository_name=state.repository.repository_name,
        repository_path=str(tmp_path),
        provider="gemini",
        model="gemini-2.5-flash",
        started_at=now,
        completed_at=now,
        duration_ms=10.0,
        status=AgentExecutionStatus.COMPLETED,
    )

    state.synthesis = ReviewSynthesis(
        findings=[],
        themes=[],
        executive_summary="Clean review.",
    )

    # Case 1: --format json MUST NEVER start server and output ONLY valid JSON
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=state),
        patch("erboard.reporting.server.run_dashboard_server") as mock_server,
    ):
        result = runner.invoke(app, ["review", str(tmp_path), "--format", "json", "--serve"])
        assert result.exit_code == 0
        mock_server.assert_not_called()
        parsed_stdout = json.loads(result.stdout)
        assert parsed_stdout["repository"] == state.repository.repository_name

    # Case 2: Explicit --serve in terminal mode starts server
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=state),
        patch("erboard.reporting.server.run_dashboard_server") as mock_server,
    ):
        result = runner.invoke(app, ["review", str(tmp_path), "--serve"])
        assert result.exit_code == 0
        mock_server.assert_called_once()

    # Case 3: Explicit --no-serve never starts server
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=state),
        patch("erboard.reporting.server.run_dashboard_server") as mock_server,
    ):
        result = runner.invoke(app, ["review", str(tmp_path), "--no-serve"])
        assert result.exit_code == 0
        mock_server.assert_not_called()


def test_html_dashboard_persists_consolidated_ids_and_consensus(tmp_path: Path) -> None:
    """Verify persist_html_dashboard writes reports with consolidated IDs, consensus, and themes."""
    base_reports_dir = tmp_path / "reports"
    now = datetime.now(UTC)

    intel = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intel)
    state.execution = ReviewExecution(
        repository_name="test-consensus-service",
        repository_path=str(tmp_path),
        provider="gemini",
        model="gemini-3.1-flash-lite",
        started_at=now,
        completed_at=now,
        duration_ms=500.0,
        status=AgentExecutionStatus.COMPLETED,
    )

    f1 = SynthesizedFinding(
        id=None,
        finding_ids=["security:1", "data-architecture:1"],
        title="SQL Injection Risk",
        summary="String concatenation in query.",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    f2 = SynthesizedFinding(
        id=None,
        finding_ids=["reliability:1", "architecture:1", "testing:1"],
        title="Uncaught Exception in Consumer",
        summary="Queue message drops without DLQ.",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    theme = ReviewTheme(
        title="Defensive Error Handling",
        summary="Error recovery patterns.",
        finding_ids=["reliability:1"],
    )

    state.synthesis = ReviewSynthesis(
        findings=[f1, f2],
        themes=[theme],
        executive_summary="Consolidated architectural summary.",
    )

    report = FinalReviewReport.from_review_state(state)
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, json_file = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
    )

    assert target_dir is not None
    assert json_file is not None and json_file.exists()

    payload = json.loads(json_file.read_text(encoding="utf-8"))
    findings = payload["findings"]
    assert len(findings) == 2

    sec_finding = next(f for f in findings if f["title"] == "SQL Injection Risk")
    rel_finding = next(f for f in findings if f["title"] == "Uncaught Exception in Consumer")

    # 1. Deterministic consolidated IDs
    assert sec_finding["id"] == "sec:1"
    assert rel_finding["id"] == "rel:1"

    # 2. Specialist provenance source IDs preserved
    assert sec_finding["finding_ids"] == ["security:1", "data-architecture:1"]
    assert rel_finding["finding_ids"] == ["reliability:1", "architecture:1", "testing:1"]

    # 3. Multi-agent consensus metadata
    assert sec_finding["source_agents"] == ["data-architecture", "security"]
    assert sec_finding["corroboration_count"] == 2

    assert rel_finding["source_agents"] == ["architecture", "reliability", "testing"]
    assert rel_finding["corroboration_count"] == 3

    # 4. Bidirectional theme resolution
    assert rel_finding["matched_themes"] == ["Defensive Error Handling"]


def test_html_dashboard_templates_contain_phase2_developer_utilities(tmp_path: Path) -> None:
    """Verify HTML, JS, and CSS templates contain Phase 2 UI features."""
    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="ui-test-app")
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, _ = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        refresh_ui=True,
    )

    assert target_dir is not None
    html_content = (target_dir / "report.html").read_text(encoding="utf-8")
    js_content = (target_dir / "main.js").read_text(encoding="utf-8")
    css_content = (target_dir / "style.css").read_text(encoding="utf-8")

    # 1. report.html controls
    assert 'id="sort-filter"' in html_content
    assert 'id="active-theme-banner"' not in html_content
    assert 'id="themes-section"' not in html_content

    # 2. main.js helpers and logic
    assert "findFindingsForTheme" in js_content
    assert "generateIssueMarkdown" in js_content
    assert "generateAiFixPrompt" in js_content
    assert "activeThemeFilter" in js_content
    assert "finding-id-badge" in js_content
    assert "consensus-badge" in js_content
    assert "theme-finding-pill" in js_content
    assert "finding-contributor-row" in js_content
    assert "theme-link-pill" not in js_content
    assert "High Consensus" in js_content
    assert "Corroborated" in js_content

    # 3. style.css rules
    assert ".finding-id-badge" in css_content
    assert ".theme-finding-pill" in css_content
    assert ".theme-filter-btn" in css_content
    assert ".consensus-badge" in css_content
    assert ".finding-action-btn" in css_content
    assert "@media print" in css_content
    assert ".finding-action-btn" in css_content


def test_persist_html_dashboard_includes_telemetry_and_repository_overview(
    tmp_path: Path,
) -> None:
    """Verify persist_html_dashboard includes agent_executions and repository_overview in JSON."""
    from datetime import UTC, datetime

    from erboard.core.agent import AgentResult
    from erboard.core.findings import Finding, FindingCategory, FindingSeverity
    from erboard.llm.models import LLMUsage
    from erboard.repository.intelligence import FileStatistics, RepositoryIntelligence
    from erboard.review.execution import AgentExecution, AgentExecutionStatus, ReviewExecution
    from erboard.review.state import ReviewState

    now = datetime.now(UTC)
    base_reports_dir = tmp_path / "reports"

    intel = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name="telemetry-dashboard-app",
        files=["src/main.py", "uv.lock", "pyproject.toml"],
        languages=["Python"],
        frameworks=["FastAPI"],
        package_managers=["uv"],
        dependency_manifests=["pyproject.toml", "uv.lock"],
        test_files=["tests/test_main.py"],
        ci_files=[".github/workflows/ci.yml"],
        infrastructure_files=["Dockerfile"],
        statistics=FileStatistics(total_files=3, total_lines=450),
        git={"branch": "main", "commit": "abcdef123456", "is_dirty": False},
    )
    state = ReviewState(repository=intel)

    sec_finding = Finding(
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
        title="Unsanitized Input in Shell Command",
        description="Shell execution without sanitization.",
        impact="Arbitrary command execution.",
        recommendation="Use shlex.quote or avoid shell=True.",
        confidence=0.98,
        evidence_ids=["ev-cmd1234567890ab"],
    )
    sec_result = AgentResult(
        agent_name="security",
        findings=[sec_finding],
        summary="Security flagged 1 command injection vulnerability.",
        usage=LLMUsage(input_tokens=1100, output_tokens=220, total_tokens=1320),
    )
    rel_result = AgentResult(
        agent_name="reliability",
        findings=[],
        summary="Reliability checked clean.",
        usage=LLMUsage(input_tokens=850, output_tokens=90, total_tokens=940),
    )
    state.add_result(sec_result)
    state.add_result(rel_result)

    state.execution = ReviewExecution(
        repository_name="telemetry-dashboard-app",
        repository_path=str(tmp_path),
        provider="gemini",
        model="gemini-2.5-flash",
        started_at=now,
        completed_at=now,
        duration_ms=3200.0,
        status=AgentExecutionStatus.COMPLETED,
        total_usage=LLMUsage(input_tokens=1950, output_tokens=310, total_tokens=2260),
        agents=[
            AgentExecution(
                agent_name="security",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=1,
                duration_ms=1800.0,
                usage=LLMUsage(input_tokens=1100, output_tokens=220, total_tokens=1320),
                result=sec_result,
            ),
            AgentExecution(
                agent_name="reliability",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=0,
                duration_ms=1400.0,
                usage=LLMUsage(input_tokens=850, output_tokens=90, total_tokens=940),
                result=rel_result,
            ),
            AgentExecution(
                agent_name="frontend-engineering",
                status=AgentExecutionStatus.SKIPPED,
                finding_count=0,
            ),
        ],
    )

    report = FinalReviewReport.from_review_state(state)
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, json_file = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
    )

    assert target_dir is not None
    assert json_file is not None and json_file.exists()

    payload = json.loads(json_file.read_text(encoding="utf-8"))

    # 1. Repository Overview verification
    assert "repository_overview" in payload
    repo_ov = payload["repository_overview"]
    assert repo_ov["languages"] == ["Python"]
    assert repo_ov["frameworks"] == ["FastAPI"]
    assert repo_ov["has_lockfile"] is True
    assert "uv.lock" in repo_ov["lockfiles"]
    assert repo_ov["git_branch"] == "main"
    assert repo_ov["git_is_dirty"] is False
    assert repo_ov["test_files_count"] == 1

    # 2. Agent Execution Telemetry verification
    assert "agent_executions" in payload
    agent_execs = payload["agent_executions"]
    assert len(agent_execs) == 24

    sec_entry = next(ae for ae in agent_execs if ae["name"] == "security")
    assert sec_entry["status"] == "findings"
    assert sec_entry["findings_count"] == 1
    assert sec_entry["duration_seconds"] == 1.8
    assert sec_entry["total_tokens"] == 1320

    rel_entry = next(ae for ae in agent_execs if ae["name"] == "reliability")
    assert rel_entry["status"] == "clean"
    assert rel_entry["findings_count"] == 0
    assert rel_entry["duration_seconds"] == 1.4

    fe_entry = next(ae for ae in agent_execs if ae["name"] == "frontend-engineering")
    assert fe_entry["status"] == "skipped"


def test_html_dashboard_templates_contain_phase3_telemetry_and_scorecard(
    tmp_path: Path,
) -> None:
    """Verify HTML, JS, and CSS templates contain Phase 3 UI features."""
    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="telemetry-ui-app")
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, _ = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        refresh_ui=True,
    )

    assert target_dir is not None
    html_content = (target_dir / "report.html").read_text(encoding="utf-8")
    js_content = (target_dir / "main.js").read_text(encoding="utf-8")
    css_content = (target_dir / "style.css").read_text(encoding="utf-8")

    # 1. report.html controls
    assert 'id="review-hero-card"' in html_content
    assert 'id="hero-review-title"' in html_content
    assert 'id="project-type-pills"' in html_content
    assert 'id="hero-tech-stack-section"' in html_content
    assert 'id="hero-tech-stack-grid"' in html_content
    assert 'id="discipline-scorecard-section"' in html_content
    assert 'id="scorecard-counter-pills"' in html_content
    assert 'id="discipline-grid"' in html_content
    assert (
        'id="execution-telemetry-section"' in html_content
        or 'id="telemetry-panel-section"' in html_content
    )
    assert 'id="telemetry-table-wrapper"' in html_content
    assert 'id="telemetry-table-body"' in html_content

    # 2. main.js helpers and logic
    assert "renderTechStackSection" in js_content
    assert "renderRepositoryOverview" in js_content
    assert "renderDisciplineScorecard" in js_content
    assert "filterFindingsByAgent" in js_content
    assert "renderTelemetryTable" in js_content
    assert "stack-filter-pill" in js_content
    assert "discipline-card-clean" in js_content
    assert "discipline-card-findings" in js_content
    assert "duration-bar-outlier" in js_content
    assert "scorecard-tab" in js_content

    # 3. style.css rules
    assert ".hero-card" in css_content
    assert ".hero-tech-stack-strip" in css_content
    assert ".stack-filter-pill" in css_content
    assert ".badge-archetype" in css_content
    assert ".discipline-card" in css_content
    assert ".discipline-card-clean" in css_content
    assert ".discipline-card-findings" in css_content
    assert ".discipline-card-skipped" in css_content
    assert ".duration-bar-outlier" in css_content
    assert "#hero-tech-stack-section" in css_content or "#repo-fingerprint-bar" in css_content
    assert "#discipline-scorecard-section" in css_content
    assert "#telemetry-panel-section" in css_content


def test_manifest_contains_ui_version_and_indexes_multiple_reports(
    tmp_path: Path,
) -> None:
    base_reports_dir = tmp_path / "reports"
    report1 = _create_sample_report(repo_name="multi-run-project")
    review_cfg = resolve_review_config(repository=tmp_path)

    t1 = datetime(2026, 10, 25, 10, 0, 0)
    target_dir, json1 = persist_html_dashboard(
        report=report1,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t1,
    )
    assert target_dir is not None

    t2 = datetime(2026, 10, 25, 11, 0, 0)
    _, json2 = persist_html_dashboard(
        report=report1,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t2,
    )

    manifest_file = target_dir / "manifest.json"
    assert manifest_file.exists()
    manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))

    assert manifest_data.get("ui_version") == DASHBOARD_UI_VERSION
    assert manifest_data["ui_version"] == "2.1"
    assert manifest_data["project_name"] == "multi-run-project"
    assert len(manifest_data["reports"]) == 2
    report_files = [r["filename"] for r in manifest_data["reports"]]
    assert json2.name == report_files[0]
    assert json1.name == report_files[1]
    assert manifest_data["latest"] == json2.name


def test_refresh_dashboard_ui_overwrites_templates_and_manifest(
    tmp_path: Path,
) -> None:
    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="refresh-ui-app")
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, _ = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
    )
    assert target_dir is not None

    html_file = target_dir / "report.html"
    html_file.write_text("OLD CORRUPTED HTML", encoding="utf-8")

    out_html, out_css, out_js, out_manifest = refresh_dashboard_ui(target_dir)
    assert out_html == html_file
    refreshed_html = html_file.read_text(encoding="utf-8")
    assert "OLD CORRUPTED HTML" not in refreshed_html
    assert 'id="compare-report-selector"' in refreshed_html
    assert 'id="view-mode-switcher"' in refreshed_html

    manifest_data = json.loads(out_manifest.read_text(encoding="utf-8"))
    assert manifest_data["ui_version"] == DASHBOARD_UI_VERSION


def test_html_dashboard_templates_contain_phase4_delta_comparator_and_triage(
    tmp_path: Path,
) -> None:
    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="phase4-dashboard")
    review_cfg = resolve_review_config(repository=tmp_path)

    target_dir, _ = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        refresh_ui=True,
    )
    assert target_dir is not None

    html_content = (target_dir / "report.html").read_text(encoding="utf-8")
    js_content = (target_dir / "main.js").read_text(encoding="utf-8")
    css_content = (target_dir / "style.css").read_text(encoding="utf-8")

    # 1. Delta Comparator controls in report.html
    assert 'id="compare-report-selector"' in html_content
    assert 'id="run-comparison-banner"' in html_content
    assert 'id="delta-kpi-total"' in html_content
    assert 'id="delta-kpi-crithigh"' in html_content
    assert 'id="delta-kpi-duration"' in html_content
    assert 'id="delta-kpi-tokens"' in html_content
    assert 'id="delta-filter-pills"' in html_content

    # 2. View Mode Switcher and Triage controls in report.html
    assert 'id="view-mode-switcher"' in html_content
    assert 'data-view-mode="card"' in html_content
    assert 'data-view-mode="file"' in html_content
    assert 'data-view-mode="table"' in html_content
    assert 'id="triage-filter"' in html_content

    # 3. main.js helpers and diff engine
    assert "computeFindingFingerprint" in js_content
    assert "computeRunComparison" in js_content
    assert "populateCompareSelector" in js_content
    assert "loadComparisonReport" in js_content
    assert "getTriageStorageKey" in js_content
    assert "getFindingTriageStatus" in js_content
    assert "setFindingTriageStatus" in js_content
    assert "renderFileGroupView" in js_content
    assert "renderCompactTableView" in js_content
    assert "erb_triage_" in js_content
    assert "delta-badge" in js_content

    # 4. style.css rules
    assert ".run-comparison-card" in css_content
    assert ".delta-pill" in css_content
    assert ".delta-badge" in css_content
    assert ".view-mode-btn" in css_content
    assert ".file-group-card" in css_content
    assert ".file-group-header" in css_content
    assert ".triage-status-select" in css_content
    assert ".findings-compact-table" in css_content


def test_list_available_projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reports_root = tmp_path / ".erboard" / "reports"
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    assert get_reports_root_dir() == reports_root
    # Empty initially
    assert list_available_projects() == []

    # Project 1: alpha-service
    p1 = reports_root / "alpha-service"
    p1.mkdir(parents=True)
    (p1 / "manifest.json").write_text(
        json.dumps(
            {
                "project_name": "alpha-service",
                "reports": [{"label": "20-10-2026 10:00:00", "filename": "rep1.json"}],
            }
        ),
        encoding="utf-8",
    )
    (p1 / "alpha-service_report_20102026_100000.json").write_text("{}", encoding="utf-8")

    # Project 2: beta-tool
    p2 = reports_root / "beta-tool"
    p2.mkdir(parents=True)
    (p2 / "manifest.json").write_text(
        json.dumps(
            {
                "project_name": "beta-tool",
                "reports": [{"label": "25-10-2026 12:00:00", "filename": "rep2.json"}],
            }
        ),
        encoding="utf-8",
    )
    (p2 / "beta-tool_report_25102026_120000.json").write_text("{}", encoding="utf-8")

    projects = list_available_projects()
    assert len(projects) == 2
    # Verify sorted latest first
    names = [p["project_name"] for p in projects]
    assert "alpha-service" in names
    assert "beta-tool" in names


def test_persist_html_dashboard_with_hiring_signals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify persist_html_dashboard serializes hiring_signals and UI assets have elements."""
    from erboard.reporting.models import HiringSignalItem, HiringSignalsReport

    monkeypatch.setenv("ERB_HOME", str(tmp_path))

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
        evidence_ids=["ev-1234567890abcdef"],
        evidence_details=[
            ResolvedEvidence(
                evidence_id="ev-1234567890abcdef",
                path="src/core.py",
                line_start=10,
                line_end=30,
                location="src/core.py:10-30",
                role="SERVICE",
                excerpt="class DomainService:\n    pass",
                is_excerpt=True,
            )
        ],
    )
    ph_report = HiringSignalsReport(
        enabled=True,
        project_types=["service", "cli"],
        executive_summary="Solid architectural execution across services.",
        technical_perspective="Senior engineers will appreciate decoupled boundaries.",
        nontechnical_perspective="Hiring managers will see strong delivery craft.",
        limitations="Static analysis only; throughput needs live benchmarks.",
        signals=[sig],
        demonstrated_count=1,
        potential_count=0,
        gap_count=0,
        unknown_count=0,
    )

    report = _create_sample_report("portfolio-app")
    report = report.model_copy(update={"hiring_signals": ph_report})

    review_cfg = resolve_review_config(
        repository=tmp_path,
        provider="gemini",
        model="gemini-2.5-flash",
    )
    target_dir, json_path = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=tmp_path / ".erboard" / "reports",
        refresh_ui=True,
    )
    assert target_dir is not None
    assert json_path is not None
    html_path = target_dir / "report.html"
    assert json_path.exists()
    assert html_path.exists()

    # 1. JSON payload check
    json_data = json.loads(json_path.read_text(encoding="utf-8"))
    assert "hiring_signals" in json_data
    ph_json = json_data["hiring_signals"]
    assert ph_json["enabled"] is True
    assert ph_json["demonstrated_count"] == 1
    assert ph_json["executive_summary"] == "Solid architectural execution across services."
    assert len(ph_json["signals"]) == 1
    assert ph_json["signals"][0]["title"] == "Decoupled Domain Layer"
    assert ph_json["signals"][0]["evidence_details"][0]["location"] == "src/core.py:10-30"

    # 2. report.html structure check: guarantees report.html is pure defect review
    html_content = html_path.read_text(encoding="utf-8")
    assert 'id="hiring-signals-section"' not in html_content
    assert 'id="portfolio-hiring-section"' not in html_content
    assert 'id="copy-hiring-dossier-btn"' not in html_content
    assert 'id="ph-signals-container"' not in html_content

    # 3. main.js functions check: pure defect review, no leftover portfolio renderers
    js_content = (html_path.parent / "main.js").read_text(encoding="utf-8")
    assert "renderPortfolioSignals" not in js_content
    assert "generateHiringDossierMarkdown" not in js_content


def test_persist_hiring_signals_dashboard_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from erboard.reporting.models import HiringSignalItem, HiringSignalsReport

    base_reports_dir = tmp_path / "reports"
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
        evidence_ids=["ev-1234567890abcdef"],
        evidence_details=[
            ResolvedEvidence(
                evidence_id="ev-1234567890abcdef",
                path="src/core.py",
                line_start=10,
                line_end=30,
                location="src/core.py:10-30",
                role="SERVICE",
                excerpt="class DomainService:\n    pass",
                is_excerpt=True,
            )
        ],
    )
    ph_report = HiringSignalsReport(
        enabled=True,
        project_types=["service", "cli"],
        executive_summary="Solid architectural execution across services.",
        technical_perspective="Senior engineers will appreciate decoupled boundaries.",
        nontechnical_perspective="Hiring managers will see strong delivery craft.",
        limitations="Static analysis only; throughput needs live benchmarks.",
        signals=[sig],
        demonstrated_count=1,
        potential_count=0,
        gap_count=0,
        unknown_count=0,
    )
    report = _create_sample_report("hiring-signals-app", project_types=["service", "cli"])
    report = report.model_copy(update={"hiring_signals": ph_report})

    review_cfg = resolve_review_config(
        repository=tmp_path,
        provider="gemini",
        model="gemini-2.5-flash",
    )

    # Run 1:
    t1 = datetime(2026, 10, 24, 16, 53, 14)
    target_dir1, json_file1 = persist_hiring_signals_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t1,
    )

    assert target_dir1 is not None
    assert json_file1 is not None
    assert target_dir1.name == "hiring-signals-app"
    assert json_file1.name == "hiring-signals-app_hiring-signals_report_24102026_165314.json"
    assert json_file1.exists()

    # Verify dedicated UI files and hiring-signals_manifest.json created
    html_file = target_dir1 / "hiring-signals-report.html"
    css_file = target_dir1 / "portfolio.css"
    js_file = target_dir1 / "portfolio.js"
    manifest_file = target_dir1 / "hiring-signals_manifest.json"

    assert html_file.exists()
    assert css_file.exists()
    assert js_file.exists()
    assert manifest_file.exists()
    assert not (target_dir1 / "portfolio_manifest.json").exists()

    # Standard review files MUST NOT be created
    assert not (target_dir1 / "report.html").exists()
    assert not (target_dir1 / "style.css").exists()
    assert not (target_dir1 / "main.js").exists()
    assert not (target_dir1 / "manifest.json").exists()

    # Check hiring-signals_manifest.json contents
    p_manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert p_manifest["project_name"] == "hiring-signals-app"
    assert p_manifest["latest"] == json_file1.name
    assert len(p_manifest["reports"]) == 1
    assert p_manifest["reports"][0]["filename"] == json_file1.name
    assert p_manifest["reports"][0]["timestamp"] == "24102026_165314"
    assert p_manifest["reports"][0]["label"] == "24-10-2026 16:53:14"

    # Run 2:
    t2 = datetime(2026, 10, 24, 17, 12, 14)
    target_dir2, json_file2 = persist_hiring_signals_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t2,
    )
    assert target_dir2 == target_dir1
    assert json_file2 is not None
    assert json_file2.name == "hiring-signals-app_hiring-signals_report_24102026_171214.json"
    assert json_file2 != json_file1

    p_manifest2 = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert p_manifest2["latest"] == json_file2.name
    assert len(p_manifest2["reports"]) == 2
    assert p_manifest2["reports"][0]["filename"] == json_file2.name
    assert p_manifest2["reports"][1]["filename"] == json_file1.name

    # Run 3: Same second conflict resolution (e.g. sequence suffix)
    target_dir3, json_file3 = persist_hiring_signals_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=t2,
    )
    assert json_file3 is not None
    assert json_file3.name == "hiring-signals-app_hiring-signals_report_24102026_171214_2.json"
    assert json_file3.exists()

    # Standard persist_html_dashboard must NOT include hiring signals reports in manifest.json
    # and must NOT create portfolio UI files
    std_dir, std_json = persist_html_dashboard(
        report=_create_sample_report("hiring-signals-app"),
        review_config=review_cfg,
        base_dir=base_reports_dir,
        timestamp=datetime(2026, 10, 24, 18, 0, 0),
    )
    assert std_dir == target_dir1
    assert std_json is not None
    std_manifest = json.loads((target_dir1 / "manifest.json").read_text(encoding="utf-8"))
    for rep in std_manifest["reports"]:
        assert "_hiring-signals_report_" not in rep["filename"]
    assert std_manifest["latest"] == std_json.name

    # Check template contents of hiring-signals-report.html, portfolio.js, portfolio.css
    html_content = html_file.read_text(encoding="utf-8")
    js_content = js_file.read_text(encoding="utf-8")
    css_content = css_file.read_text(encoding="utf-8")

    # View mode switcher (Individual vs Consolidated)
    assert 'id="portfolio-view-mode"' in html_content
    assert 'value="individual"' in html_content
    assert 'value="consolidated"' in html_content
    assert 'id="portfolio-report-selector"' in html_content

    # Hero scorecard & Interactive Perspective cards
    assert 'id="kpi-card-demonstrated"' in html_content
    assert 'id="kpi-card-potential"' in html_content
    assert 'id="kpi-card-gap"' in html_content
    assert 'id="kpi-card-unknown"' in html_content
    assert 'id="perspective-executive-body"' in html_content
    assert 'id="perspective-recruiter-body"' in html_content
    assert 'id="perspective-engineer-body"' in html_content
    assert 'data-lens="executive"' in html_content
    assert 'data-lens="recruiter"' in html_content
    assert 'data-lens="architect"' in html_content

    # 2-Option PDF Export Dropdown, Chunk Telemetry & 2-Tier Header
    assert 'id="export-pdf-menu-btn"' in html_content
    assert 'id="export-pdf-dropdown"' in html_content
    assert 'id="export-pdf-standard-btn"' in html_content
    assert 'id="export-pdf-with-telemetry-btn"' in html_content
    assert 'id="chunk-telemetry-section"' in html_content
    assert 'id="chunk-telemetry-table-wrapper"' in html_content
    assert 'id="toggle-chunk-telemetry-btn"' in html_content
    assert 'id="export-pdf-btn"' not in html_content
    assert "header-tier-1" in html_content
    assert "header-tier-2" in html_content
    assert 'id="fp-engine"' in html_content
    assert 'id="portfolio-footer"' in html_content

    # Signal dimension matrix & filters & density controls
    assert 'id="dimension-matrix-section"' in html_content
    assert 'id="dimension-chips-container"' in html_content
    assert 'id="signal-search"' in html_content
    assert 'id="active-lens-indicator"' in html_content
    assert 'id="status-filters"' in html_content
    assert 'id="dimension-filter"' in html_content
    assert 'id="signal-sort"' in html_content
    assert 'id="toggle-density-btn"' in html_content
    assert 'id="toggle-excerpts-btn"' in html_content

    # JS aggregation, deduplication, telemetry, PDF dropdown, and lens logic
    assert "loadAllReportsForConsolidatedView" in js_content
    assert "synthesizeConsolidatedReport" in js_content
    assert "renderReport" in js_content
    assert "renderChunkTelemetryTable" in js_content
    assert "positionExportPdfDropdown" in js_content
    assert "consolidateSignals" in js_content
    assert "areSimilarSignals" in js_content
    assert "formatLensText" in js_content
    assert "setLensFilter" in js_content
    assert "print-include-telemetry" in js_content
    assert "pdf-export-menu" not in js_content
    assert "export-compact-pdf-btn" not in js_content
    assert "export-full-pdf-btn" not in js_content
    assert "occurrence_count" in js_content
    assert "total_reports_count" in js_content
    assert "Verified in" in js_content
    assert "window.print()" in js_content
    assert "copyMarkdownDossier" in js_content

    # CSS styles & print rules
    assert ".dim-chip" in css_content
    assert ".perspective-card" in css_content
    assert ".active-lens-card" in css_content
    assert ".inline-file-pill" in css_content
    assert ".compact-card-view" in css_content
    assert ".signal-card" in css_content
    assert "@media print" in css_content
    assert "white-space: pre-wrap !important" in css_content
    assert "body.print-include-telemetry #chunk-telemetry-section" in css_content
    assert ".print-compact-mode" not in css_content


def test_signal_dimension_classification_guardrails():
    from erboard.reporting.models import _classify_signal_dimension

    # 1. DTO repository with "workflow" word -> Architecture (not CI/CD)
    dim1 = _classify_signal_dimension(
        title="Rigorous Layered Architecture & DTO Isolation",
        description="Encapsulates data transfer workflow through explicit DTO boundaries.",
        impact="Decouples presentation from domain logic.",
        evidence_paths=["backend/app/schemas/dto.py"],
    )
    assert dim1 == "Architecture"

    # 2. Real CI/CD automation -> CI/CD & Delivery
    dim2 = _classify_signal_dimension(
        title="Automated Test & Release Workflows",
        description="Comprehensive GitHub Actions build pipeline with Docker containerization.",
        impact="Automates continuous integration and package publishing.",
        evidence_paths=[".github/workflows/ci.yml", "Dockerfile"],
    )
    assert dim2 == "CI/CD & Delivery"

    # 3. ADR specification -> Documentation or Architecture
    dim3 = _classify_signal_dimension(
        title="Architecture Decision Records",
        description="Documented architectural tradeoffs and technology decisions.",
        impact="Provides clear decision rationale for engineering panels.",
        evidence_paths=["specs/adr-001.md"],
    )
    assert dim3 in ("Documentation", "Architecture")

    # 4. Frontend normalizer / query keys -> Engineering Craft
    dim4 = _classify_signal_dimension(
        title="Type-Safe React Query Key Factory",
        description="Centralized query key factory for caching consistency.",
        impact="Eliminates query invalidation bugs.",
        evidence_paths=["frontend/src/api/applicationKeys.ts"],
    )
    assert dim4 == "Engineering Craft"


def test_docs_json_generated_and_refreshed_on_persist_html_dashboard(tmp_path: Path) -> None:
    """Verify persist_html_dashboard creates docs.json, preserves on refresh_ui=False,
    overwrites on refresh_ui=True, and recreates if missing.
    """
    report = _create_sample_report(repo_name="my-service")
    review_cfg = resolve_review_config(repository=tmp_path)
    base_dir = tmp_path / "reports"

    target_dir, json_file = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=False,
    )
    assert target_dir is not None
    docs_path = target_dir / "docs.json"
    assert docs_path.is_file()

    payload = json.loads(docs_path.read_text(encoding="utf-8"))
    assert "sections" in payload
    assert "report_controls" in payload["sections"]
    assert "findings_explorer" in payload["sections"]

    # Preserve when refresh_ui=False
    docs_path.write_text('{"custom": true, "sections": {}}', encoding="utf-8")
    persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=False,
    )
    assert json.loads(docs_path.read_text(encoding="utf-8")).get("custom") is True

    # Overwrite when refresh_ui=True
    persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=True,
    )
    refreshed_payload = json.loads(docs_path.read_text(encoding="utf-8"))
    assert "custom" not in refreshed_payload
    assert "report_controls" in refreshed_payload["sections"]

    # Auto-create if missing
    docs_path.unlink()
    assert not docs_path.exists()
    persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=False,
    )
    assert docs_path.is_file()


def test_ensure_project_docs_json_helper(tmp_path: Path) -> None:
    """Verify _ensure_project_docs_json creates and refreshes docs.json."""
    docs = _ensure_project_docs_json(tmp_path)
    assert docs.is_file()
    docs.write_text('{"modified": true}', encoding="utf-8")
    _ensure_project_docs_json(tmp_path, refresh_ui=False)
    assert "modified" in docs.read_text(encoding="utf-8")
    _ensure_project_docs_json(tmp_path, refresh_ui=True)
    assert "sections" in docs.read_text(encoding="utf-8")


def test_docs_json_generated_and_refreshed_on_persist_hiring_signals_dashboard(
    tmp_path: Path,
) -> None:
    """Verify persist_hiring_signals_dashboard creates and refreshes docs.json."""
    from erboard.reporting.models import HiringSignalsReport

    report = _create_sample_report(repo_name="my-hiring-service")
    report.hiring_signals = HiringSignalsReport(
        signals=[],
        executive_summary="Executive summary test",
        recruiter_lens="Recruiter test",
        engineer_lens="Engineer test",
    )
    review_cfg = resolve_review_config(repository=tmp_path, include_hiring_signals=True)
    base_dir = tmp_path / "reports"

    target_dir, json_file = persist_hiring_signals_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=False,
    )
    assert target_dir is not None
    docs_path = target_dir / "docs.json"
    assert docs_path.is_file()

    # Preserve when refresh_ui=False
    docs_path.write_text('{"custom": true, "sections": {}}', encoding="utf-8")
    persist_hiring_signals_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=False,
    )
    assert json.loads(docs_path.read_text(encoding="utf-8")).get("custom") is True

    # Overwrite when refresh_ui=True
    persist_hiring_signals_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_dir,
        refresh_ui=True,
    )
    refreshed = json.loads(docs_path.read_text(encoding="utf-8"))
    assert "custom" not in refreshed
    assert "hiring_signals_explorer" in refreshed["sections"]


def test_refresh_all_dashboards_ui_refreshes_all_projects(tmp_path: Path) -> None:
    """Verify refresh_all_dashboards_ui refreshes docs.json and templates across projects."""
    p1 = tmp_path / "proj1"
    p2 = tmp_path / "proj2"
    p1.mkdir(parents=True)
    p2.mkdir(parents=True)

    (p1 / "manifest.json").write_text('{"project_name": "proj1", "reports": []}', encoding="utf-8")
    (p2 / "portfolio_manifest.json").write_text(
        '{"project_name": "proj2", "reports": []}', encoding="utf-8"
    )

    refreshed = refresh_all_dashboards_ui(base_dir=tmp_path)
    assert len(refreshed) == 2
    assert p1 in refreshed
    assert p2 in refreshed

    assert (p1 / "docs.json").is_file()
    assert (p2 / "docs.json").is_file()
    assert (p1 / "report.html").is_file()
    assert (p2 / "hiring-signals-report.html").is_file()
    assert (p2 / "hiring-signals_manifest.json").is_file()


def test_all_doc_keys_in_html_dashboards_match_docs_json() -> None:
    """Verify all data-doc-key attributes in HTML dashboards exist in docs.json."""
    import re

    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    docs_file = templates_dir / "docs.json"
    assert docs_file.is_file()

    docs_data = json.loads(docs_file.read_text(encoding="utf-8"))
    sections = docs_data.get("sections", {})

    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")

    key_regex = re.compile(r'data-doc-key="([^"]+)"')
    report_keys = set(key_regex.findall(report_html))
    hiring_keys = set(key_regex.findall(hiring_html))

    # Check that expected per-card and section keys are found
    expected_report_keys = {
        "report_controls",
        "header_run_selector",
        "header_compare_selector",
        "repository_fingerprint",
        "kpi_findings_ratio",
        "kpi_severity_breakdown",
        "kpi_priority_distribution",
        "kpi_review_telemetry",
        "delta_comparator",
        "executive_summary",
        "discipline_scorecard",
        "execution_telemetry",
        "findings_explorer",
    }
    expected_hiring_keys = {
        "hiring_view_controls",
        "hiring_mode_selector",
        "hiring_run_selector",
        "hiring_hero_scorecard",
        "hiring_tech_stack",
        "stakeholder_lenses",
        "lens_executive_brief",
        "lens_recruiter_manager",
        "lens_senior_architect",
        "dimension_matrix",
        "hiring_signals_explorer",
        "hiring_chunk_telemetry",
    }

    assert expected_report_keys.issubset(report_keys)
    assert expected_hiring_keys.issubset(hiring_keys)
    assert "architectural_themes" in sections
    assert "architectural_themes" not in report_keys
    assert "kpi_telemetry_strip" in sections

    for k in report_keys.union(hiring_keys):
        assert k in sections, f"Doc key '{k}' found in HTML but missing in docs.json['sections']"
        section_doc = sections[k]
        assert "title" in section_doc
        assert "what_it_is" in section_doc
        assert isinstance(section_doc.get("what_it_represents"), list)
        assert len(section_doc["what_it_represents"]) > 0
        assert isinstance(section_doc.get("what_it_does"), list)
        assert len(section_doc["what_it_does"]) > 0


def test_media_print_hides_section_info_btn_and_doc_modal() -> None:
    """Verify both style.css and portfolio.css hide .section-info-btn in @media print."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    port_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    for css in (style_css, port_css):
        assert "@media print" in css
        print_idx = css.index("@media print")
        print_section = css[print_idx:]
        assert ".section-info-btn" in print_section
        assert "#section-doc-modal" in print_section
        assert "display: none !important" in print_section


def test_exported_pdf_layout_exclusions_and_pagination() -> None:
    """Verify print styles exclude headers, view scorecards, and enforce pagination flow."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    port_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    # 1. style.css assertions: headers, scorecards hidden, break flow enforced
    style_print = style_css[style_css.index("@media print") :]
    assert ".top-header" in style_print
    assert "#report-controls-bar" in style_print
    assert "#discipline-scorecard-section" in style_print
    assert ".discipline-scorecard-section" in style_print
    has_style_break_after = (
        "break-after: avoid !important" in style_print
        or "page-break-after: avoid !important" in style_print
    )
    assert has_style_break_after
    assert ".evidence-header" in style_print
    assert ".evidence-code-header" in style_print
    assert ".finding-card" in style_print
    assert "break-inside: auto !important" in style_print

    # 2. portfolio.css assertions: top header and interactive filters hidden, flow enforced
    port_print = port_css[port_css.rindex("@media print") :]
    assert ".top-header" in port_print
    assert ".portfolio-header" in port_print
    assert "#portfolio-controls-bar" in port_print
    assert "#dimension-matrix-section" in port_print
    assert ".filter-bar" in port_print
    assert ".lens-card-footer" in port_print or ".lens-hint" in port_print
    has_port_break_after = (
        "break-after: avoid !important" in port_print
        or "page-break-after: avoid !important" in port_print
    )
    assert has_port_break_after
    assert ".signal-card" in port_print
    assert "break-inside: auto !important" in port_print
    assert ".evidence-file-header" in port_print


def test_exported_pdf_kpi_grid_2x2_and_text_wrapping() -> None:
    """Verify print styles render KPI blocks in 2x2 grid without text clipping."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    port_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    style_print = style_css[style_css.index("@media print") :]
    # KPI 2x2 grid in style.css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr)) !important" in style_print
    # Text truncation disabled
    assert "white-space: normal !important" in style_print
    assert "overflow-wrap: anywhere !important" in style_print
    assert "overflow: visible !important" in style_print
    assert ".sev-desc" in style_print
    assert ".findings-compact-table" in style_print

    # KPI 2x2 grid in portfolio.css
    port_print = port_css[port_css.rindex("@media print") :]
    assert "grid-template-columns: repeat(2, minmax(0, 1fr)) !important" in port_print


def test_server_api_export_pdf_endpoint(tmp_path: Path) -> None:
    """Verify DashboardRequestHandler POST /api/export-pdf returns 200 and PDF stream."""
    import io
    from unittest.mock import patch

    from erboard.reporting.server import DashboardRequestHandler

    proj_dir = tmp_path / "test-proj"
    proj_dir.mkdir(parents=True, exist_ok=True)

    fake_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

    class TestHandler(DashboardRequestHandler):
        def __init__(self, req_body: bytes, path: str = "/api/export-pdf"):
            self.rfile = io.BytesIO(req_body)
            self.wfile = io.BytesIO()
            self.headers = {
                "Content-Length": str(len(req_body)),
                "Content-Type": "application/json",
            }
            self.path = path
            self.directory = str(proj_dir)
            self.entry_page = "report.html"
            self.client_address = ("127.0.0.1", 12345)
            self._code = 0
            self._headers: dict[str, str] = {}

        def send_response(self, code: int, message: str | None = None) -> None:
            self._code = code

        def send_header(self, keyword: str, value: str) -> None:
            self._headers[keyword] = value

        def end_headers(self) -> None:
            pass

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            self._code = code

    payload = {
        "html": "<!DOCTYPE html><html><body>Report Content</body></html>",
        "filename": "my_test_report.pdf",
    }
    req_bytes = json.dumps(payload).encode("utf-8")
    handler = TestHandler(req_bytes)

    with patch(
        "erboard.reporting.server.render_html_to_pdf_bytes", return_value=fake_pdf
    ) as mock_render:
        handler.do_POST()
        assert handler._code == 200
        assert handler._headers.get("Content-Type") == "application/pdf"
        assert 'attachment; filename="my_test_report.pdf"' in handler._headers.get(
            "Content-Disposition", ""
        )
        assert handler.wfile.getvalue() == fake_pdf
        mock_render.assert_called_once()


def test_server_api_export_pdf_fallback(tmp_path: Path) -> None:
    """Verify DashboardRequestHandler POST /api/export-pdf returns 501 when engine unavailable."""
    import io
    from unittest.mock import patch

    from erboard.reporting.server import DashboardRequestHandler

    proj_dir = tmp_path / "test-proj"
    proj_dir.mkdir(parents=True, exist_ok=True)

    class TestHandler(DashboardRequestHandler):
        def __init__(self, req_body: bytes, path: str = "/api/export-pdf"):
            self.rfile = io.BytesIO(req_body)
            self.wfile = io.BytesIO()
            self.headers = {
                "Content-Length": str(len(req_body)),
                "Content-Type": "application/json",
            }
            self.path = path
            self.directory = str(proj_dir)
            self.entry_page = "report.html"
            self.client_address = ("127.0.0.1", 12345)
            self._code = 0
            self._headers: dict[str, str] = {}

        def send_response(self, code: int, message: str | None = None) -> None:
            self._code = code

        def send_header(self, keyword: str, value: str) -> None:
            self._headers[keyword] = value

        def end_headers(self) -> None:
            pass

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            self._code = code

    payload = {
        "html": "<!DOCTYPE html><html><body>Report Content</body></html>",
        "filename": "my_report.pdf",
    }
    handler = TestHandler(json.dumps(payload).encode("utf-8"))

    with patch("erboard.reporting.server.render_html_to_pdf_bytes", return_value=None):
        handler.do_POST()
        assert handler._code == 501
        res_json = json.loads(handler.wfile.getvalue().decode("utf-8"))
        assert res_json.get("status") == "fallback"


def test_is_loopback_client() -> None:
    """Verify _is_loopback_client accepts loopback/localhost and rejects LAN/remote hosts."""
    from erboard.reporting.server import _is_loopback_client

    for addr in ("127.0.0.1", "127.0.1.1", "::1", "::1%lo0", "::ffff:127.0.0.1", "localhost"):
        assert _is_loopback_client(addr) is True

    for addr in ("192.168.1.50", "10.0.0.5", "8.8.8.8", "::ffff:192.168.1.50", "", None):
        assert _is_loopback_client(addr) is False


def test_server_api_export_pdf_blocks_non_loopback_clients(tmp_path: Path) -> None:
    """Verify POST /api/export-pdf returns 403 JSON and skips rendering for non-loopback IPs."""
    import io
    from unittest.mock import patch

    from erboard.reporting.server import DashboardRequestHandler

    proj_dir = tmp_path / "test-proj"
    proj_dir.mkdir(parents=True, exist_ok=True)

    class TestHandler(DashboardRequestHandler):
        def __init__(self, req_body: bytes, client_ip: str):
            self.rfile = io.BytesIO(req_body)
            self.wfile = io.BytesIO()
            self.headers = {
                "Content-Length": str(len(req_body)),
                "Content-Type": "application/json",
            }
            self.path = "/api/export-pdf"
            self.directory = str(proj_dir)
            self.entry_page = "report.html"
            self.client_address = (client_ip, 54321)
            self._code = 0
            self._headers: dict[str, str] = {}

        def send_response(self, code: int, message: str | None = None) -> None:
            self._code = code

        def send_header(self, keyword: str, value: str) -> None:
            self._headers[keyword] = value

        def end_headers(self) -> None:
            pass

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            self._code = code

    payload = {
        "html": "<!DOCTYPE html><html><body>Untrusted HTML</body></html>",
        "filename": "remote.pdf",
    }
    handler = TestHandler(json.dumps(payload).encode("utf-8"), client_ip="192.168.1.50")

    with patch("erboard.reporting.server.render_html_to_pdf_bytes") as mock_render:
        handler.do_POST()
        assert handler._code == 403
        mock_render.assert_not_called()
        res_json = json.loads(handler.wfile.getvalue().decode("utf-8"))
        assert res_json.get("status") == 403
        assert "localhost" in res_json.get("error", "").lower()


def test_render_html_to_pdf_bytes_cli_invocation(tmp_path: Path) -> None:
    """Verify render_html_to_pdf_bytes runs headless browser with no-header flags and cleans up."""
    import subprocess
    from unittest.mock import patch

    from erboard.reporting.server import render_html_to_pdf_bytes

    fake_pdf = b"%PDF-1.4 CLI generated pdf bytes"
    captured_cmd: list[str] = []

    def fake_subprocess_run(cmd, **kwargs):
        nonlocal captured_cmd
        captured_cmd = list(cmd)
        for arg in cmd:
            if arg.startswith("--print-to-pdf="):
                pdf_dest = Path(arg.split("=", 1)[1])
                pdf_dest.write_bytes(fake_pdf)
        return subprocess.CompletedProcess(cmd, 0)

    with (
        patch(
            "erboard.reporting.server.find_headless_browser_binary",
            return_value="/usr/bin/google-chrome",
        ),
        patch("subprocess.run", side_effect=fake_subprocess_run) as mock_run,
    ):
        result = render_html_to_pdf_bytes("<html><body>Audit Document</body></html>", tmp_path)
        assert result == fake_pdf
        assert mock_run.called
        assert "--no-pdf-header-footer" in captured_cmd
        assert "--print-to-pdf-no-header" in captured_cmd

        # Check temporary files cleaned up
        remaining_tmp = list(tmp_path.glob(".tmp_export_*"))
        assert len(remaining_tmp) == 0


def test_frontend_js_and_css_pdf_integration() -> None:
    """Verify main.js, portfolio.js, and CSS include export-pdf, footers, and margins."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    port_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    port_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    assert 'fetch("/api/export-pdf"' in main_js
    assert 'fetch("/api/export-pdf"' in port_js
    # Verify tight 4mm-5mm bottom margin with running footer in @page
    assert "margin: 6mm 7mm 10mm 7mm" in style_css
    assert "margin: 6mm 7mm 10mm 7mm" in port_css
    # Running footers with Defect Review and page numbers
    assert "Defect Review" in style_css
    assert "Generated by ERBoard" in style_css
    assert 'footer_label: "Defect Review • Generated by ERBoard"' in main_js
    assert "counter(page)" in style_css
    assert "counter(pages)" in style_css
    assert "Hiring Signals" in port_css
    assert "Generated by ERBoard" in port_css
    assert "counter(page)" in port_css
    assert "counter(pages)" in port_css
    # 2x2 KPI grid in both stylesheets
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in style_css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in port_css


def test_portfolio_print_theme_and_snapshot_clone() -> None:
    """Verify portfolio.css enforces light print theme and portfolio.js strips dark attributes."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    port_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    port_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    # portfolio.js sets data-theme="light", removes dark, adds light-print-mode on clone
    assert 'clone.setAttribute("data-theme", "light")' in port_js
    assert 'clone.classList.remove("dark")' in port_js
    assert 'clone.classList.add("light-print-mode")' in port_js

    # Live details/summary state preservation
    assert "liveDetails.forEach" in port_js
    assert 'footer_label: "Hiring Signals • Generated by ERBoard"' in port_js

    # portfolio.css overrides variables in @media print
    print_idx = port_css.rindex("@media print")
    print_section = port_css[print_idx:]

    assert "--bg-base: #ffffff !important" in print_section
    assert "--text-primary: #0f172a !important" in print_section
    assert "--border-color: #cbd5e1 !important" in print_section
    assert "grid-template-columns: repeat(2, minmax(0, 1fr)) !important" in print_section

    # Stakeholder lenses & footer excluded from print
    assert "#stakeholder-lenses-section" in print_section
    assert ".perspectives-grid" in print_section
    assert "#portfolio-footer" in print_section

    # High-contrast signal title and card rules in @media print
    assert ".signal-title" in print_section
    assert "color: #0f172a !important" in print_section
    assert ".fingerprint-grid" in print_section
    assert "background: #f8fafc !important" in print_section


def test_server_running_footer_injection_and_fallback(tmp_path: Path) -> None:
    """Verify server.py injects running footer CSS and supports footer verification."""
    from erboard.reporting.server import (
        DEFECT_REVIEW_FOOTER_LABEL,
        HIRING_SIGNALS_FOOTER_LABEL,
        RUNNING_FOOTER_CSS,
        _pdf_has_running_footer,
        ensure_running_footer_styles,
        resolve_footer_label,
    )

    assert DEFECT_REVIEW_FOOTER_LABEL == "Defect Review • Generated by ERBoard"
    assert "@bottom-left" in RUNNING_FOOTER_CSS
    assert "@bottom-right" in RUNNING_FOOTER_CSS
    assert "Defect Review" in RUNNING_FOOTER_CSS
    assert "Generated by ERBoard" in RUNNING_FOOTER_CSS

    html = "<html><head><title>Test</title></head><body>Hello</body></html>"
    injected = ensure_running_footer_styles(html)
    assert "erboard-running-footer-style" in injected
    assert "@bottom-left" in injected
    assert "Defect Review \\2022  Generated by ERBoard" in injected

    # Already containing footer styles
    assert ensure_running_footer_styles(injected) == injected

    # Check footer detection
    fake_pdf_with_footer = b"%PDF-1.4\nDefect Review \xe2\x80\xa2 Generated by ERBoard\n%%EOF"
    assert _pdf_has_running_footer(fake_pdf_with_footer) is True

    # Check resolve_footer_label honors explicit requested_label first
    assert (
        resolve_footer_label(
            html='<link href="portfolio.css">',
            filename="project_hiring-signals_report.pdf",
            requested_label=DEFECT_REVIEW_FOOTER_LABEL,
        )
        == DEFECT_REVIEW_FOOTER_LABEL
    )

    # Check resolve_footer_label structural markers & filename fallback
    assert (
        resolve_footer_label(filename="project_hiring-signals_report.json")
        == HIRING_SIGNALS_FOOTER_LABEL
    )
    assert resolve_footer_label(html='<link href="portfolio.css">') == HIRING_SIGNALS_FOOTER_LABEL
    assert (
        resolve_footer_label(html='<footer id="portfolio-footer"></footer>')
        == HIRING_SIGNALS_FOOTER_LABEL
    )
    assert (
        resolve_footer_label(html='<span class="brand-badge">ERB SIGNALS</span>')
        == HIRING_SIGNALS_FOOTER_LABEL
    )


def test_defect_review_snapshot_with_hiring_signals_text_uses_defect_footer(
    tmp_path: Path,
) -> None:
    """Verify report.html mentioning 'hiring-signals' still renders Defect Review footer."""
    import subprocess
    from unittest.mock import patch

    from erboard.reporting.server import (
        DEFECT_REVIEW_FOOTER_LABEL,
        ensure_running_footer_styles,
        render_html_to_pdf_bytes,
        resolve_footer_label,
    )

    report_snapshot = (
        '<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"></head>'
        "<body><section class='finding-card'>"
        "<p class='finding-description'>"
        "Ensure hiring-signals is excluded from standard reviews."
        "</p>"
        "</section></body></html>"
    )

    assert (
        resolve_footer_label(html=report_snapshot, filename="erboard_defect_report.pdf")
        == DEFECT_REVIEW_FOOTER_LABEL
    )
    styled_html = ensure_running_footer_styles(report_snapshot)
    assert "Defect Review \\2022  Generated by ERBoard" in styled_html
    assert "Hiring Signals" not in styled_html

    captured_html = ""

    def fake_subprocess_run(cmd, **kwargs):
        nonlocal captured_html
        for arg in cmd:
            if arg.startswith("--print-to-pdf="):
                pdf_dest = Path(arg.split("=", 1)[1])
                pdf_dest.write_bytes(
                    b"%PDF-1.4\nDefect Review \xe2\x80\xa2 Generated by ERBoard\n%%EOF"
                )
        tmp_html_uri = cmd[-1]
        tmp_html_path = Path(tmp_html_uri.removeprefix("file://"))
        captured_html = tmp_html_path.read_text(encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0)

    with (
        patch(
            "erboard.reporting.server.find_headless_browser_binary",
            return_value="/usr/bin/google-chrome",
        ),
        patch("subprocess.run", side_effect=fake_subprocess_run),
    ):
        pdf_bytes = render_html_to_pdf_bytes(
            report_snapshot,
            tmp_path,
            filename="erboard_defect_report.pdf",
        )

    assert pdf_bytes is not None
    assert "Defect Review \\2022  Generated by ERBoard" in captured_html
    assert "Hiring Signals" not in captured_html


def test_dashboard_server_serves_docs_json(tmp_path: Path) -> None:
    """Verify DashboardRequestHandler serves GET /docs.json with HTTP 200 and application/json."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    docs_content = (templates_dir / "docs.json").read_text(encoding="utf-8")
    (tmp_path / "docs.json").write_text(docs_content, encoding="utf-8")

    server, port = run_dashboard_server(tmp_path, port=0, open_browser=False, block=False)
    try:
        url = f"http://127.0.0.1:{port}/docs.json"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            assert resp.status == 200
            content_type = resp.headers.get("Content-Type", "")
            assert "application/json" in content_type
            body = resp.read().decode("utf-8")
            data = json.loads(body)
            assert "sections" in data
    finally:
        server.shutdown()
        server.server_close()


def test_build_agent_execution_reports_omits_hiring_signals_when_not_run() -> None:
    """Verify build_agent_execution_reports omits hiring-signals when not executed."""
    from erboard.reporting.models import build_agent_execution_reports

    state = ReviewState()
    reports = build_agent_execution_reports(state)
    names = [r.name for r in reports]
    assert "hiring-signals" not in names
    assert "portfolio-hiring" not in names
    assert len(reports) == 24


def test_build_agent_execution_reports_includes_hiring_signals_when_run() -> None:
    """Verify build_agent_execution_reports includes hiring-signals when executed."""
    from erboard.reporting.models import build_agent_execution_reports
    from erboard.review.execution import AgentExecution

    state = ReviewState(
        execution=ReviewExecution(
            repository_name="test",
            repository_path="/tmp/test",
            provider="gemini",
            model="gemini-2.5-flash",
            started_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
            duration_ms=1000.0,
            status=AgentExecutionStatus.COMPLETED,
            agents=[
                AgentExecution(
                    agent_name="hiring-signals",
                    status=AgentExecutionStatus.COMPLETED,
                    finding_count=0,
                    duration_ms=500.0,
                ),
            ],
        )
    )
    reports = build_agent_execution_reports(state)
    names = [r.name for r in reports]
    assert "hiring-signals" in names
    assert len(reports) == 25


def test_scorecard_styling_and_client_side_filter() -> None:
    """Verify main.js filters skipped hiring-signals and style.css is compact."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")

    assert "hiring-signals" in main_js
    assert "portfolio-hiring" in main_js
    assert "padding: 0.625rem 0.875rem;" in style_css
    assert "gap: 0.3125rem;" in style_css


def test_ui_polish_collapse_toggle_and_explorer_toolbar() -> None:
    """Verify themed collapse button with chevron icon and 2-row Findings Explorer toolbar."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")

    # 1. Telemetry collapse button
    assert 'class="collapse-toggle-btn' in report_html
    assert 'class="collapse-toggle-icon"' in report_html
    assert 'class="collapse-toggle-label"' in report_html
    assert ".collapse-toggle-btn" in style_css
    assert "aria-expanded" in main_js

    # 2. Findings Explorer 2-Row Toolbar
    assert "findings-explorer-header" in report_html
    assert "findings-toolbar-row1" in report_html
    assert "findings-toolbar-row2" in report_html
    assert "view-switcher-label" in report_html
    assert "Filter By:" in report_html
    assert "view-mode-switcher" in report_html

    # 3. View Switcher theme blue active state
    assert ".view-mode-btn.active" in style_css
    assert "linear-gradient(135deg, #2563eb, #3b82f6)" in style_css


def test_hiring_signals_manifest_generation_and_server_fallback(tmp_path: Path) -> None:
    """Verify hiring-signals_manifest.json generation, server serving, and fallback."""
    project_dir = tmp_path / "hiring_server_test"
    project_dir.mkdir(parents=True)
    report_file = project_dir / "hiring_server_test_hiring-signals_report_24102026_120000.json"
    report_file.write_text(json.dumps({"repository": "hiring_server_test"}), encoding="utf-8")

    from erboard.reporting.html_dashboard import update_hiring_signals_manifest

    manifest_path = update_hiring_signals_manifest(
        directory=project_dir,
        project_name="hiring_server_test",
        project_types=["python"],
    )
    assert manifest_path.name == "hiring-signals_manifest.json"
    assert manifest_path.is_file()
    assert not (project_dir / "portfolio_manifest.json").exists()

    server, port = run_dashboard_server(project_dir, port=0, open_browser=False, block=False)
    base_url = f"http://127.0.0.1:{port}"
    try:
        # 1. Fetch direct hiring-signals_manifest.json
        with urllib.request.urlopen(f"{base_url}/hiring-signals_manifest.json") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["project_name"] == "hiring_server_test"

        # 2. Fetch /portfolio_manifest.json fallback when only hiring-signals_manifest.json exists
        with urllib.request.urlopen(f"{base_url}/portfolio_manifest.json") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["project_name"] == "hiring_server_test"

        # 3. Fetch /api/hiring-signals-reports endpoint
        with urllib.request.urlopen(f"{base_url}/api/hiring-signals-reports") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["project_name"] == "hiring_server_test"
            assert len(data["reports"]) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_failed_agent_status_message_button_and_modal() -> None:
    """Verify failed agent errors render compact status-message-btn and popup modal."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")

    # 1. HTML Modal structure
    assert 'id="status-message-modal"' in report_html
    assert 'id="status-modal-badge"' in report_html
    assert 'id="status-modal-title"' in report_html
    assert 'id="status-modal-subtitle"' in report_html
    assert 'id="status-modal-message"' in report_html
    assert 'id="status-modal-copy-btn"' in report_html
    assert 'id="status-modal-close-btn"' in report_html
    assert 'id="status-modal-dismiss-btn"' in report_html

    # 2. main.js button rendering & event delegation
    assert "status-message-btn" in main_js
    assert "status-cell-wrapper" in main_js
    assert "scorecard-msg-btn" in main_js
    assert "data-status-message" in main_js
    assert "openStatusModal" in main_js
    assert "closeStatusModal" in main_js
    assert "copyStatusMessage" in main_js

    # 3. style.css layout guards and modal styling
    assert ".status-cell-wrapper" in style_css
    assert ".status-message-btn" in style_css
    assert ".scorecard-msg-btn" in style_css
    assert ".status-modal-pre" in style_css
    assert ".status-modal-card" in style_css
    assert "#status-message-modal" in style_css
    assert "#telemetry-table-wrapper" in style_css


def test_report_html_section_ordering() -> None:
    """Verify optimal executive & developer section ordering in report.html."""
    html = (TEMPLATES_DIR / "report.html").read_text(encoding="utf-8")

    pos_hero = html.find('id="review-hero-card"')
    pos_tech_stack = html.find('id="hero-tech-stack-section"')
    pos_delta = html.find('id="run-comparison-banner"')
    pos_exec = html.find('id="executive-summary-section"')
    pos_themes = html.find('id="themes-section"')
    pos_scorecard = html.find('id="discipline-scorecard-section"')
    pos_findings = html.find('id="findings-explorer-section"')
    pos_telemetry = html.find('id="execution-telemetry-section"')

    assert pos_hero != -1
    assert pos_tech_stack != -1
    assert pos_delta != -1
    assert pos_exec != -1
    assert pos_themes == -1, "Themes section must not be present in report.html"
    assert pos_scorecard != -1
    assert pos_findings != -1
    assert pos_telemetry != -1

    # Strict progression ordering:
    assert pos_hero < pos_tech_stack, "Hero header must precede tech stack sub-card"
    assert pos_tech_stack < pos_delta, "Tech stack sub-card must precede delta comparison"
    assert pos_delta < pos_exec, "Hero card must appear before Executive Summary"
    assert pos_exec < pos_scorecard, "Discipline Scorecard must appear after Executive Summary"
    assert pos_scorecard < pos_findings, (
        "Discipline Scorecard must appear directly above Findings Explorer"
    )
    assert pos_findings < pos_telemetry, "Telemetry section must be at the very bottom"


def test_unified_hero_card_and_stack_filtering() -> None:
    """Verify unified executive Hero Card structure and interactive stack filtering logic."""
    html = (TEMPLATES_DIR / "report.html").read_text(encoding="utf-8")
    js = (TEMPLATES_DIR / "main.js").read_text(encoding="utf-8")
    css = (TEMPLATES_DIR / "style.css").read_text(encoding="utf-8")

    # 1. Header is 2-tier and does not contain project-type-pills in navbar
    pos_header_end = html.find("</header>")
    assert pos_header_end != -1
    header_html = html[:pos_header_end]
    assert 'id="project-type-pills"' not in header_html
    assert 'id="project-types-container"' not in header_html
    assert "brand-badge" in header_html
    assert 'id="project-name"' in header_html
    assert 'id="report-selector"' in header_html
    assert 'id="compare-report-selector"' in header_html
    assert 'id="quality-gate-badge"' in header_html

    # 2. Unified Hero Card contains Hero Header, pills, Tech Stack sub-card, and 4 KPI cards
    pos_hero = html.find('id="review-hero-card"')
    pos_hero_end = html.find('id="executive-summary-section"')
    assert pos_hero != -1
    assert pos_hero_end != -1
    hero_html = html[pos_hero:pos_hero_end]

    assert 'id="hero-review-title"' in hero_html
    assert 'id="hero-review-subtitle"' in hero_html
    assert 'id="project-type-pills"' in hero_html
    assert 'id="hero-tech-stack-section"' in hero_html
    assert 'id="hero-tech-stack-grid"' in hero_html
    assert 'id="run-comparison-banner"' in hero_html
    assert "Findings Ratio" in hero_html
    assert "Severity Breakdown" in hero_html
    assert "Priority Distribution" in hero_html
    assert "Review Telemetry" in hero_html

    # 3. main.js contains stack filter pill click handling and language extension matching
    assert "renderTechStackSection" in js
    assert "handleStackFilterPillClick" in js
    assert "syncStackFilterPills" in js
    assert "LANG_EXTENSION_MAP" in js
    assert "stack-filter-pill" in js
    assert "data-stack-query" in js

    # 4. style.css contains styling for hero card, stack pills, and print rules
    assert ".hero-card" in css
    assert ".hero-tech-stack-strip" in css
    assert ".stack-filter-pill" in css
    assert ".badge-archetype" in css
    assert ".tech-stack-hint" in css


def test_docs_json_schema_and_keys() -> None:
    """Verify docs.json has enriched fields and covers all data-doc-key elements."""
    import re

    docs = json.loads((TEMPLATES_DIR / "docs.json").read_text(encoding="utf-8"))
    sections = docs.get("sections", {})

    # Every section should have required enriched schema fields
    for key, doc in sections.items():
        assert "title" in doc, f"Missing title in {key}"
        assert "dashboard" in doc, f"Missing dashboard in {key}"
        assert "what_it_is" in doc, f"Missing what_it_is in {key}"
        assert isinstance(doc.get("what_it_represents"), list), (
            f"what_it_represents not a list in {key}"
        )
        assert isinstance(doc.get("what_it_does"), list), f"what_it_does not a list in {key}"

    # Extract all data-doc-key from report.html and hiring-signals-report.html
    for tmpl_name in ("report.html", "hiring-signals-report.html"):
        tmpl_content = (TEMPLATES_DIR / tmpl_name).read_text(encoding="utf-8")
        keys = re.findall(r'data-doc-key="([^"]+)"', tmpl_content)
        for k in keys:
            assert k in sections, f"Doc key '{k}' in {tmpl_name} not found in docs.json"


def test_print_styles_telemetry_isolation() -> None:
    """Verify style.css hides telemetry by default during print unless class is added."""
    css = (TEMPLATES_DIR / "style.css").read_text(encoding="utf-8")

    assert "@media print" in css
    assert "body.print-include-telemetry" in css
    assert "#execution-telemetry-section" in css


def test_synthesized_finding_triage_status() -> None:
    """Verify SynthesizedFinding defaults to 'open' and validates triage_status."""
    from erboard.synthesis.models import SynthesizedFinding

    f = SynthesizedFinding(title="Test Finding", summary="Summary")
    assert f.triage_status == "open"

    f2 = SynthesizedFinding(title="Test Finding 2", summary="Summary", triage_status="ACKNOWLEDGED")
    assert f2.triage_status == "acknowledged"

    f3 = SynthesizedFinding(
        title="Test Finding 3", summary="Summary", triage_status="invalid_value"
    )
    assert f3.triage_status == "open"


def test_persist_html_dashboard_preserves_triage_state(tmp_path: Path) -> None:
    """Verify persist_html_dashboard pre-populates triage_status from triage_state.json."""
    from erboard.reporting.html_dashboard import compute_finding_fingerprint

    base_reports_dir = tmp_path / "reports"
    report = _create_sample_report(repo_name="triage-sync-app")
    review_cfg = resolve_review_config(repository=tmp_path)

    project_dir = base_reports_dir / "triage-sync-app"
    project_dir.mkdir(parents=True, exist_ok=True)

    # First finding in sample report
    first_f = report.findings[0]
    fp = compute_finding_fingerprint(first_f)
    triage_state = {fp: "acknowledged"}
    (project_dir / "triage_state.json").write_text(json.dumps(triage_state), encoding="utf-8")

    target_dir, json_path = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        refresh_ui=True,
    )

    assert json_path is not None
    data = json.loads(json_path.read_text(encoding="utf-8"))
    findings = data.get("findings", [])
    assert len(findings) > 0
    assert findings[0]["triage_status"] == "acknowledged"


def test_server_api_triage_endpoint(tmp_path: Path) -> None:
    """Verify DashboardRequestHandler POST /api/triage updates disk JSON and triage_state.json."""
    import io

    from erboard.reporting.server import DashboardRequestHandler

    proj_dir = tmp_path / "test-proj"
    proj_dir.mkdir(parents=True, exist_ok=True)

    report_payload = {
        "repository": "test-proj",
        "findings": [
            {
                "id": "sec:1",
                "category": "security",
                "title": "SQL Injection in Login",
                "evidence": ["src/login.py:10"],
                "triage_status": "open",
            }
        ],
    }
    report_file = proj_dir / "test-proj_report_01012026_120000.json"
    report_file.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")

    class TestHandler(DashboardRequestHandler):
        def __init__(self, req_body: bytes, path: str = "/api/triage"):
            self.rfile = io.BytesIO(req_body)
            self.wfile = io.BytesIO()
            self.headers = {
                "Content-Length": str(len(req_body)),
                "Content-Type": "application/json",
            }
            self.path = path
            self.directory = str(proj_dir)
            self.entry_page = "report.html"
            self.client_address = ("127.0.0.1", 12345)
            self._code = 0

        def send_response(self, code: int, message: str | None = None) -> None:
            self._code = code

        def send_header(self, keyword: str, value: str) -> None:
            pass

        def end_headers(self) -> None:
            pass

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            self._code = code

    req_json = {
        "report_filename": report_file.name,
        "finding_id": "sec:1",
        "fingerprint": "security::sql injection in login::src/login.py",
        "triage_status": "acknowledged",
    }
    handler = TestHandler(json.dumps(req_json).encode("utf-8"))
    handler.do_POST()

    assert handler._code == 200

    # 1. Verify target report updated
    updated_rep = json.loads(report_file.read_text(encoding="utf-8"))
    assert updated_rep["findings"][0]["triage_status"] == "acknowledged"

    # 2. Verify triage_state.json updated
    triage_state = json.loads((proj_dir / "triage_state.json").read_text(encoding="utf-8"))
    assert triage_state.get("sec:1") == "acknowledged"
    assert triage_state.get("security::sql injection in login::src/login.py") == "acknowledged"

    # 3. Path traversal rejection
    bad_req = {
        "report_filename": "../other.json",
        "finding_id": "sec:1",
        "triage_status": "acknowledged",
    }
    bad_handler = TestHandler(json.dumps(bad_req).encode("utf-8"))
    bad_handler.do_POST()
    assert bad_handler._code in (400, 403)

    # 4. Invalid triage_status rejection
    bad_status_req = {
        "report_filename": report_file.name,
        "finding_id": "sec:1",
        "triage_status": "invalid_status",
    }
    bad_status_handler = TestHandler(json.dumps(bad_status_req).encode("utf-8"))
    bad_status_handler.do_POST()
    assert bad_status_handler._code == 400


def test_server_api_triage_blocks_non_loopback_clients(tmp_path: Path) -> None:
    """Verify POST /api/triage returns 403 read-only JSON and leaves disk untouched for LAN IPs."""
    import io

    from erboard.reporting.server import DashboardRequestHandler

    proj_dir = tmp_path / "test-proj"
    proj_dir.mkdir(parents=True, exist_ok=True)

    report_payload = {
        "repository": "test-proj",
        "findings": [
            {
                "id": "sec:1",
                "category": "security",
                "title": "SQL Injection in Login",
                "evidence": ["src/login.py:10"],
                "triage_status": "open",
            }
        ],
    }
    report_file = proj_dir / "test-proj_report_01012026_120000.json"
    original_text = json.dumps(report_payload, indent=2)
    report_file.write_text(original_text, encoding="utf-8")

    class TestHandler(DashboardRequestHandler):
        def __init__(self, req_body: bytes, client_ip: str):
            self.rfile = io.BytesIO(req_body)
            self.wfile = io.BytesIO()
            self.headers = {
                "Content-Length": str(len(req_body)),
                "Content-Type": "application/json",
            }
            self.path = "/api/triage"
            self.directory = str(proj_dir)
            self.entry_page = "report.html"
            self.client_address = (client_ip, 54321)
            self._code = 0
            self._headers: dict[str, str] = {}

        def send_response(self, code: int, message: str | None = None) -> None:
            self._code = code

        def send_header(self, keyword: str, value: str) -> None:
            self._headers[keyword] = value

        def end_headers(self) -> None:
            pass

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            self._code = code

    req_json = {
        "report_filename": report_file.name,
        "finding_id": "sec:1",
        "fingerprint": "security::sql injection in login::src/login.py",
        "triage_status": "acknowledged",
    }
    handler = TestHandler(json.dumps(req_json).encode("utf-8"), client_ip="192.168.1.50")
    handler.do_POST()

    assert handler._code == 403
    res_json = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert res_json == {"error": "Cannot edit: read-only mode (LAN)", "status": 403}
    assert report_file.read_text(encoding="utf-8") == original_text
    assert not (proj_dir / "triage_state.json").exists()


def _make_mock_post_handler(
    proj_dir: Path,
    path: str,
    body: bytes,
    *,
    headers: dict[str, str] | None = None,
    client_ip: str = "127.0.0.1",
):
    import io

    from erboard.reporting.server import DashboardRequestHandler

    class MockPostHandler(DashboardRequestHandler):
        def __init__(self) -> None:
            self.rfile = io.BytesIO(body)
            self.wfile = io.BytesIO()
            self.headers = dict(headers) if headers is not None else {}
            self.path = path
            self.directory = str(proj_dir)
            self.entry_page = "report.html"
            self.client_address = (client_ip, 54321)
            self._code = 0
            self._headers: dict[str, str] = {}

        def send_response(self, code: int, message: str | None = None) -> None:
            self._code = code

        def send_header(self, keyword: str, value: str) -> None:
            self._headers[keyword] = value

        def end_headers(self) -> None:
            pass

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            self._code = code

    return MockPostHandler()


def test_server_post_content_length_caps_and_strict_parsing(tmp_path: Path) -> None:
    """Verify /api/triage and /api/export-pdf enforce Content-Length parsing and caps."""
    from unittest.mock import MagicMock

    from erboard.reporting.server import MAX_EXPORT_PDF_BODY_BYTES, MAX_TRIAGE_BODY_BYTES

    proj_dir = tmp_path / "cap-proj"
    proj_dir.mkdir()

    for path, max_bytes in (
        ("/api/triage", MAX_TRIAGE_BODY_BYTES),
        ("/api/export-pdf", MAX_EXPORT_PDF_BODY_BYTES),
    ):
        # Oversized body -> 413 without calling rfile.read
        handler = _make_mock_post_handler(
            proj_dir,
            path,
            b"{}",
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(max_bytes + 1),
            },
        )
        spy_read = MagicMock()
        handler.rfile = spy_read
        handler.do_POST()
        assert handler._code == 413
        spy_read.read.assert_not_called()
        err = json.loads(handler.wfile.getvalue().decode("utf-8"))
        assert err["error"] == "Request body too large"

        # Negative, non-integer, and missing Content-Length -> 400
        for bad_headers in (
            {"Content-Type": "application/json", "Content-Length": "-5"},
            {"Content-Type": "application/json", "Content-Length": "abc"},
            {"Content-Type": "application/json", "Content-Length": "10_0"},
            {"Content-Type": "application/json"},
        ):
            bad = _make_mock_post_handler(proj_dir, path, b"{}", headers=bad_headers)
            bad.do_POST()
            assert bad._code == 400

        # Non-object JSON and invalid UTF-8 -> 400
        for bad_body in (b"[1, 2, 3]", b'"hello"', b"42", b"\xff\xfe"):
            bad = _make_mock_post_handler(
                proj_dir,
                path,
                bad_body,
                headers={
                    "Content-Type": "application/json",
                    "Content-Length": str(len(bad_body)),
                },
            )
            bad.do_POST()
            assert bad._code == 400


def test_server_post_csrf_and_content_type_enforcement(tmp_path: Path) -> None:
    """Verify /api/triage and /api/export-pdf enforce loopback Origin/Referer and JSON type."""
    from unittest.mock import patch

    proj_dir = tmp_path / "csrf-proj"
    proj_dir.mkdir()
    report_file = proj_dir / "csrf-proj_report_01012026_120000.json"
    report_file.write_text(
        json.dumps({"repository": "csrf-proj", "findings": [{"id": "sec:1", "title": "T"}]}),
        encoding="utf-8",
    )

    triage_body = json.dumps(
        {"report_filename": report_file.name, "finding_id": "sec:1", "triage_status": "open"}
    ).encode("utf-8")
    pdf_body = json.dumps({"html": "<html><body>Hi</body></html>", "filename": "a.pdf"}).encode(
        "utf-8"
    )

    for path, body in (("/api/triage", triage_body), ("/api/export-pdf", pdf_body)):
        # Cross-origin CSRF headers -> 403
        for csrf_headers in (
            {"Origin": "https://evil.example"},
            {"Origin": "null"},
            {"Origin": "ftp://127.0.0.1:8765"},
            {"Origin": "http://[invalid"},
            {"Referer": "https://evil.example/attack.html"},
            {"Referer": "javascript:alert(1)"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "CROSS-SITE"},
        ):
            hdrs = {
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                **csrf_headers,
            }
            handler = _make_mock_post_handler(proj_dir, path, body, headers=hdrs)
            handler.do_POST()
            assert handler._code == 403, f"Expected 403 for {path} with {csrf_headers}"
            err = json.loads(handler.wfile.getvalue().decode("utf-8"))
            assert err["error"] == "Cross-origin request forbidden"

        # Non-JSON or missing Content-Type -> 415
        for ct_headers in (
            {"Content-Type": "text/plain"},
            {"Content-Type": "application/x-www-form-urlencoded"},
            {"Content-Type": "multipart/form-data; boundary=abc"},
            {},
        ):
            hdrs = {"Content-Length": str(len(body)), **ct_headers}
            handler = _make_mock_post_handler(proj_dir, path, body, headers=hdrs)
            handler.do_POST()
            assert handler._code == 415, f"Expected 415 for {path} with {ct_headers}"
            err = json.loads(handler.wfile.getvalue().decode("utf-8"))
            assert err["error"] == "Content-Type must be application/json"

        # Loopback Origin allowed (with charset parameter on Content-Type)
        for origin in ("http://127.0.0.1:8765", "http://localhost:8765"):
            hdrs = {
                "Content-Type": "application/json; charset=utf-8",
                "Content-Length": str(len(body)),
                "Origin": origin,
            }
            handler = _make_mock_post_handler(proj_dir, path, body, headers=hdrs)
            with patch("erboard.reporting.server.render_html_to_pdf_bytes", return_value=None):
                handler.do_POST()
            assert handler._code in (200, 501), f"Expected 200/501 for {path} from {origin}"


def test_server_export_pdf_sanitizes_filename_against_header_injection(tmp_path: Path) -> None:
    """Verify CR/LF, quotes, semicolons, and traversal are stripped from Content-Disposition."""
    from unittest.mock import patch

    from erboard.reporting.server import _sanitize_pdf_filename

    proj_dir = tmp_path / "hdr-proj"
    proj_dir.mkdir()
    fake_pdf = b"%PDF-1.4\n%%EOF"

    malicious_name = '../../evil.pdf"\r\nX-Injected: true;\x00\x7f'
    body = json.dumps(
        {"html": "<html><body>Report</body></html>", "filename": malicious_name}
    ).encode("utf-8")
    handler = _make_mock_post_handler(
        proj_dir,
        "/api/export-pdf",
        body,
        headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
    )
    with patch("erboard.reporting.server.render_html_to_pdf_bytes", return_value=fake_pdf):
        handler.do_POST()

    assert handler._code == 200
    disposition = handler._headers["Content-Disposition"]
    assert disposition.startswith('attachment; filename="')
    assert disposition.endswith('"')
    filename_part = disposition.removeprefix('attachment; filename="').removesuffix('"')
    for forbidden in ("\r", "\n", '"', "'", ";", "\\", "/", "\x00", "\x7f"):
        assert forbidden not in filename_part
    assert filename_part.lower().endswith(".pdf")

    assert _sanitize_pdf_filename("   ...  ") == "erb_report.pdf"
    assert _sanitize_pdf_filename(".pdf") == "erb_report.pdf"
    assert _sanitize_pdf_filename("\r\n\t") == "erb_report.pdf"
    assert _sanitize_pdf_filename(None) == "erb_report.pdf"
    assert _sanitize_pdf_filename(r"..\..\dir\nested_report") == "nested_report.pdf"


def test_server_api_triage_returns_500_on_primary_or_state_write_failure(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify write failures return 500 JSON errors instead of swallowing exceptions."""
    import logging
    from unittest.mock import patch

    from erboard.reporting.server import DashboardRequestHandler

    proj_dir = tmp_path / "err-proj"
    proj_dir.mkdir()
    report_file = proj_dir / "err-proj_report_01012026_120000.json"
    report_file.write_text(
        json.dumps(
            {
                "repository": "err-proj",
                "findings": [{"id": "sec:1", "category": "security", "title": "SQLi"}],
            }
        ),
        encoding="utf-8",
    )
    req_body = json.dumps(
        {
            "report_filename": report_file.name,
            "finding_id": "sec:1",
            "triage_status": "acknowledged",
        }
    ).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "Content-Length": str(len(req_body))}

    # 1. Target report write failure -> 500
    h1 = _make_mock_post_handler(proj_dir, "/api/triage", req_body, headers=req_headers)
    with patch.object(
        DashboardRequestHandler, "_atomic_write_json", side_effect=PermissionError("read-only")
    ):
        with caplog.at_level(logging.ERROR):
            h1.do_POST()
    assert h1._code == 500
    err1 = json.loads(h1.wfile.getvalue().decode("utf-8"))
    assert err1["error"] == "Failed to persist triage status to report file"
    assert any(
        getattr(rec, "erb_event", None) == "api_triage_write_failed" for rec in caplog.records
    )

    # 2. triage_state.json write failure -> 500
    real_write = DashboardRequestHandler._atomic_write_json

    def fail_on_state(target: Path, data: object) -> None:
        if target.name == "triage_state.json":
            raise OSError("disk full")
        real_write(target, data)

    caplog.clear()
    h2 = _make_mock_post_handler(proj_dir, "/api/triage", req_body, headers=req_headers)
    with patch.object(DashboardRequestHandler, "_atomic_write_json", side_effect=fail_on_state):
        with caplog.at_level(logging.ERROR):
            h2.do_POST()
    assert h2._code == 500
    err2 = json.loads(h2.wfile.getvalue().decode("utf-8"))
    assert err2["error"] == "Failed to persist triage_state.json"
    assert any(
        getattr(rec, "erb_event", None) == "api_triage_state_write_failed" for rec in caplog.records
    )

    # 3. Corrupt triage_state.json rebuilt with warning, corrupt other_json logs warning & succeeds
    (proj_dir / "triage_state.json").write_text("{corrupt json", encoding="utf-8")
    (proj_dir / "err-proj_report_02022026_120000.json").write_text("{broken", encoding="utf-8")
    caplog.clear()
    h3 = _make_mock_post_handler(proj_dir, "/api/triage", req_body, headers=req_headers)
    with caplog.at_level(logging.WARNING):
        h3.do_POST()
    assert h3._code == 200
    assert json.loads((proj_dir / "triage_state.json").read_text(encoding="utf-8"))["sec:1"] == (
        "acknowledged"
    )
    assert any(
        getattr(rec, "erb_event", None) == "api_triage_state_corrupt" for rec in caplog.records
    )
    assert any(
        getattr(rec, "erb_event", None) == "api_triage_sync_failed" for rec in caplog.records
    )


def test_ui_ux_tech_stack_header_labels_and_unclipped_title() -> None:
    """Verify UI/UX upgrades:

    - report.html contains header_run_selector and header_compare_selector
    - hiring-signals-report.html contains hiring_mode_selector, hiring_run_selector,
      #hiring-tech-stack-section, and hiring_tech_stack
    - style.css ensures project title is not clipped with text-overflow: ellipsis
    """
    import re

    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    portfolio_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")

    # 1. report.html controls
    assert 'data-doc-key="header_run_selector"' in report_html
    assert 'data-doc-key="header_compare_selector"' in report_html

    # 2. hiring-signals-report.html controls & hero tech stack
    assert 'data-doc-key="hiring_mode_selector"' in hiring_html
    assert 'data-doc-key="hiring_run_selector"' in hiring_html
    assert 'id="hiring-tech-stack-section"' in hiring_html
    assert 'data-doc-key="hiring_tech_stack"' in hiring_html

    # Ensure hero tech stack is placed inside hero section
    hero_start = hiring_html.find('class="hero-card"')
    assert hero_start != -1
    tech_stack_pos = hiring_html.find('id="hiring-tech-stack-section"')
    assert tech_stack_pos > hero_start

    # 3. Project title non-clipping in style.css and report.html
    project_name_match = re.search(r'<h1[^>]*id="project-name"[^>]*>', report_html)
    assert project_name_match is not None
    assert "truncate" not in project_name_match.group(0)

    # In style.css, #project-name must not clip with text-overflow: ellipsis
    assert "#project-name" in style_css
    project_name_css = re.search(r"#project-name\s*\{([^}]+)\}", style_css)
    assert project_name_css is not None
    assert "text-overflow: ellipsis" not in project_name_css.group(1)

    # 4. Triage persistence, read-only 403 guard & visual confirmation in main.js
    assert "persistTriageStatus" in main_js
    assert "triage-saved-flash" in main_js
    assert "triage-save-badge" not in main_js
    assert "triage-save-badge" not in style_css
    assert "triage-select" in main_js
    assert "res.status === 403" in main_js
    assert "revertTriageControl" in main_js
    assert 'showToast("Saved to report.json", "success")' in main_js
    assert 'showToast(serverMsg, "error")' in main_js
    assert ".toast-notice.toast-success" in style_css
    assert ".toast-notice.toast-error" in style_css
    assert ".triage-readonly-flash" in style_css

    # 5. Dynamic tech stack rendering in portfolio.js
    assert "renderTechStackSection" in portfolio_js
    assert "inferLanguagesFromSignals" in portfolio_js
    assert "stack-filter-pill" in portfolio_js

    # 6. KPI per-card info buttons in report.html
    assert 'data-doc-key="kpi_findings_ratio"' in report_html
    assert 'data-doc-key="kpi_severity_breakdown"' in report_html
    assert 'data-doc-key="kpi_priority_distribution"' in report_html
    assert 'data-doc-key="kpi_review_telemetry"' in report_html

    # 7. PDF and Markdown export button labels in hiring-signals-report.html
    assert "Copy Markdown (MD)" in hiring_html
    assert "Export PDF" in hiring_html

    # 8. Telemetry collapse toggle and 2-row toolbar
    assert 'id="toggle-telemetry-btn"' in report_html
    assert "toggleTelemetryBtn" in main_js
    assert 'class="findings-toolbar-row1' in report_html
    assert 'class="findings-toolbar-row2' in report_html
    assert 'id="search-filter"' in report_html
    assert 'id="view-mode-switcher"' in report_html

    # 9. Finding card confidence percentage and action buttons intent styling
    assert "confidence: ${confPct}%" in main_js
    assert "finding-action-issue" in main_js
    assert "finding-action-ai" in main_js
    assert ".finding-action-issue" in style_css
    assert ".finding-action-ai" in style_css
    assert ".action-icon-issue" in style_css
    assert ".action-icon-ai" in style_css
    assert "#022c22" in style_css


def test_launch_browser_gracefully_isolates_zygote_noise(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify _launch_browser_gracefully isolates OS fds and suppresses zygote noise."""
    import os
    from unittest.mock import patch

    from erboard.reporting.server import _launch_browser_gracefully

    def fake_open(url: str) -> bool:
        os.write(1, b"Opening in existing browser session.\n")
        os.write(2, b"ERROR:content/zygote/zygote_linux.cc:662] write: Broken pipe (32)\n")
        return True

    with patch("webbrowser.open", side_effect=fake_open):
        _launch_browser_gracefully(
            "http://127.0.0.1:8765/report.html", force_isolate=True, sleep_time=0.01
        )

    captured = capsys.readouterr()
    assert "zygote_linux.cc" not in captured.err
    assert "Broken pipe" not in captured.err
    assert "Browser handoff complete (opened tab in existing browser session)" in captured.err


def test_launch_browser_gracefully_new_window(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify _launch_browser_gracefully emits clean new-window launch message."""
    from unittest.mock import patch

    from erboard.reporting.server import _launch_browser_gracefully

    with patch("webbrowser.open", return_value=True):
        _launch_browser_gracefully(
            "http://127.0.0.1:8765/report.html", force_isolate=True, sleep_time=0.01
        )

    captured = capsys.readouterr()
    assert "Browser launched successfully" in captured.err


def test_launch_browser_gracefully_failure(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify _launch_browser_gracefully emits warning when browser launch fails."""
    from unittest.mock import patch

    from erboard.reporting.server import _launch_browser_gracefully

    with patch("webbrowser.open", return_value=False):
        _launch_browser_gracefully(
            "http://127.0.0.1:8765/report.html", force_isolate=True, sleep_time=0.01
        )

    captured = capsys.readouterr()
    assert "! Could not auto-launch browser. Open the URL above manually." in captured.err


def test_launch_browser_gracefully_preserves_monkeypatch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify monkeypatched webbrowser.open is invoked directly for test compatibility."""
    from unittest.mock import MagicMock, patch

    from erboard.reporting.server import _launch_browser_gracefully

    mock_open = MagicMock(return_value=True)
    with patch("webbrowser.open", mock_open):
        _launch_browser_gracefully("http://127.0.0.1:8765/report.html")
        mock_open.assert_called_once_with("http://127.0.0.1:8765/report.html")

    captured = capsys.readouterr()
    assert "Browser launched successfully" in captured.err


def test_dashboard_request_handler_initial_page_connected_report_html(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify DashboardRequestHandler sets initial_page_connected = True on /report.html."""
    (tmp_path / "report.html").write_text("<!DOCTYPE html><html>Report</html>", encoding="utf-8")

    server, port = run_dashboard_server(tmp_path, port=0, open_browser=False, block=False)
    server.quiet = False
    try:
        assert getattr(server, "initial_page_connected", False) is False
        base_url = f"http://127.0.0.1:{port}"

        # First request to /report.html
        with urllib.request.urlopen(f"{base_url}/report.html") as resp:
            assert resp.status == 200

        assert server.initial_page_connected is True
        err = capsys.readouterr().err
        assert "Browser tab connected — report.html loaded" in err

        # Subsequent request should not re-log
        with urllib.request.urlopen(f"{base_url}/report.html") as resp:
            assert resp.status == 200

        err_second = capsys.readouterr().err
        assert "Browser tab connected" not in err_second
    finally:
        server.shutdown()
        server.server_close()


def test_dashboard_request_handler_initial_page_connected_hiring_signals(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify DashboardRequestHandler sets initial_page_connected = True on root redirect."""
    (tmp_path / "hiring-signals-report.html").write_text(
        "<!DOCTYPE html><html>Hiring Signals</html>", encoding="utf-8"
    )

    server, port = run_dashboard_server(
        tmp_path,
        port=0,
        open_browser=False,
        block=False,
        entry_page="hiring-signals-report.html",
    )
    server.quiet = False
    try:
        assert getattr(server, "initial_page_connected", False) is False
        base_url = f"http://127.0.0.1:{port}"

        # Root request maps to hiring-signals-report.html
        with urllib.request.urlopen(f"{base_url}/") as resp:
            assert resp.status == 200

        assert server.initial_page_connected is True
        err = capsys.readouterr().err
        assert "Browser tab connected — hiring-signals-report.html loaded" in err
    finally:
        server.shutdown()
        server.server_close()


def test_serve_project_dashboard_with_monkeypatched_browser(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify serve_project_dashboard alias works with monkeypatched webbrowser and emits Step 1."""
    from unittest.mock import MagicMock, patch

    from erboard.reporting.server import serve_project_dashboard

    (tmp_path / "report.html").write_text("<!DOCTYPE html><html>Report</html>", encoding="utf-8")
    mock_open = MagicMock(return_value=True)

    with (
        patch("webbrowser.open", mock_open),
        patch("erboard.reporting.server._detect_lan_ip", return_value="192.168.1.42"),
    ):
        server, port = serve_project_dashboard(
            tmp_path,
            port=0,
            host="0.0.0.0",
            open_browser=True,
            block=False,
        )
        try:
            assert mock_open.called
            called_url = mock_open.call_args[0][0]
            assert called_url == f"http://127.0.0.1:{port}/defects"

            err = capsys.readouterr().err
            assert f"Local dashboard server ready at http://127.0.0.1:{port}/defects" in err
            assert f"Network (LAN): http://192.168.1.42:{port}/defects (read-only on LAN)" in err
            assert "Browser launched successfully" in err
        finally:
            server.shutdown()
            server.server_close()


def test_run_dashboard_server_local_banner_and_lan_fallback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify local-only banner hint on default host and fallback LAN message when IP unknown."""
    from unittest.mock import patch

    (tmp_path / "report.html").write_text("<!DOCTYPE html><html>Report</html>", encoding="utf-8")

    # 1. Default 127.0.0.1 emits local-only hint
    server, port = run_dashboard_server(tmp_path, port=0, open_browser=False, block=False)
    try:
        err = capsys.readouterr().err
        assert f"Local dashboard server ready at http://127.0.0.1:{port}/defects" in err
        assert "Network: pass --lan (or --host 0.0.0.0) to share on local network" in err
    finally:
        server.shutdown()
        server.server_close()

    # 2. Explicit 0.0.0.0 when LAN IP cannot be detected emits listening fallback
    with patch("erboard.reporting.server._detect_lan_ip", return_value=None):
        server2, port2 = run_dashboard_server(
            tmp_path, port=0, host="0.0.0.0", open_browser=False, block=False
        )
        try:
            err2 = capsys.readouterr().err
            assert f"Network (LAN): listening on 0.0.0.0:{port2} (read-only on LAN)" in err2
        finally:
            server2.shutdown()
            server2.server_close()


def test_dashboard_server_clean_routes_and_trailing_slash_redirects(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify clean /defects and /signals routes, aliases, legacy HTML paths, and 302 redirects."""
    import http.client

    (tmp_path / "report.html").write_text(
        "<!DOCTYPE html><html><body>DEFECT_REPORT_HTML</body></html>", encoding="utf-8"
    )
    (tmp_path / "hiring-signals-report.html").write_text(
        "<!DOCTYPE html><html><body>HIRING_SIGNALS_HTML</body></html>", encoding="utf-8"
    )

    server, port = run_dashboard_server(tmp_path, port=0, open_browser=False, block=False)
    server.quiet = False
    base_url = f"http://127.0.0.1:{port}"
    try:
        for path in ("/defects", "/report", "/report.html"):
            with urllib.request.urlopen(f"{base_url}{path}") as resp:
                assert resp.status == 200
                assert b"DEFECT_REPORT_HTML" in resp.read()

        # First load on /defects triggers initial browser tab connection confirmation
        err = capsys.readouterr().err
        assert "Browser tab connected — report.html loaded" in err

        for path in ("/signals", "/hiring-signals", "/hiring-signals-report.html"):
            with urllib.request.urlopen(f"{base_url}{path}") as resp:
                assert resp.status == 200
                assert b"HIRING_SIGNALS_HTML" in resp.read()

        for slash_path, expected_loc in (
            ("/defects/", "/defects"),
            ("/report/", "/defects"),
            ("/signals/", "/signals"),
            ("/hiring-signals/", "/signals"),
        ):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("GET", slash_path)
                resp = conn.getresponse()
                assert resp.status == 302
                assert resp.getheader("Location") == expected_loc
            finally:
                conn.close()
    finally:
        server.shutdown()
        server.server_close()


def test_run_dashboard_server_lan_qr_rendering_and_suppression(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify QR renders only for LAN + TTY + show_qr=True and suppresses otherwise."""
    import sys

    (tmp_path / "report.html").write_text("<!DOCTYPE html><html>Report</html>", encoding="utf-8")
    (tmp_path / "hiring-signals-report.html").write_text(
        "<!DOCTYPE html><html>Signals</html>", encoding="utf-8"
    )

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr("erboard.reporting.server._detect_lan_ip", lambda: "192.168.1.42")

    # 1. LAN mode + TTY + show_qr=True -> prints QR block
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True, raising=False)
    srv1, port1 = run_dashboard_server(
        tmp_path,
        port=0,
        host="0.0.0.0",
        open_browser=False,
        block=False,
        entry_page="hiring-signals-report.html",
        show_qr=True,
    )
    try:
        err1 = capsys.readouterr().err
        assert f"Network (LAN): http://192.168.1.42:{port1}/signals (read-only on LAN)" in err1
        assert "Scan to open on phone/tablet (read-only LAN view):" in err1
        assert "\x1b[30;107m" in err1
    finally:
        srv1.shutdown()
        srv1.server_close()

    # 2. show_qr=False -> suppresses QR
    srv2, port2 = run_dashboard_server(
        tmp_path,
        port=0,
        host="0.0.0.0",
        open_browser=False,
        block=False,
        show_qr=False,
    )
    try:
        err2 = capsys.readouterr().err
        assert f"Network (LAN): http://192.168.1.42:{port2}/defects (read-only on LAN)" in err2
        assert "Scan to open on phone/tablet" not in err2
        assert "\x1b[30;107m" not in err2
    finally:
        srv2.shutdown()
        srv2.server_close()

    # 3. host="127.0.0.1" -> suppresses QR
    srv3, _ = run_dashboard_server(
        tmp_path,
        port=0,
        host="127.0.0.1",
        open_browser=False,
        block=False,
        show_qr=True,
    )
    try:
        err3 = capsys.readouterr().err
        assert "Scan to open on phone/tablet" not in err3
        assert "\x1b[30;107m" not in err3
    finally:
        srv3.shutdown()
        srv3.server_close()

    # 4. stderr.isatty() is False -> suppresses QR
    monkeypatch.setattr(sys.stderr, "isatty", lambda: False, raising=False)
    srv4, _ = run_dashboard_server(
        tmp_path,
        port=0,
        host="0.0.0.0",
        open_browser=False,
        block=False,
        show_qr=True,
    )
    try:
        err4 = capsys.readouterr().err
        assert "Scan to open on phone/tablet" not in err4
        assert "\x1b[30;107m" not in err4
    finally:
        srv4.shutdown()
        srv4.server_close()


def test_action_button_symmetry_and_mobile_responsive_overflow() -> None:
    """Verify action control symmetry, mobile 2-col grid, and overflow protections."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    portfolio_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")

    # 1. Action button and triage select visual symmetry (height: 34px, font-size: 0.8125rem)
    assert "height: 34px;" in style_css
    assert "font-size: 0.8125rem;" in style_css
    assert ".finding-actions" in style_css

    # 2. 2-column mobile grid under @media (max-width: 480px)
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in style_css
    assert "max-width: 480px" in style_css

    # 3. Mobile responsive word-breaking for evidence file paths
    assert "overflow-wrap: anywhere;" in style_css
    assert "word-break: break-all;" in style_css
    assert ".evidence-location-badge" in style_css
    assert "evidence-header" in main_js
    assert "overflow-wrap: anywhere;" in portfolio_css

    # 4. Viewport-constrained modal rules
    assert "calc(100vw - 24px)" in style_css
    assert "calc(100vw - 24px)" in portfolio_css
    assert "overflow-x: hidden;" in style_css
    assert "overflow-x: hidden;" in portfolio_css

    # 5. Tech stack sub-card header wrapping & AUDIT SCOPE badge
    assert "badge-audit-scope" in report_html
    assert "tech-stack-header-row" in hiring_html
    assert "flex-wrap: wrap;" in style_css
    assert "flex-wrap: wrap;" in portfolio_css

    # 6. Viewport-safe bottom triage confirmation toast (no inline badge)
    assert "triage-save-indicator" not in main_js
    assert "position: fixed;" in style_css
    assert "max-width: calc(100vw - 32px);" in style_css


def test_contributor_attribution_ui_templates_elements() -> None:
    """Verify presence and wiring of contributor attribution, views, banners, and docs."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    portfolio_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    portfolio_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")
    docs_json = json.loads((templates_dir / "docs.json").read_text(encoding="utf-8"))

    # 1. report.html controls
    assert 'id="contributor-filter"' in report_html
    assert 'data-view="contributor"' in report_html
    assert 'data-view-mode="contributor"' in report_html
    assert 'id="active-contributor-banner"' in report_html
    assert 'id="themes-section"' not in report_html
    assert 'id="active-theme-banner"' not in report_html

    # 2. hiring-signals-report.html controls
    assert 'id="contributor-filter"' in hiring_html
    assert 'id="candidate-footprint-banner"' in hiring_html

    # 3. main.js functions & contributor pills
    assert "getEffectiveContributorsForFinding" in main_js
    assert "populateContributors" in main_js
    assert "renderFindingsByContributor" in main_js
    assert "contributor-pill" in main_js
    assert "finding-contributor-row" in main_js
    assert "contributor-label-btn" in main_js
    assert "activeContributorBanner" in main_js

    # 4. portfolio.js functions & candidate footprint
    assert "getEffectiveContributorsForSignal" in portfolio_js
    assert "populateContributorFilter" in portfolio_js
    assert "renderCandidateFootprintBanner" in portfolio_js
    assert "contributor-pill" in portfolio_js
    assert "finding-contributor-row" in portfolio_js
    assert "contributor-label-btn" in portfolio_js
    assert "candidate-footprint-banner" in portfolio_js

    # 5. CSS styling
    assert ".contributor-pill" in style_css
    assert ".finding-contributor-row" in style_css
    assert ".contributor-label-btn" in style_css
    assert ".contributor-group-card" in style_css
    assert ".contributor-pill" in portfolio_css
    assert ".finding-contributor-row" in portfolio_css
    assert ".contributor-label-btn" in portfolio_css
    assert ".candidate-footprint-card" in portfolio_css

    # 6. docs.json section documentation
    assert "findings_explorer" in docs_json["sections"]
    fe_doc = docs_json["sections"]["findings_explorer"]
    assert "Contributor" in fe_doc["what_it_is"] or "contributor" in str(fe_doc)
    assert "hiring_signals_explorer" in docs_json["sections"]
    hs_doc = docs_json["sections"]["hiring_signals_explorer"]
    assert "candidate" in str(hs_doc).lower()


def test_backfill_reports_contributors_zero_token(tmp_path: Path) -> None:
    """Verify zero-LLM-token contributor backfilling on existing report JSON files."""
    import subprocess

    from erboard.reporting.html_dashboard import backfill_reports_contributors

    # 1. Set up a git repository
    repo = tmp_path / "test-repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Dev Alice"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "alice@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    src_file = repo / "module.py"
    src_file.write_text("line1 = 1\nline2 = 2\nline3 = 3\nline4 = 4\n", encoding="utf-8")
    subprocess.run(["git", "add", "module.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Init module"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # 2. Create project output directory with mock report JSONs lacking contributors
    project_dir = tmp_path / "project-reports"
    project_dir.mkdir()

    defect_report = {
        "repository": "test-repo",
        "generated_at": "2026-11-05T12:00:00Z",
        "repository_overview": {
            "total_files": 1,
            "total_lines": 4,
            "languages": ["Python"],
        },
        "findings": [
            {
                "id": "sec:1",
                "title": "Insecure config",
                "severity": "high",
                "priority": "p1",
                "category": "security",
                "evidence_details": [
                    {
                        "evidence_id": "ev:1",
                        "path": "module.py",
                        "location": "module.py:1-2",
                        "line_start": 1,
                        "line_end": 2,
                        "excerpt": "line1 = 1\nline2 = 2\n",
                    }
                ],
            },
            {
                "id": "gen:1",
                "title": "Repository-wide observation",
                "severity": "medium",
                "priority": "p2",
                "category": "architecture",
                "evidence_details": [],
                "contributors": [],
            },
        ],
    }
    defect_file = project_dir / "myproject_report_20261105_120000.json"
    defect_file.write_text(json.dumps(defect_report, indent=2), encoding="utf-8")

    hiring_report = {
        "repository": "test-repo",
        "generated_at": "2026-11-05T12:00:00Z",
        "repository_overview": {
            "total_files": 1,
            "total_lines": 4,
            "languages": ["Python"],
        },
        "hiring_signals": {
            "signals": [
                {
                    "id": "sig:1",
                    "title": "Clean Modularity",
                    "status": "demonstrated",
                    "signal_dimension": "Architecture",
                    "evidence_details": [
                        {
                            "evidence_id": "ev:1",
                            "path": "module.py",
                            "location": "module.py:1-3",
                            "line_start": 1,
                            "line_end": 3,
                            "excerpt": "line1 = 1\n",
                        }
                    ],
                },
                {
                    "id": "sig:2",
                    "title": "Repo-wide Architecture",
                    "status": "potential",
                    "signal_dimension": "System Design",
                    "evidence_details": [],
                    "contributors": [],
                },
            ]
        },
    }
    hiring_file = project_dir / "myproject_hiring-signals_report_20261105_120000.json"
    hiring_file.write_text(json.dumps(hiring_report, indent=2), encoding="utf-8")

    # 3. Execute backfill
    enriched_count = backfill_reports_contributors(project_dir, repo_path=repo)
    assert enriched_count == 2

    # 4. Verify enriched defect report JSON
    enriched_defect = json.loads(defect_file.read_text(encoding="utf-8"))
    assert "contributors" in enriched_defect["repository_overview"]
    assert len(enriched_defect["repository_overview"]["contributors"]) >= 1
    assert enriched_defect["repository_overview"]["contributors"][0]["name"] == "Dev Alice"

    finding0 = enriched_defect["findings"][0]
    assert "contributors" in finding0
    assert len(finding0["contributors"]) >= 1
    assert finding0["contributors"][0]["name"] == "Dev Alice"
    assert finding0["primary_contributor"] == "Dev Alice"

    # Verify fallback for finding with empty evidence_details and repaired empty contributors
    finding1 = enriched_defect["findings"][1]
    assert "contributors" in finding1
    assert len(finding1["contributors"]) >= 1
    assert finding1["contributors"][0]["name"] == "Dev Alice"
    assert finding1["primary_contributor"] == "Dev Alice"

    # 5. Verify enriched hiring signals report JSON
    enriched_hiring = json.loads(hiring_file.read_text(encoding="utf-8"))
    assert "contributors" in enriched_hiring["repository_overview"]
    sig0 = enriched_hiring["hiring_signals"]["signals"][0]
    assert "contributors" in sig0
    assert len(sig0["contributors"]) >= 1
    assert sig0["contributors"][0]["name"] == "Dev Alice"
    assert sig0["primary_contributor"] == "Dev Alice"

    # Verify fallback for signal with empty evidence_details and repaired empty contributors
    sig1 = enriched_hiring["hiring_signals"]["signals"][1]
    assert "contributors" in sig1
    assert len(sig1["contributors"]) >= 1
    assert sig1["contributors"][0]["name"] == "Dev Alice"
    assert sig1["primary_contributor"] == "Dev Alice"


def test_multiselect_contributor_combobox_modal_and_lockfile_deduplication() -> None:
    """Verify 3-row symmetrical filter layout, searchable multi-select combobox,
    contributor popup modal, lockfile deduplication, and pro tip formatting."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    portfolio_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    portfolio_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    # 1. Symmetrical filter layout
    assert "filter-facets-row" in report_html
    assert "filter-secondary-row" in report_html
    assert ".filter-facets-row" in style_css
    assert ".filter-secondary-row" in style_css
    assert "filter-secondary-row" in hiring_html
    assert ".signals-toolbar-row3.filter-secondary-row" in portfolio_css

    # 2. Multi-select Combobox
    assert 'id="contributor-filter-container"' in report_html
    assert 'id="contributor-dropdown-btn"' in report_html
    assert 'id="contributor-search-input"' in report_html
    assert 'id="contributor-options-list"' in report_html
    assert 'id="contributor-filter-container"' in hiring_html
    assert 'id="contributor-dropdown-btn"' in hiring_html
    assert 'id="contributor-search-input"' in hiring_html
    assert 'id="contributor-options-list"' in hiring_html
    assert "selectedContributors" in main_js
    assert "selectedContributors" in portfolio_js
    assert "updateContributorComboboxUI" in main_js
    assert "updateContributorComboboxUI" in portfolio_js

    # 3. Contributor Modal
    assert 'id="contributors-modal"' in report_html
    assert 'id="contributors-modal"' in hiring_html
    assert "openContributorsModal" in main_js
    assert "openContributorsModal" in portfolio_js
    assert ".contributor-modal-item" in style_css
    assert ".contributor-modal-item" in portfolio_css
    assert ".contributor-email-box" in style_css
    assert ".contributor-email-box" in portfolio_css

    # 4. Clean Evidence Headers (no blame/contributor pills in bottom code blocks)
    assert "evidence-blame-pill" not in main_js
    assert "👤 Blame:" not in main_js
    assert "snippetContribHtml" not in portfolio_js

    # 5. Lockfile deduplication helper
    from erboard.repository.dependencies import deduplicate_lockfile_names

    raw_locks = ["foo/bar/uv.lock", "uv.lock", "baz/package-lock.json", "package-lock.json", ""]
    deduped = deduplicate_lockfile_names(raw_locks)
    assert deduped == ["uv.lock", "package-lock.json"]

    # 6. PRO TIP indentation fix
    assert ".doc-pro-tip" in style_css
    assert ".doc-pro-tip" in portfolio_css
    assert "white-space: normal !important;" in style_css
    assert "white-space: normal !important;" in portfolio_css
    assert '<span class="doc-tip-label font-bold">PRO TIP:</span>' in main_js
    assert '<span class="doc-tip-label font-bold">PRO TIP:</span>' in portfolio_js


def test_contributor_filter_hidden_select_modal_provenance_and_theme_contrast() -> None:
    """Verify native select#contributor-filter is hidden, multiselect-menu is closed by default,
    modal contains commit & line provenance sub-pills and filter buttons, and active banner
    count badge has proper dark/light theme contrast styling."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    portfolio_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    portfolio_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    # 1. Native select#contributor-filter hidden in HTML & CSS
    assert 'style="display: none !important;"' in report_html
    assert 'style="display: none !important;"' in hiring_html
    assert "select#contributor-filter" in style_css
    assert "display: none !important;" in style_css
    assert "select#contributor-filter" in portfolio_css
    assert "display: none !important;" in portfolio_css

    # 2. Closed default state on multiselect-menu
    assert ".multiselect-menu.hidden" in style_css
    assert "#contributor-dropdown-menu.hidden" in style_css
    assert ".multiselect-menu.hidden" in portfolio_css
    assert "#contributor-dropdown-menu.hidden" in portfolio_css

    # 3. Modal provenance sub-pills & filter button in JS & CSS
    assert "contributor-modal-provenance" in main_js
    assert "contributor-modal-filter-btn" in main_js
    assert "prov-item" in main_js
    assert "prov-sha" in main_js

    assert "contributor-modal-provenance" in portfolio_js
    assert "contributor-modal-filter-btn" in portfolio_js
    assert "prov-item" in portfolio_js
    assert "prov-sha" in portfolio_js

    assert ".contributor-modal-provenance" in style_css
    assert ".contributor-modal-filter-btn" in style_css
    assert ".contributor-modal-provenance" in portfolio_css
    assert ".contributor-modal-filter-btn" in portfolio_css

    # 4. Dark and light theme contrast on active contributor count badge
    assert ".contributor-banner-count" in style_css
    assert "#active-contributor-count" in style_css
    assert "rgba(59, 130, 246, 0.16) !important;" in style_css
    assert "#93c5fd !important;" in style_css

    assert ".contributor-banner-count" in portfolio_css
    assert "#active-contributor-count" in portfolio_css
    assert "rgba(59, 130, 246, 0.16) !important;" in portfolio_css
    assert "#93c5fd !important;" in portfolio_css


def test_table_view_contributor_modal_scroll_and_print_layout() -> None:
    """Verify By Contributor commit badge styling, table view contributor modal button,
    table fixed layout without horizontal scrollbar, and PDF print table rules."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")

    # 1. By Contributor commit badge & colors
    assert "contributor-group-commit-badge" in main_js
    assert ".contributor-group-commit-badge" in style_css
    assert "rgba(59, 130, 246, 0.14) !important;" in style_css
    assert "#93c5fd !important;" in style_css
    assert "0.75rem !important;" in style_css
    assert ".contributor-group-count-badge" in style_css

    # 2. Table view contributor modal button (opens modal, does not filter)
    assert "table-contributor-modal-btn" in main_js
    assert "renderFindingsTable" in main_js
    assert "openContributorsModal" in main_js
    assert ".table-contributor-modal-btn" in style_css
    assert ".table-contrib-name" in style_css
    assert ".table-contrib-pct" in style_css

    # 3. Table fixed proportional layout & zero horizontal scroll
    assert ".findings-table-wrapper" in style_css
    assert "overflow-x: hidden;" in style_css
    assert "table-layout: fixed;" in style_css
    assert "print-only-triage-status" in main_js
    assert ".print-only-triage-status" in style_css

    # 4. Print table rules prevent vertical letter slicing
    assert ".findings-table th" in style_css
    assert "white-space: nowrap !important;" in style_css
    assert "word-break: normal !important;" in style_css
    assert "display: inline-block !important;" in style_css

    # 5. Table detail row styling and typography reset
    assert "table-summary-row" in main_js
    assert "table-detail-row" in main_js
    assert "table-detail-cell" in main_js
    assert ".findings-table tr.table-detail-row > td" in style_css
    assert ".findings-table .finding-card" in style_css
    assert "white-space: normal !important;" in style_css
    assert "font-family: var(--font-sans" in style_css
    assert ".findings-table tr.table-summary-row > td:nth-child(1)" in style_css

    # 6. Rebalanced column widths (AGENTS 7% never truncated)
    assert 'style="width: 7%;">AGENTS</th>' in main_js
    assert "TITLE</th>" in main_js
    assert "baselineReportData ? '17%' : '20%'" in main_js
    assert "overflow: visible !important;" in style_css
    assert "text-overflow: clip !important;" in style_css


def test_mobile_view_switcher_and_contributor_modal_restructuring() -> None:
    """Verify mobile responsive rules for view-mode-switcher to eliminate button clipping,
    and vertical stacking/restructuring of the contributor modal cards."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"

    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    portfolio_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    portfolio_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")

    # 1. Mobile responsive rules for view-mode-switcher in report.html & style.css
    assert 'class="view-switcher-wrapper flex items-center gap-2.5 flex-wrap"' in report_html
    assert "@media (max-width: 640px)" in style_css
    assert ".view-switcher-wrapper" in style_css
    assert "#view-mode-switcher," in style_css
    assert ".view-mode-switcher {" in style_css
    assert "grid-template-columns: repeat(4, auto) !important;" in style_css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr)) !important;" in style_css

    # 2. Contributor modal top vertical stacking (Line 1: Name, Line 2: Pct, Line 3: Provenance)
    assert ".contributor-modal-top" in style_css
    assert "flex-direction: column !important;" in style_css
    assert "align-items: flex-start !important;" in style_css
    assert ".contributor-modal-pct" in style_css
    assert "text-align: left !important;" in style_css

    assert ".contributor-modal-top" in portfolio_css
    assert "flex-direction: column !important;" in portfolio_css
    assert "align-items: flex-start !important;" in portfolio_css

    # 3. Contributor modal cards and body overflow prevention
    assert "overflow-x: hidden !important;" in style_css
    assert "overflow-y: auto !important;" in style_css
    assert "overflow-x: hidden !important;" in portfolio_css
    assert "overflow-y: auto !important;" in portfolio_css

    # 4. JS DOM structure: Contributed pct sits directly in contributor-modal-top
    assert '<div class="contributor-modal-pct">Contributed: ${pct}%</div>' in main_js
    assert '<div class="contributor-modal-pct">Contributed: ${pct}%</div>' in portfolio_js
    assert '<span class="prov-sep"> • </span>' in main_js
    assert '<span class="prov-sep"> • </span>' in portfolio_js


def test_html_dashboard_partial_review_metadata_and_warning_banner(tmp_path: Path) -> None:
    """Verify partial-review fields serialize and UI templates include offline warning banner."""
    from datetime import UTC, datetime

    from erboard.core.agent import AgentResult
    from erboard.review.execution import AgentExecution, AgentExecutionStatus, ReviewExecution
    from erboard.review.state import ReviewState
    from erboard.synthesis.models import ReviewSynthesis

    state = ReviewState()
    state.add_result(AgentResult(agent_name="repository-analyst", summary="Repo ok", findings=[]))
    state.execution = ReviewExecution(
        repository_name="partial-app",
        repository_path=str(tmp_path),
        provider="gemini",
        model="gemini-3.1-flash-lite",
        started_at=datetime.now(UTC),
        agents=[
            AgentExecution(agent_name="repository-analyst", status=AgentExecutionStatus.COMPLETED),
            AgentExecution(
                agent_name="scalability",
                status=AgentExecutionStatus.FAILED,
                error="503 UNAVAILABLE",
            ),
        ],
    )
    state.synthesis = ReviewSynthesis(
        executive_summary="Deterministic fallback summary",
        used_deterministic_fallback=True,
        fallback_reason="503 UNAVAILABLE",
    )
    state.metadata["failed_agent_names"] = ["scalability"]
    state.metadata["synthesis_fallback"] = True
    state.metadata["synthesis_fallback_reason"] = "503 UNAVAILABLE"
    state.metadata["incomplete_review"] = True
    state.metadata["checkpoint_retained"] = True
    state.metadata["recovery_command"] = "erboard review ."

    report = FinalReviewReport.from_review_state(state)
    assert report.incomplete_review is True
    assert report.failed_agent_names == ["scalability"]
    assert report.synthesis_fallback is True
    assert report.checkpoint_retained is True
    assert report.recovery_command == "erboard review ."

    base_reports_dir = tmp_path / "reports"
    review_cfg = resolve_review_config(repository=tmp_path)
    target_dir, json_file = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=base_reports_dir,
        refresh_ui=True,
    )
    assert target_dir is not None and json_file is not None

    persisted = json.loads(json_file.read_text(encoding="utf-8"))
    assert persisted["incomplete_review"] is True
    assert persisted["failed_agent_names"] == ["scalability"]
    assert persisted["synthesis_fallback"] is True
    assert persisted["checkpoint_retained"] is True
    assert persisted["recovery_command"] == "erboard review ."

    html_content = (target_dir / "report.html").read_text(encoding="utf-8")
    js_content = (target_dir / "main.js").read_text(encoding="utf-8")
    css_content = (target_dir / "style.css").read_text(encoding="utf-8")

    assert 'id="partial-review-banner"' in html_content
    assert 'id="partial-review-command"' in html_content
    assert "renderPartialReviewBanner" in js_content
    assert "synthesis used deterministic fallback" in js_content
    assert ".partial-review-banner" in css_content
    assert "https://" not in html_content


def test_report_pdf_export_wysiwyg_live_ui_state_preservation() -> None:
    """Verify report.html PDF export strictly preserves live UI states (WYSIWYG)."""
    root = Path(__file__).resolve().parent.parent.parent
    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")

    # 1. report.html includes the toolbar toggle button (hidden in print)
    assert 'id="toggle-all-evidence-btn"' in report_html
    assert "Expand All Evidence" in report_html
    assert "no-print" in report_html

    # 2. main.js syncs live <details> and view states onto clone without forcing expansion
    export_start = main_js.index("async function exportAsPdf")
    export_end = main_js.index("function computeFindingFingerprint", export_start)
    export_fn_src = main_js[export_start:export_end]

    assert 'document.querySelectorAll(".evidence-excerpt-details").forEach' not in export_fn_src
    assert 'document.querySelectorAll(".finding-card-details").forEach' not in export_fn_src
    assert 'telemetryTableWrapper.classList.remove("hidden")' not in export_fn_src

    assert 'document.querySelectorAll("details")' in export_fn_src
    assert 'clone.querySelectorAll("details")' in export_fn_src
    assert "if (liveEl.open)" in export_fn_src
    assert 'cloneEl.setAttribute("open", "")' in export_fn_src
    assert 'cloneEl.removeAttribute("open")' in export_fn_src

    # Table view, By File, By Contributor, and Telemetry state syncing
    assert 'document.querySelectorAll("tr.table-detail-row")' in export_fn_src
    assert 'clone.querySelectorAll("tr.table-detail-row")' in export_fn_src
    assert ".file-group-body" in export_fn_src
    assert ".contributor-group-body" in export_fn_src
    assert "isTelemetryCollapsed" in export_fn_src

    # Toggle All Evidence defaults to collapsed
    assert "let allEvidenceExpanded = false;" in main_js
    assert 'document.getElementById("toggle-all-evidence-btn")' in main_js
    assert "Collapse All Evidence" in main_js

    # Deterministic Table row expansion toggle in main.js
    assert 'detailTr.classList.toggle("expanded", isExpanded)' in main_js
    assert 'detailTr.classList.toggle("hidden", !isExpanded)' in main_js
    assert "detailTr.hidden = !isExpanded;" in main_js

    # 3. style.css @media print strictly respects [open] on <details> and hidden states
    print_section = style_css[style_css.rindex("@media print") :]
    assert "#toggle-all-evidence-btn" in print_section
    assert "details:not([open]) > *:not(summary)" in print_section
    assert "details[open] > *:not(summary)" in print_section
    assert "details > summary" in print_section
    assert "details[open] > summary" in print_section
    assert ".evidence-excerpt-details summary {\n    display: none !important;" not in print_section
    assert ".findings-table tr.table-detail-row[hidden]" in print_section
    assert ".findings-table tr.table-detail-row.hidden" in print_section
    assert ".findings-table tr.table-detail-row:not(.expanded):not(.is-expanded)" in print_section
    assert (
        ".findings-table tr.table-detail-row.expanded:not(.hidden):not([hidden])" in print_section
    )
    assert "display: table-row !important;" in print_section
    assert ".file-group-body.hidden" in print_section
    assert ".contributor-group-body.hidden" in print_section
    assert "body.print-include-telemetry #execution-telemetry-section:not(.hidden)" in print_section


def test_provider_model_provenance_ui_labels_and_duration_guard() -> None:
    """Verify PROVIDER/MODEL labels, Model pill row above Contributor, stacked MODEL/STATUS,
    and effective duration guard across report.html, hiring-signals-report.html, JS, CSS, docs."""
    templates_dir = TEMPLATES_DIR
    report_html = (templates_dir / "report.html").read_text(encoding="utf-8")
    main_js = (templates_dir / "main.js").read_text(encoding="utf-8")
    style_css = (templates_dir / "style.css").read_text(encoding="utf-8")
    hiring_html = (templates_dir / "hiring-signals-report.html").read_text(encoding="utf-8")
    portfolio_js = (templates_dir / "portfolio.js").read_text(encoding="utf-8")
    portfolio_css = (templates_dir / "portfolio.css").read_text(encoding="utf-8")
    docs_json = (templates_dir / "docs.json").read_text(encoding="utf-8")

    # 1. Telemetry card uses PROVIDER / MODEL (never ENGINE)
    assert ">ENGINE<" not in report_html
    assert 'id="stat-provider-label"' in report_html
    assert 'id="stat-provider"' in report_html
    assert 'id="stat-model-label"' in report_html
    assert 'id="stat-model"' in report_html
    assert "PROVIDERS" in main_js
    assert "MODELS" in main_js
    assert "Engine:" not in main_js

    # 2. Defensive duration guard against partial resumed duration
    assert "computeEffectiveDuration" in main_js
    assert "sumAgentDuration" in main_js

    # 3. Dedicated Model pill row above Contributor on Finding & Signal cards
    assert "resolveFindingProvenance" in main_js
    assert "finding-model-row" in main_js
    assert "finding-model-badge" in main_js
    assert main_js.index("finding-model-row") < main_js.index("finding-contributor-row")

    assert "resolveSignalProvenance" in portfolio_js
    assert "finding-model-row" in portfolio_js
    assert "${modelRowHtml}" in portfolio_js
    assert portfolio_js.index("${modelRowHtml}") < portfolio_js.index("${contribRowHtml}")

    # Mobile & wrap-safe styling for long model names in both CSS bundles
    for css_text in (style_css, portfolio_css):
        assert ".finding-model-row" in css_text
        assert ".finding-model-badge" in css_text
        assert "overflow-wrap: anywhere;" in css_text
        assert "word-break: break-word;" in css_text

    # 4. Telemetry table header & stacked MODEL / STATUS cell
    assert ">Model / Status<" in report_html
    assert "telemetry-model-status-cell" in main_js
    assert "telemetry-model-name" in main_js
    assert "data-agent-provider=" in main_js
    assert "data-agent-model=" in main_js
    assert ".telemetry-model-status-cell" in style_css
    assert ".telemetry-model-name" in style_css

    # 5. Hiring signals uses Provider / Model instead of Engine / Model
    assert "Engine / Model" not in hiring_html
    assert "Provider / Model" in hiring_html
    assert "Engine:" not in hiring_html
    assert "Engine:" not in portfolio_js
    assert "Providers / Models" in portfolio_js

    # 6. docs.json updated from Engine to Provider/Model
    assert '"Engine:' not in docs_json
    assert "Provider(s):" in docs_json
    assert "Model / Status:" in docs_json


@pytest.mark.parametrize(
    ("project_type", "expected_primary_color"),
    [
        ("cli", "#10b981"),
        ("service", "#6366f1"),
        ("library", "#2563eb"),
        ("unknown", "#475569"),
    ],
)
def test_static_defect_review_hero_title_across_archetypes(
    project_type: str,
    expected_primary_color: str,
    tmp_path: Path,
) -> None:
    """Verify report.html hero title and subtitle remain static across all archetypes."""
    archetype = get_archetype_profile(project_type)
    html_content = generate_report_html(
        project_name="sample-repo",
        archetype=archetype,
    )

    assert f"<title>sample-repo — {DEFECT_REVIEW_HERO_TITLE}</title>" in html_content
    assert f'id="archetype-banner-title">{DEFECT_REVIEW_HERO_TITLE}</span>' in html_content
    assert DEFECT_REVIEW_HERO_SUBTITLE in html_content
    assert archetype.title not in html_content
    assert archetype.subtitle not in html_content
    assert archetype.primary_color == expected_primary_color

    report = _create_sample_report(repo_name="sample-repo", project_types=[project_type])
    review_cfg = resolve_review_config(repository=tmp_path)
    target_dir, _ = persist_html_dashboard(
        report=report,
        review_config=review_cfg,
        base_dir=tmp_path / "reports",
        refresh_ui=True,
    )
    assert target_dir is not None
    css_content = (target_dir / "style.css").read_text(encoding="utf-8")
    assert f"--archetype-primary: {expected_primary_color}" in css_content
    manifest = json.loads((target_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["project_types"] == [project_type]

    main_js = (TEMPLATES_DIR / "main.js").read_text(encoding="utf-8")
    assert f'const DEFECT_REVIEW_HERO_TITLE = "{DEFECT_REVIEW_HERO_TITLE}";' in main_js
    assert (
        "heroReviewTitle.textContent = `${projName} \\u2014 ${DEFECT_REVIEW_HERO_TITLE}`" in main_js
    )
    assert "heroReviewTitle.textContent = `${projName} \\u2014 ${archetype.title}`" not in main_js
    assert "heroReviewSubtitle.textContent = DEFECT_REVIEW_HERO_SUBTITLE" in main_js


def test_zero_shift_triage_badge_and_mobile_pdf_dropdown_templates() -> None:
    """Verify single bottom green triage toast (no inline badge) and mobile PDF dropdown rules."""
    main_js = (TEMPLATES_DIR / "main.js").read_text(encoding="utf-8")
    style_css = (TEMPLATES_DIR / "style.css").read_text(encoding="utf-8")
    portfolio_js = (TEMPLATES_DIR / "portfolio.js").read_text(encoding="utf-8")
    portfolio_css = (TEMPLATES_DIR / "portfolio.css").read_text(encoding="utf-8")

    # 1. Single bottom green toast with zero layout shift (no adjacent .triage-save-badge)
    assert "triage-select-wrap" in main_js
    assert ".triage-select-wrap" in style_css
    assert "triage-save-badge" not in main_js
    assert "triage-save-badge" not in style_css
    toast_idx = style_css.index(".toast-notice {")
    toast_block = style_css[toast_idx : toast_idx + 400]
    assert "position: fixed;" in toast_block
    assert "max-width: calc(100vw - 32px);" in toast_block
    assert ".toast-notice.toast-success" in style_css
    assert "html.dark .toast-notice.toast-success" in style_css

    # 2. Mobile-safe Export PDF dropdown
    assert "function positionExportPdfDropdown()" in main_js
    assert "positionExportPdfDropdown();" in main_js
    assert "@media (max-width: 640px)" in style_css
    mobile_idx = style_css.index("@media (max-width: 640px)")
    mobile_block = style_css[mobile_idx : mobile_idx + 3000]
    assert ".pdf-dropdown-menu" in mobile_block
    assert "max-width: calc(100vw - 24px);" in mobile_block

    # 3. Portfolio dashboard symmetry
    assert "function positionExportPdfDropdown()" in portfolio_js
    assert "max-width: calc(100vw - 24px);" in portfolio_css


def test_cross_platform_heading_fonts_and_impact_recommendation_typography() -> None:
    """Verify Windows-safe font stack/weights and readable Impact/Recommendation typography."""
    report_html = (TEMPLATES_DIR / "report.html").read_text(encoding="utf-8")
    hiring_html = (TEMPLATES_DIR / "hiring-signals-report.html").read_text(encoding="utf-8")
    style_css = (TEMPLATES_DIR / "style.css").read_text(encoding="utf-8")
    portfolio_css = (TEMPLATES_DIR / "portfolio.css").read_text(encoding="utf-8")
    main_js = (TEMPLATES_DIR / "main.js").read_text(encoding="utf-8")

    expected_stack = (
        '"Inter", "Segoe UI Variable Display", "Segoe UI Variable Text", '
        '"Segoe UI", -apple-system, BlinkMacSystemFont, "Roboto", "Ubuntu", '
        '"Cantarell", "Helvetica Neue", Arial, sans-serif'
    )
    for css_text in (style_css, portfolio_css):
        assert f"--font-sans: {expected_stack};" in css_text
        assert "font-synthesis-weight: none;" in css_text
        assert "-webkit-font-smoothing: antialiased;" in css_text
        assert not re.search(r"font-weight:\s*(800|900)\b", css_text)

    for html_text in (report_html, hiring_html):
        assert "font-extrabold" not in html_text
        assert "font-black" not in html_text

    # Impact & Actionable Recommendation must use readable >= 0.875rem body text (not text-xs)
    assert 'impactBox.className = "finding-impact-rec impact-box rounded-lg text-sm' in main_js
    assert 'recBox.className = "finding-impact-rec recommendation-box rounded-lg text-sm' in main_js
    impact_idx = style_css.index(".impact-text {")
    impact_block = style_css[impact_idx : impact_idx + 200]
    assert "font-size: 0.875rem;" in impact_block
    rec_idx = style_css.index(".recommendation-text {")
    rec_block = style_css[rec_idx : rec_idx + 200]
    assert "font-size: 0.875rem;" in rec_block
    assert 'showToast("✓' not in main_js


def test_brand_lockup_typography_alignment_and_tabular_numerals_parity() -> None:
    """Verify brand lockup, section-heading scale, KPI wrapping, and tabular-nums parity."""
    report_html = (TEMPLATES_DIR / "report.html").read_text(encoding="utf-8")
    hiring_html = (TEMPLATES_DIR / "hiring-signals-report.html").read_text(encoding="utf-8")
    style_css = (TEMPLATES_DIR / "style.css").read_text(encoding="utf-8")
    portfolio_css = (TEMPLATES_DIR / "portfolio.css").read_text(encoding="utf-8")
    main_js = (TEMPLATES_DIR / "main.js").read_text(encoding="utf-8")
    portfolio_js = (TEMPLATES_DIR / "portfolio.js").read_text(encoding="utf-8")

    # 1. Brand lockup parity across style.css and single .brand-badge in portfolio.css
    assert ".brand-icon {" in style_css
    assert ".brand-badge-text {" in style_css
    assert len(re.findall(r"(?m)^\.brand-badge\s*\{", portfolio_css)) == 1

    # 2. Shared .section-heading and tabular-nums in both stylesheets
    for css_text in (style_css, portfolio_css):
        assert ".section-heading {" in css_text
        assert "font-variant-numeric: tabular-nums;" in css_text

    # 3. Unified .section-heading usage across report.html and hiring-signals-report.html
    assert 'class="section-heading text-slate-900 dark:text-slate-100"' in report_html
    assert '<h3 class="section-heading">Stakeholder Perspective Lenses</h3>' in hiring_html
    assert '<h3 class="section-heading">Signal Dimension Matrix</h3>' in hiring_html
    assert '<h3 class="section-heading signals-title">Hiring Signals Explorer</h3>' in hiring_html

    # 4. KPI .sev-desc allows wrapping without ellipsis clipping
    sev_desc_match = re.search(r"(?m)^\.sev-desc\s*\{([^}]+)\}", style_css)
    assert sev_desc_match is not None
    sev_desc_block = sev_desc_match.group(1)
    assert "white-space: normal;" in sev_desc_block
    assert "text-overflow: ellipsis" not in sev_desc_block

    # 5. Empty evHeading spacer removed & formatLensText trims narratives
    assert "evHeading" not in main_js
    assert "String(rawText).trim()" in portfolio_js


def test_hiring_signals_chunk_executions_and_usage_persistence_and_backcompat(
    tmp_path: Path,
) -> None:
    """Verify ChunkExecutionReport, isolated usage aggregation, persistence, and backcompat."""
    from erboard.core.agent import AgentResult
    from erboard.core.findings import Finding, FindingCategory, FindingSeverity
    from erboard.llm.models import LLMUsage
    from erboard.reporting import ChunkExecutionReport, HiringSignalsReport
    from erboard.review.state import ReviewState

    assert DASHBOARD_UI_VERSION == "2.1"

    # 1. Backward compatibility: legacy HiringSignalsReport without chunk_executions
    legacy = HiringSignalsReport.model_validate(
        {
            "enabled": True,
            "project_types": ["cli"],
            "executive_summary": "Legacy summary.",
            "context_tokens": 5000,
        }
    )
    assert legacy.chunk_executions == []

    # 2. Isolated hiring-signals run with usage=None falls back to chunk_executions sum
    state_sum = ReviewState()
    state_sum.add_result(
        AgentResult(
            agent_name="hiring-signals",
            summary="Executive Summary: Good craft.",
            usage=None,
            findings=[
                Finding(
                    category=FindingCategory.HIRING_SIGNALS,
                    severity=FindingSeverity.INFO,
                    title="[DEMONSTRATED] Strong Architecture",
                    description="Clear modules.",
                    impact="Easy to evolve.",
                    recommendation="Highlight.",
                    confidence=0.92,
                    evidence_ids=["ev-1"],
                )
            ],
            data={
                "chunks_analyzed": 2,
                "context_tokens": 4200,
                "total_files_analyzed": 12,
                "chunk_duration_seconds": 14.25,
                "providers": ["gemini"],
                "models": ["gemini-3.5-flash-lite"],
                "chunk_executions": [
                    {
                        "chunk_index": 1,
                        "total_chunks": 2,
                        "files_count": 6,
                        "estimated_tokens": 2100,
                        "duration_seconds": 6.0,
                        "input_tokens": 1100,
                        "output_tokens": 250,
                        "total_tokens": 1350,
                        "raw_signals_count": 1,
                        "added_signals_count": 1,
                        "deduplicated_signals_count": 0,
                        "resumed": True,
                        "provider": "gemini",
                        "model": "gemini-3.5-flash-lite",
                    },
                    "malformed-entry-skipped",
                    {
                        "chunk_index": 2,
                        "total_chunks": 2,
                        "files_count": 6,
                        "estimated_tokens": 2100,
                        "duration_seconds": 8.25,
                        "input_tokens": 900,
                        "output_tokens": 150,
                        "total_tokens": 1050,
                        "raw_signals_count": 2,
                        "added_signals_count": 1,
                        "deduplicated_signals_count": 1,
                        "resumed": False,
                        "provider": "gemini",
                        "model": "gemini-3.5-flash-lite",
                    },
                ],
            },
        )
    )

    report_sum = FinalReviewReport.from_review_state(state_sum)
    assert report_sum.hiring_signals is not None
    assert len(report_sum.hiring_signals.chunk_executions) == 2
    assert isinstance(report_sum.hiring_signals.chunk_executions[0], ChunkExecutionReport)
    assert report_sum.total_usage == LLMUsage(
        input_tokens=2000, output_tokens=400, total_tokens=2400
    )
    assert report_sum.statistics.prompt_tokens == 2000
    assert report_sum.statistics.completion_tokens == 400
    assert report_sum.statistics.total_tokens == 2400

    # 3. Persisted JSON carries chunk_executions, total_usage, statistics, and legacy fields
    review_cfg = resolve_review_config(repository=tmp_path)
    _, json_path = persist_hiring_signals_dashboard(
        report=report_sum,
        review_config=review_cfg,
        base_dir=tmp_path / "reports",
    )
    assert json_path is not None
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(saved["hiring_signals"]["chunk_executions"]) == 2
    assert saved["total_usage"] == {
        "input_tokens": 2000,
        "output_tokens": 400,
        "total_tokens": 2400,
    }
    assert saved["statistics"]["prompt_tokens"] == 2000
    assert saved["statistics"]["completion_tokens"] == 400
    assert saved["statistics"]["total_tokens"] == 2400
    assert saved["context_tokens"] == 4200
    assert saved["total_files_analyzed"] == 12
