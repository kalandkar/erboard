from __future__ import annotations

import concurrent.futures
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tests.support.dashboard import ManagedDashboardServer


def _http_get(url: str) -> tuple[int, dict[str, str], bytes]:
    """Helper to perform HTTP GET returning (status_code, headers_dict, body_bytes)."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, resp.read()
    except urllib.error.HTTPError as err:
        headers = {k.lower(): v for k, v in err.headers.items()}
        return err.code, headers, err.read()


def _http_post(
    url: str, data: bytes | str | dict, content_type: str = "application/json"
) -> tuple[int, dict[str, str], bytes]:
    """Helper to perform HTTP POST returning (status_code, headers_dict, body_bytes)."""
    if isinstance(data, dict):
        payload = json.dumps(data).encode("utf-8")
    elif isinstance(data, str):
        payload = data.encode("utf-8")
    else:
        payload = data

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": content_type, "Content-Length": str(len(payload))},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, resp.read()
    except urllib.error.HTTPError as err:
        headers = {k.lower(): v for k, v in err.headers.items()}
        return err.code, headers, err.read()


def test_static_assets_served_with_no_store_headers(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify static dashboard assets are served with mandatory no-cache/no-store headers."""
    server, reports_dir = dashboard

    assets = ["/", "/defects", "/report", "/report.html", "/main.js", "/style.css", "/docs.json"]
    for path in assets:
        status, headers, body = _http_get(f"{server.url}{path}")
        assert status == 200, f"Expected 200 for {path}, got {status}"
        assert len(body) > 0, f"Body empty for asset {path}"

        cache_control = headers.get("cache-control", "").lower()
        assert "no-cache" in cache_control, f"no-cache missing for {path}: {cache_control}"
        assert "no-store" in cache_control, f"no-store missing for {path}: {cache_control}"
        assert "must-revalidate" in cache_control, f"must-revalidate missing for {path}"


def test_clean_dashboard_routes_and_trailing_slash_redirects(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify /defects, /signals aliases, legacy HTML routes, and 302 trailing-slash redirects."""
    import http.client
    import urllib.parse

    server, reports_dir = dashboard
    (reports_dir / "hiring-signals-report.html").write_text(
        "<!DOCTYPE html><html><body>HIRING_SIGNALS_INTEGRATION</body></html>",
        encoding="utf-8",
    )

    report_html = _http_get(f"{server.url}/report.html")[2]
    for path in ("/defects", "/report"):
        status, _, body = _http_get(f"{server.url}{path}")
        assert status == 200
        assert body == report_html

    for path in ("/signals", "/hiring-signals", "/hiring-signals-report.html"):
        status, _, body = _http_get(f"{server.url}{path}")
        assert status == 200
        assert b"HIRING_SIGNALS_INTEGRATION" in body

    parsed = urllib.parse.urlparse(server.url)
    assert parsed.hostname is not None and parsed.port is not None
    for slash_path, target_location in (
        ("/defects/", "/defects"),
        ("/report/", "/defects"),
        ("/signals/", "/signals"),
        ("/hiring-signals/", "/signals"),
    ):
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
        try:
            conn.request("GET", slash_path)
            resp = conn.getresponse()
            assert resp.status == 302
            assert resp.getheader("Location") == target_location
        finally:
            conn.close()


def test_api_reports_manifest_and_fallback_rescan(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify /api/reports serves manifest.json and rescans when manifest is deleted."""
    server, reports_dir = dashboard

    # 1. First fetch: loads manifest.json
    status, headers, body = _http_get(f"{server.url}/api/reports")
    assert status == 200
    assert "application/json" in headers.get("content-type", "")
    manifest_data = json.loads(body.decode("utf-8"))
    assert isinstance(manifest_data, dict)
    reports = manifest_data.get("reports", [])
    assert len(reports) >= 1
    report_filename = reports[0]["filename"]
    assert report_filename.endswith(".json")

    # 2. Delete manifest.json
    manifest_path = reports_dir / "manifest.json"
    if manifest_path.exists():
        manifest_path.unlink()

    # 3. Second fetch: falls back to scan_reports_dir
    status2, headers2, body2 = _http_get(f"{server.url}/api/reports")
    assert status2 == 200
    scanned_data = json.loads(body2.decode("utf-8"))
    assert isinstance(scanned_data, dict)
    scanned_reports = scanned_data.get("reports", [])
    assert any(r["filename"] == report_filename for r in scanned_reports)


def test_api_hiring_signals_reports(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify /api/hiring-signals-reports serves reports and handles manifest deletion."""
    server, reports_dir = dashboard

    # Seed dummy hiring signals report and manifest
    dummy_report = {
        "metadata": {
            "project_name": "planted-issues",
            "timestamp": "2026-01-01T00:00:00Z",
            "report_type": "hiring_signals",
        },
        "contributors": [],
        "signals": [],
    }
    report_file = reports_dir / "planted-issues_hiring-signals_report_2026-01-01.json"
    report_file.write_text(json.dumps(dummy_report), encoding="utf-8")

    manifest_file = reports_dir / "hiring-signals_manifest.json"
    manifest_data = {
        "project_name": "planted-issues",
        "latest": report_file.name,
        "reports": [
            {
                "filename": report_file.name,
                "label": "2026-01-01",
                "timestamp": "20260101_000000",
            }
        ],
    }
    manifest_file.write_text(json.dumps(manifest_data), encoding="utf-8")

    # 1. Fetch with manifest present
    status, headers, body = _http_get(f"{server.url}/api/hiring-signals-reports")
    assert status == 200
    data = json.loads(body.decode("utf-8"))
    assert isinstance(data, dict)
    assert any(r.get("filename") == report_file.name for r in data.get("reports", []))

    # 2. Delete manifest and assert fallback directory scan works
    manifest_file.unlink()
    status2, _, body2 = _http_get(f"{server.url}/api/hiring-signals-reports")
    assert status2 == 200
    data2 = json.loads(body2.decode("utf-8"))
    assert isinstance(data2, dict)
    assert any(r.get("filename") == report_file.name for r in data2.get("reports", []))


def test_api_triage_persistence_and_sync(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify /api/triage updates report JSON, triage_state.json, and syncs across reports."""
    server, reports_dir = dashboard

    # Find the primary review report JSON
    report_files = [
        f for f in reports_dir.glob("planted-issues_report_*.json") if "hiring" not in f.name
    ]
    assert report_files, "No primary report file found"
    target_report_file = report_files[0]

    report_data = json.loads(target_report_file.read_text(encoding="utf-8"))
    findings = report_data.get("findings", [])
    assert findings, "No findings in report to triage"
    target_finding = findings[0]
    finding_id = target_finding["id"]

    # Create a secondary report file containing the same finding to test multi-report sync
    secondary_report_file = reports_dir / "planted-issues_report_2026-01-01T12-00-00Z.json"
    secondary_data = {
        "metadata": {"project_name": "planted-issues", "timestamp": "2026-01-01T12:00:00Z"},
        "findings": [
            {
                "id": finding_id,
                "category": target_finding.get("category", "security"),
                "severity": target_finding.get("severity", "critical"),
                "title": target_finding.get("title", "Test Title"),
                "description": target_finding.get("description", "Test Desc"),
                "impact": target_finding.get("impact", "Test Impact"),
                "recommendation": target_finding.get("recommendation", "Test Rec"),
                "confidence": 0.9,
                "evidence_ids": target_finding.get("evidence_ids", []),
                "triage_status": "open",
            }
        ],
    }
    secondary_report_file.write_text(json.dumps(secondary_data), encoding="utf-8")

    # POST triage update
    payload = {
        "report_filename": target_report_file.name,
        "finding_id": finding_id,
        "triage_status": "acknowledged",
    }
    status, _, body = _http_post(f"{server.url}/api/triage", payload)
    assert status == 200
    resp_data = json.loads(body.decode("utf-8"))
    assert resp_data["status"] == "ok"
    assert resp_data["triage_status"] == "acknowledged"

    # Assert 1: Target report JSON updated
    updated_primary = json.loads(target_report_file.read_text(encoding="utf-8"))
    matching_primary = [f for f in updated_primary["findings"] if f["id"] == finding_id]
    assert matching_primary[0]["triage_status"] == "acknowledged"

    # Assert 2: triage_state.json created and updated
    triage_state_path = reports_dir / "triage_state.json"
    assert triage_state_path.is_file()
    triage_map = json.loads(triage_state_path.read_text(encoding="utf-8"))
    assert triage_map.get(finding_id) == "acknowledged"

    # Assert 3: Secondary report synced
    updated_secondary = json.loads(secondary_report_file.read_text(encoding="utf-8"))
    matching_secondary = [f for f in updated_secondary["findings"] if f["id"] == finding_id]
    assert matching_secondary[0]["triage_status"] == "acknowledged"


def test_api_triage_validation_and_rejections(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify /api/triage enforces schema validation, safe extensions, and rejects traversal."""
    server, reports_dir = dashboard

    report_files = list(reports_dir.glob("planted-issues_report_*.json"))
    valid_filename = report_files[0].name

    # 1. Non-JSON body -> 400
    status, _, _ = _http_post(f"{server.url}/api/triage", "not-a-json-payload")
    assert status == 400

    # 2. Invalid triage_status -> 400
    status, _, _ = _http_post(
        f"{server.url}/api/triage",
        {
            "report_filename": valid_filename,
            "finding_id": "sec:1",
            "triage_status": "invalid_status_xyz",
        },
    )
    assert status == 400

    # 3. Missing report_filename -> 400
    status, _, _ = _http_post(
        f"{server.url}/api/triage",
        {"finding_id": "sec:1", "triage_status": "open"},
    )
    assert status == 400

    # 4. Non-JSON extension -> 400
    status, _, _ = _http_post(
        f"{server.url}/api/triage",
        {
            "report_filename": "report.html",
            "finding_id": "sec:1",
            "triage_status": "open",
        },
    )
    assert status == 400

    # 5. Path traversal attempt -> 403
    status, _, _ = _http_post(
        f"{server.url}/api/triage",
        {
            "report_filename": "../../../etc/passwd.json",
            "finding_id": "sec:1",
            "triage_status": "open",
        },
    )
    assert status == 403


def test_api_triage_lan_readonly_and_loopback_allowed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify POST /api/triage blocks non-loopback clients while allowing loopback on 0.0.0.0."""
    from erboard.reporting import server as server_mod
    from tests.support.dashboard import serve_dashboard

    reports_dir = tmp_path / "lan-reports"
    reports_dir.mkdir()
    report_file = reports_dir / "lan-proj_report_01012026_120000.json"
    original_payload = {
        "repository": "lan-proj",
        "findings": [
            {
                "id": "sec:1",
                "category": "security",
                "title": "Hardcoded Secret",
                "evidence": ["app.py:4"],
                "triage_status": "open",
            }
        ],
    }
    original_text = json.dumps(original_payload, indent=2)
    report_file.write_text(original_text, encoding="utf-8")

    srv = serve_dashboard(reports_dir, host="0.0.0.0")
    try:
        base_url = f"http://127.0.0.1:{srv.port}"

        # 1. Non-loopback client rejected with 403 and zero disk changes
        monkeypatch.setattr(server_mod, "_is_loopback_client", lambda _ip: False)
        status_blocked, _, body_blocked = _http_post(
            f"{base_url}/api/triage",
            {
                "report_filename": report_file.name,
                "finding_id": "sec:1",
                "triage_status": "acknowledged",
            },
        )
        assert status_blocked == 403
        assert json.loads(body_blocked.decode("utf-8")) == {
            "error": "Cannot edit: read-only mode (LAN)",
            "status": 403,
        }
        assert report_file.read_text(encoding="utf-8") == original_text
        assert not (reports_dir / "triage_state.json").exists()

        # 2. Loopback client succeeds (200 OK) and persists even when bound to 0.0.0.0
        monkeypatch.undo()
        status_ok, _, body_ok = _http_post(
            f"{base_url}/api/triage",
            {
                "report_filename": report_file.name,
                "finding_id": "sec:1",
                "triage_status": "acknowledged",
            },
        )
        assert status_ok == 200
        assert json.loads(body_ok.decode("utf-8")).get("triage_status") == "acknowledged"
        updated_report = json.loads(report_file.read_text(encoding="utf-8"))
        assert updated_report["findings"][0]["triage_status"] == "acknowledged"
        triage_state = json.loads((reports_dir / "triage_state.json").read_text(encoding="utf-8"))
        assert triage_state.get("sec:1") == "acknowledged"
    finally:
        srv.stop()


def test_concurrent_triage_thread_safety(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify concurrent triage POST requests do not corrupt report files or triage_state."""
    server, reports_dir = dashboard

    report_files = [
        f for f in reports_dir.glob("planted-issues_report_*.json") if "hiring" not in f.name
    ]
    target_report_file = report_files[0]
    report_data = json.loads(target_report_file.read_text(encoding="utf-8"))
    findings = report_data.get("findings", [])
    finding_id = findings[0]["id"]

    statuses = ["open", "in_progress", "acknowledged", "false_positive"]

    def post_worker(idx: int) -> int:
        status_to_set = statuses[idx % len(statuses)]
        code, _, _ = _http_post(
            f"{server.url}/api/triage",
            {
                "report_filename": target_report_file.name,
                "finding_id": finding_id,
                "triage_status": status_to_set,
            },
        )
        return code

    # Execute 12 concurrent requests
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(post_worker, range(12)))

    assert all(code == 200 for code in results), f"Some concurrent requests failed: {results}"

    # Verify report JSON and triage_state.json remain uncorrupted and syntactically valid
    final_report = json.loads(target_report_file.read_text(encoding="utf-8"))
    assert "findings" in final_report

    triage_state_path = reports_dir / "triage_state.json"
    assert triage_state_path.is_file()
    final_triage_state = json.loads(triage_state_path.read_text(encoding="utf-8"))
    assert final_triage_state.get(finding_id) in statuses


def test_concurrent_mixed_requests_stress(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Stress-test ThreadingHTTPServer with concurrent GET and POST /api/triage traffic."""
    server, reports_dir = dashboard
    assert server.host == "127.0.0.1"
    assert server.port > 0

    report_files = [
        f for f in reports_dir.glob("planted-issues_report_*.json") if "hiring" not in f.name
    ]
    assert report_files, "No primary report file found"
    target_report_file = report_files[0]
    report_data = json.loads(target_report_file.read_text(encoding="utf-8"))
    findings = report_data.get("findings", [])
    assert findings, "No findings in report to triage"
    finding_id = findings[0]["id"]

    statuses = ["open", "in_progress", "acknowledged", "false_positive"]

    def worker(idx: int) -> tuple[str, int]:
        op = idx % 4
        if op == 0:
            code, _, body = _http_get(f"{server.url}/defects")
            assert b"Engineering Defect Review" in body
            return "GET /defects", code
        if op == 1:
            code, _, body = _http_get(f"{server.url}/api/reports")
            parsed = json.loads(body.decode("utf-8"))
            assert isinstance(parsed, dict) and isinstance(parsed.get("reports"), list)
            return "GET /api/reports", code
        if op == 2:
            code, _, body = _http_get(f"{server.url}/docs.json")
            parsed = json.loads(body.decode("utf-8"))
            assert isinstance(parsed, dict) and isinstance(parsed.get("sections"), dict)
            return "GET /docs.json", code

        status_to_set = statuses[(idx // 4) % len(statuses)]
        code, _, body = _http_post(
            f"{server.url}/api/triage",
            {
                "report_filename": target_report_file.name,
                "finding_id": finding_id,
                "triage_status": status_to_set,
            },
        )
        parsed = json.loads(body.decode("utf-8"))
        assert parsed.get("status") == "ok"
        assert parsed.get("triage_status") == status_to_set
        return "POST /api/triage", code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(worker, range(32)))

    assert all(code == 200 for _, code in results), f"Concurrent stress failures: {results}"

    triage_state_path = reports_dir / "triage_state.json"
    assert triage_state_path.is_file()
    final_triage_state = json.loads(triage_state_path.read_text(encoding="utf-8"))
    assert final_triage_state.get(finding_id) in statuses

    final_report = json.loads(target_report_file.read_text(encoding="utf-8"))
    assert "findings" in final_report


def test_api_export_pdf_negative_cascade_returns_501_and_cleans_temp_files(
    dashboard: tuple[ManagedDashboardServer, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /api/export-pdf returns 501 fallback and cleans temp files when all engines fail."""
    import importlib
    import subprocess
    import types

    from erboard.reporting import pdf_renderer
    from erboard.reporting import server as server_mod

    server, reports_dir = dashboard
    assert server.host == "127.0.0.1"
    assert server.port > 0

    def failing_chromium_runner(
        cmd: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="chromium crashed")

    class FailingHTML:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def write_pdf(self) -> bytes:
            raise RuntimeError("weasyprint failed")

    class FailingSyncPlaywright:
        def __enter__(self) -> object:
            raise RuntimeError("playwright failed")

        def __exit__(self, *args: object) -> None:
            pass

    real_import_module = importlib.import_module

    def failing_import_module(name: str, package: str | None = None) -> object:
        if name == "weasyprint":
            return types.SimpleNamespace(HTML=FailingHTML)
        if name == "playwright.sync_api":
            return types.SimpleNamespace(sync_playwright=lambda: FailingSyncPlaywright())
        return real_import_module(name, package=package)

    monkeypatch.setattr(server_mod, "find_headless_browser_binary", lambda: "/usr/bin/fake-chrome")
    monkeypatch.setattr(server_mod.subprocess, "run", failing_chromium_runner)
    monkeypatch.setattr(pdf_renderer.importlib, "import_module", failing_import_module)

    status, headers, body = _http_post(
        f"{server.url}/api/export-pdf",
        {"html": "<html><body><h1>Cascade Failure Test</h1></body></html>", "filename": "fail.pdf"},
    )
    assert status == 501
    assert "application/json" in headers.get("content-type", "")
    resp = json.loads(body.decode("utf-8"))
    assert resp.get("status") == "fallback"
    assert list(reports_dir.rglob(".tmp_export_*")) == []


def test_api_export_pdf_success_and_fallback(
    dashboard: tuple[ManagedDashboardServer, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /api/export-pdf produces PDF bytes or fallback status when engine is absent."""
    server, _ = dashboard

    # 1. Successful PDF render
    html_sample = (
        "<!DOCTYPE html><html><head><title>Test</title></head>"
        "<body><h1>Engineering Review Board Export</h1><p>Test PDF Content</p></body></html>"
    )
    status, headers, body = _http_post(
        f"{server.url}/api/export-pdf",
        {"html": html_sample, "filename": "sample_export.pdf"},
    )
    # On systems with headless browser (google-chrome/chromium), it succeeds with 200 and %PDF-
    if status == 200:
        assert headers.get("content-type") == "application/pdf"
        assert body.startswith(b"%PDF-"), "Generated PDF does not start with %PDF- magic bytes"
        assert 'filename="sample_export.pdf"' in headers.get("content-disposition", "")
    else:
        # Graceful fallback code 501 when no browser is installed
        assert status == 501
        resp = json.loads(body.decode("utf-8"))
        assert resp.get("status") == "fallback"

    # 2. Validation: Non-JSON body -> 400
    status_bad, _, _ = _http_post(f"{server.url}/api/export-pdf", "not-a-json")
    assert status_bad == 400

    # 3. Validation: Missing 'html' -> 400
    status_missing, _, _ = _http_post(
        f"{server.url}/api/export-pdf",
        {"filename": "missing_html.pdf"},
    )
    assert status_missing == 400


def test_api_export_pdf_loopback_restriction_over_http(
    dashboard: tuple[ManagedDashboardServer, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /api/export-pdf rejects non-loopback clients with 403 without rendering PDF."""
    from erboard.reporting import server as server_mod

    server, _ = dashboard
    assert server_mod._is_loopback_client("127.0.0.1") is True
    assert server_mod._is_loopback_client("::1") is True
    assert server_mod._is_loopback_client("::ffff:127.0.0.1") is True
    assert server_mod._is_loopback_client("localhost") is True
    assert server_mod._is_loopback_client("192.168.1.50") is False
    assert server_mod._is_loopback_client(None) is False

    render_called = False

    def _fail_if_called(*args: object, **kwargs: object) -> bytes | None:
        nonlocal render_called
        render_called = True
        return b"%PDF-1.4"

    monkeypatch.setattr(server_mod, "render_html_to_pdf_bytes", _fail_if_called)
    monkeypatch.setattr(server_mod, "_is_loopback_client", lambda _ip: False)

    status, _, body = _http_post(
        f"{server.url}/api/export-pdf",
        {"html": "<html><body>Remote</body></html>", "filename": "remote.pdf"},
    )
    assert status == 403
    assert render_called is False
    resp = json.loads(body.decode("utf-8"))
    assert resp.get("status") == 403
    assert "localhost" in resp.get("error", "").lower()


def test_api_export_pdf_defect_review_with_hiring_signals_body_text(
    dashboard: tuple[ManagedDashboardServer, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /api/export-pdf keeps Defect Review footer when body mentions 'hiring-signals'."""
    import subprocess

    from erboard.reporting import server as server_mod

    server, _ = dashboard
    captured_htmls: list[str] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        for arg in cmd:
            if arg.startswith("--print-to-pdf="):
                Path(arg.split("=", 1)[1]).write_bytes(
                    b"%PDF-1.4\nDefect Review \xe2\x80\xa2 Generated by ERBoard\n%%EOF"
                )
        html_path = Path(cmd[-1].removeprefix("file://"))
        captured_htmls.append(html_path.read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(server_mod, "find_headless_browser_binary", lambda: "/usr/bin/chrome")
    monkeypatch.setattr(server_mod.subprocess, "run", fake_run)

    html_snapshot = (
        '<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"></head>'
        "<body><section class='finding-card'>"
        "<p class='finding-description'>Avoid running hiring-signals in defect mode.</p>"
        "</section></body></html>"
    )

    # Without explicit footer_label: body text alone must not trigger Hiring Signals
    status1, _, body1 = _http_post(
        f"{server.url}/api/export-pdf",
        {"html": html_snapshot, "filename": "erboard_report.pdf"},
    )
    assert status1 == 200
    assert body1.startswith(b"%PDF-")

    # Explicit footer_label honored even if filename mentions hiring-signals
    status2, _, body2 = _http_post(
        f"{server.url}/api/export-pdf",
        {
            "html": html_snapshot,
            "filename": "erboard_hiring-signals_notes.pdf",
            "footer_label": "Defect Review • Generated by ERBoard",
        },
    )
    assert status2 == 200
    assert body2.startswith(b"%PDF-")

    assert len(captured_htmls) == 2
    for rendered_html in captured_htmls:
        assert "Defect Review \\2022  Generated by ERBoard" in rendered_html
        assert "Hiring Signals \\2022  Generated by ERBoard" not in rendered_html


def test_api_file_content_blocks_secret_and_ignored_files_and_redacts_inline(
    tmp_path: Path,
) -> None:
    """Verify /api/file-content blocks expanded secret/ignored files and redacts inline secrets."""
    from erboard.reporting.server import run_dashboard_server

    project_dir = tmp_path / "project"
    project_dir.mkdir()
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()

    (repo_dir / ".gitignore").write_text("ignored_local.txt\n", encoding="utf-8")
    (repo_dir / "ignored_local.txt").write_text("secret_ignored\n", encoding="utf-8")
    (repo_dir / "keys.json").write_text('{"api_key": "secret"}\n', encoding="utf-8")
    (repo_dir / "secrets.yml").write_text("token: secret\n", encoding="utf-8")
    fake_vertex_key = "AQ." + "FakeVertexTestToken0123456789abcdef"
    (repo_dir / "config.json").write_text(
        f'{{"ERB_GEMINI_API_KEY": "{fake_vertex_key}"}}\n',
        encoding="utf-8",
    )

    server, port = run_dashboard_server(
        project_dir, port=0, open_browser=False, block=False, repo_path=repo_dir
    )
    base_url = f"http://127.0.0.1:{port}"

    try:
        for blocked in ("keys.json", "secrets.yml", "ignored_local.txt"):
            status, _, _ = _http_get(f"{base_url}/api/file-content?path={blocked}")
            assert status == 403, f"Expected 403 for {blocked}, got {status}"

        status, _, body = _http_get(f"{base_url}/api/file-content?path=config.json")
        assert status == 200
        data = json.loads(body.decode("utf-8"))
        assert fake_vertex_key not in data["content"]
        assert "<REDACTED_SECRET:google_vertex_key>" in data["content"]
    finally:
        server.shutdown()
        server.server_close()


def test_security_headers_on_html_assets_api_and_error_responses(
    dashboard: tuple[ManagedDashboardServer, Path],
) -> None:
    """Verify strict offline security headers on HTML, CSS, JSON API, and 403 responses."""
    server, reports_dir = dashboard
    (reports_dir / "hiring-signals-report.html").write_text(
        "<!DOCTYPE html><html><body>Signals</body></html>",
        encoding="utf-8",
    )

    expected_csp = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )

    def _assert_security_headers(headers: dict[str, str], label: str) -> None:
        assert headers.get("x-content-type-options") == "nosniff", label
        assert headers.get("x-frame-options") == "DENY", label
        assert headers.get("referrer-policy") == "no-referrer", label
        assert headers.get("content-security-policy") == expected_csp, label

    for route in ("/defects", "/signals", "/style.css", "/api/reports"):
        status, headers, _ = _http_get(f"{server.url}{route}")
        assert status == 200, f"Unexpected status {status} for {route}"
        _assert_security_headers(headers, route)

    # 403 JSON error via path traversal on /api/triage
    status_403, headers_403, _ = _http_post(
        f"{server.url}/api/triage",
        {
            "report_filename": "../../../etc/passwd.json",
            "finding_id": "sec:1",
            "triage_status": "open",
        },
    )
    assert status_403 == 403
    _assert_security_headers(headers_403, "403 /api/triage")

    # 403 JSON error via sensitive file on /api/file-content
    status_file_403, headers_file_403, _ = _http_get(f"{server.url}/api/file-content?path=.env")
    assert status_file_403 == 403
    _assert_security_headers(headers_file_403, "403 /api/file-content")


def test_post_endpoints_security_hardening_over_http(
    dashboard: tuple[ManagedDashboardServer, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify live HTTP enforcement of CSRF Origin, Content-Type 415, size cap 413, and filename."""
    import http.client
    import urllib.parse

    from erboard.reporting import server as server_mod

    server, reports_dir = dashboard
    report_files = [
        f for f in reports_dir.glob("planted-issues_report_*.json") if "hiring" not in f.name
    ]
    report_name = report_files[0].name
    parsed = urllib.parse.urlparse(server.url)
    assert parsed.hostname is not None and parsed.port is not None

    def _raw_post(path: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str]]:
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=10)
        try:
            conn.request("POST", path, body=body, headers=headers)
            resp = conn.getresponse()
            resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}
        finally:
            conn.close()

    triage_payload = json.dumps(
        {"report_filename": report_name, "finding_id": "sec:1", "triage_status": "open"}
    ).encode("utf-8")

    # 1. Wrong Content-Type -> 415
    status_415, _ = _raw_post(
        "/api/triage",
        triage_payload,
        {"Content-Type": "text/plain", "Content-Length": str(len(triage_payload))},
    )
    assert status_415 == 415

    # 2. Cross-origin Origin -> 403
    status_origin, _ = _raw_post(
        "/api/triage",
        triage_payload,
        {
            "Content-Type": "application/json",
            "Content-Length": str(len(triage_payload)),
            "Origin": "https://evil.example",
        },
    )
    assert status_origin == 403

    # 3. Sec-Fetch-Site: cross-site -> 403
    status_sfs, _ = _raw_post(
        "/api/export-pdf",
        b"{}",
        {
            "Content-Type": "application/json",
            "Content-Length": "2",
            "Sec-Fetch-Site": "cross-site",
        },
    )
    assert status_sfs == 403

    # 4. Oversized Content-Length -> 413 without sending payload
    status_413, _ = _raw_post(
        "/api/triage",
        b"",
        {
            "Content-Type": "application/json",
            "Content-Length": str(server_mod.MAX_TRIAGE_BODY_BYTES + 1),
        },
    )
    assert status_413 == 413

    # 5. Loopback Origin + CR/LF filename sanitized cleanly
    monkeypatch.setattr(server_mod, "render_html_to_pdf_bytes", lambda *a, **kw: b"%PDF-1.4\n%%EOF")
    pdf_payload = json.dumps(
        {"html": "<html><body>Safe</body></html>", "filename": 'evil.pdf"\r\nX-Injected: 1'}
    ).encode("utf-8")
    status_pdf, pdf_headers = _raw_post(
        "/api/export-pdf",
        pdf_payload,
        {
            "Content-Type": "application/json",
            "Content-Length": str(len(pdf_payload)),
            "Origin": server.url,
        },
    )
    assert status_pdf == 200
    assert "x-injected" not in pdf_headers
    disp = pdf_headers.get("content-disposition", "")
    assert "\r" not in disp and "\n" not in disp and disp.endswith('.pdf"')
