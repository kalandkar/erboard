from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import webbrowser
from pathlib import Path
from typing import Any

from erb.reporting.html_dashboard import (
    compute_finding_fingerprint,
    scan_hiring_signals_reports_dir,
    scan_reports_dir,
)


def find_headless_browser_binary() -> str | None:
    """Discover the first available browser binary for headless PDF conversion."""
    custom_bin = os.environ.get("ERB_CHROME_BINARY")
    if custom_bin and shutil.which(custom_bin):
        return shutil.which(custom_bin)

    candidates = (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "microsoft-edge-stable",
        "brave-browser",
    )
    for name in candidates:
        bin_path = shutil.which(name)
        if bin_path:
            return bin_path
    return None


def render_html_to_pdf_bytes(html_content: str, base_dir: Path) -> bytes | None:
    """Convert HTML content into PDF bytes using an automatic local engine cascade.

    Writes html_content to a temporary .html file inside base_dir so all relative
    assets (CSS, fonts, images) resolve naturally, and cleans up temporary files
    in a finally block.
    """
    tmp_id = f"{os.getpid()}_{uuid.uuid4().hex[:8]}"
    tmp_html_path = base_dir / f".tmp_export_{tmp_id}.html"
    tmp_pdf_path = base_dir / f".tmp_export_{tmp_id}.pdf"

    try:
        tmp_html_path.write_text(html_content, encoding="utf-8")

        # 1. Primary: Headless Chromium / Chrome CLI
        browser_bin = find_headless_browser_binary()
        if browser_bin:
            cmd = [
                browser_bin,
                "--headless",
                "--disable-gpu",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--no-pdf-header-footer",
                "--print-to-pdf-no-header",
                f"--print-to-pdf={tmp_pdf_path}",
                tmp_html_path.resolve().as_uri(),
            ]
            try:
                subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if tmp_pdf_path.is_file() and tmp_pdf_path.stat().st_size > 0:
                    return tmp_pdf_path.read_bytes()
            except Exception:
                pass

        # 2. Secondary fallback: WeasyPrint (if available)
        try:
            import importlib

            wp = importlib.import_module("weasyprint")
            return wp.HTML(  # type: ignore[no-any-return]
                string=html_content,
                base_url=str(base_dir.resolve()),
            ).write_pdf()
        except Exception:
            pass

        # 3. Secondary fallback: Playwright (if available)
        try:
            import importlib

            pw_sync = importlib.import_module("playwright.sync_api")
            sync_playwright = pw_sync.sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(tmp_html_path.resolve().as_uri(), wait_until="networkidle")
                pdf_bytes = page.pdf(
                    print_background=True,
                    display_header_footer=False,
                    prefer_css_page_size=True,
                )
                browser.close()
                if pdf_bytes:
                    return bytes(pdf_bytes)
        except Exception:
            pass

        return None
    finally:
        for p in (tmp_html_path, tmp_pdf_path):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass


class DashboardRequestHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP request handler serving static dashboard files and dynamic /api endpoints."""

    def __init__(
        self,
        *args: Any,
        directory: str | None = None,
        entry_page: str = "report.html",
        **kwargs: Any,
    ) -> None:
        self.entry_page = entry_page
        super().__init__(*args, directory=directory, **kwargs)

    @property
    def project_dir(self) -> Path:
        return Path(self.directory) if self.directory else Path.cwd()

    def do_POST(self) -> None:
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path in ("/api/triage", "/api/triage/"):
            self.handle_api_triage()
            return

        if path in ("/api/export-pdf", "/api/export-pdf/"):
            self.handle_api_export_pdf()
            return

        self.send_error(404, "Endpoint not found")

    def handle_api_export_pdf(self) -> None:
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length)
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            self.send_error(400, "Invalid JSON body")
            return

        html_content = data.get("html", "")
        if not html_content or not isinstance(html_content, str):
            self.send_error(400, "Missing or invalid 'html' in request body")
            return

        raw_filename = data.get("filename", "erb_report.pdf")
        if not isinstance(raw_filename, str) or not raw_filename.strip():
            raw_filename = "erb_report.pdf"

        # Sanitize filename: strip directory traversal, ensure .pdf extension
        safe_filename = re.sub(r'[/\\?%*:|"<>]+', "_", Path(raw_filename).name).strip()
        if not safe_filename.lower().endswith(".pdf"):
            safe_filename = f"{safe_filename}.pdf"
        if safe_filename in ("", ".pdf"):
            safe_filename = "erb_report.pdf"

        project_dir = self.project_dir.resolve()
        pdf_bytes = render_html_to_pdf_bytes(html_content, project_dir)

        if pdf_bytes is None:
            resp_payload = json.dumps({
                "status": "fallback",
                "message": "No headless PDF engine found; falling back to print",
            }).encode("utf-8")
            self.send_response(501)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp_payload)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(resp_payload)
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header(
            "Content-Disposition", f'attachment; filename="{safe_filename}"'
        )
        self.send_header("Content-Length", str(len(pdf_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(pdf_bytes)

    def handle_api_triage(self) -> None:
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length)
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            self.send_error(400, "Invalid JSON body")
            return

        report_filename = data.get("report_filename")
        finding_id = data.get("finding_id", "")
        fingerprint = data.get("fingerprint", "")
        triage_status = str(data.get("triage_status", "")).lower().strip()

        allowed_statuses = {"open", "in_progress", "acknowledged", "false_positive"}
        if triage_status not in allowed_statuses:
            self.send_error(400, f"Invalid triage_status: {triage_status}")
            return

        # Security validation for report_filename: safe .json file, no traversal
        project_dir = self.project_dir.resolve()
        if (
            not report_filename
            or not isinstance(report_filename, str)
            or not report_filename.endswith(".json")
        ):
            self.send_error(400, "Invalid or missing report_filename")
            return

        target_file = (project_dir / report_filename).resolve()
        try:
            target_file.relative_to(project_dir)
        except ValueError:
            self.send_error(403, "Path traversal forbidden")
            return

        # 1. Update target report file if it exists
        updated = False
        if target_file.is_file():
            try:
                report_data = json.loads(target_file.read_text(encoding="utf-8"))
                findings = report_data.get("findings", [])
                for f in findings:
                    f_id = f.get("id")
                    f_fp = compute_finding_fingerprint(f)
                    if (finding_id and f_id == finding_id) or (fingerprint and f_fp == fingerprint):
                        f["triage_status"] = triage_status
                        updated = True
                if updated:
                    self._atomic_write_json(target_file, report_data)
            except Exception:
                pass

        # 2. Update triage_state.json
        triage_state_path = project_dir / "triage_state.json"
        triage_map: dict[str, str] = {}
        if triage_state_path.is_file():
            try:
                triage_map = json.loads(triage_state_path.read_text(encoding="utf-8"))
            except Exception:
                triage_map = {}

        if fingerprint:
            triage_map[fingerprint] = triage_status
        if finding_id:
            triage_map[finding_id] = triage_status

        try:
            self._atomic_write_json(triage_state_path, triage_map)
        except Exception:
            pass

        # 3. Synchronize matching findings across other *_report_*.json in project_dir
        other_files = list(project_dir.glob("*_report_*.json"))
        report_json_file = project_dir / "report.json"
        if report_json_file.is_file():
            other_files.append(report_json_file)

        for other_json in other_files:
            if other_json == target_file:
                continue
            try:
                rep = json.loads(other_json.read_text(encoding="utf-8"))
                other_findings = rep.get("findings", [])
                other_updated = False
                for of in other_findings:
                    of_id = of.get("id")
                    of_fp = compute_finding_fingerprint(of)
                    if (
                        (fingerprint and of_fp == fingerprint)
                        or (finding_id and of_id == finding_id)
                    ):
                        of["triage_status"] = triage_status
                        other_updated = True
                if other_updated:
                    self._atomic_write_json(other_json, rep)
            except Exception:
                continue

        resp_payload = json.dumps({
            "status": "ok",
            "saved": True,
            "updated": True,
            "triage_status": triage_status,
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(resp_payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(resp_payload)

    @staticmethod
    def _atomic_write_json(target_path: Path, data: Any) -> None:
        temp_file = target_path.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
        try:
            content = json.dumps(data, indent=2) + "\n"
            temp_file.write_text(content, encoding="utf-8")
            temp_file.replace(target_path)
        except Exception:
            if temp_file.exists():
                try:
                    temp_file.unlink()
                except OSError:
                    pass
            raise

    def do_GET(self) -> None:
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path in ("/api/reports", "/api/reports/"):
            self.send_api_reports()
            return

        if path in (
            "/api/hiring-signals-reports",
            "/api/hiring-signals-reports/",
            "/api/portfolio-reports",
            "/api/portfolio-reports/",
        ):
            self.send_api_hiring_signals_reports()
            return

        if path in ("/docs.json", "/docs.json/"):
            self.send_docs_json()
            return

        if path in ("/portfolio_manifest.json", "/portfolio_manifest.json/"):
            dir_path = Path(self.directory) if self.directory else Path.cwd()
            if not (dir_path / "portfolio_manifest.json").is_file() and (
                dir_path / "hiring-signals_manifest.json"
            ).is_file():
                self.path = "/hiring-signals_manifest.json"

        if path in ("/hiring-signals_manifest.json", "/hiring-signals_manifest.json/"):
            dir_path = Path(self.directory) if self.directory else Path.cwd()
            if not (dir_path / "hiring-signals_manifest.json").is_file() and (
                dir_path / "portfolio_manifest.json"
            ).is_file():
                self.path = "/portfolio_manifest.json"

        if path == "/":
            dir_path = Path(self.directory) if self.directory else Path.cwd()
            if hasattr(self, "entry_page") and self.entry_page:
                self.path = f"/{self.entry_page}"
            elif (
                not (dir_path / "report.html").is_file()
                and (dir_path / "hiring-signals-report.html").is_file()
            ):
                self.path = "/hiring-signals-report.html"
            else:
                self.path = "/report.html"

        # Check for initial browser tab connection confirmation
        target_pages = {"/", "/report.html", "/hiring-signals-report.html"}
        entry_page_attr = getattr(self, "entry_page", None)
        if entry_page_attr:
            target_pages.add(f"/{entry_page_attr.lstrip('/')}")

        if path in target_pages:
            server = getattr(self, "server", None)
            if server is not None and not getattr(server, "initial_page_connected", False):
                server.initial_page_connected = True
                page_name = self.path.lstrip("/")
                if page_name not in ("report.html", "hiring-signals-report.html"):
                    page_name = entry_page_attr.lstrip("/") if entry_page_attr else "report.html"

                is_pytest = "PYTEST_CURRENT_TEST" in os.environ
                quiet = getattr(server, "quiet", None)
                should_log = (quiet is False) or (not is_pytest and not quiet)

                if should_log:
                    sys.stderr.write(
                        f"  ✓ Browser tab connected — {page_name} loaded\n"
                    )
                    sys.stderr.flush()
                    _print_stop_prompt(server)

        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def send_api_reports(self) -> None:
        """Serve dynamic list of available JSON engineering defect reports."""
        dir_path = Path(self.directory) if self.directory else Path.cwd()
        manifest_file = dir_path / "manifest.json"
        if manifest_file.is_file():
            try:
                data = json.loads(manifest_file.read_text(encoding="utf-8"))
            except Exception:
                data = scan_reports_dir(dir_path)
        else:
            data = scan_reports_dir(dir_path)

        payload = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(payload)

    def send_api_hiring_signals_reports(self) -> None:
        """Serve dynamic list of available hiring-signals JSON reports."""
        dir_path = Path(self.directory) if self.directory else Path.cwd()
        manifest_file = dir_path / "hiring-signals_manifest.json"
        if not manifest_file.is_file():
            manifest_file = dir_path / "portfolio_manifest.json"
        if manifest_file.is_file():
            try:
                data = json.loads(manifest_file.read_text(encoding="utf-8"))
            except Exception:
                data = scan_hiring_signals_reports_dir(dir_path)
        else:
            data = scan_hiring_signals_reports_dir(dir_path)

        payload = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(payload)

    def send_api_portfolio_reports(self) -> None:
        """Backward-compatible alias for send_api_hiring_signals_reports."""
        self.send_api_hiring_signals_reports()

    def send_docs_json(self) -> None:
        """Serve section documentation docs.json from project directory or fallback to template."""
        from erb.reporting.html_dashboard import TEMPLATES_DIR, _ensure_project_docs_json

        dir_path = Path(self.directory) if self.directory else Path.cwd()
        docs_file = dir_path / "docs.json"
        if not docs_file.is_file():
            try:
                docs_file = _ensure_project_docs_json(dir_path)
            except Exception:
                pass

        if docs_file.is_file():
            try:
                payload = docs_file.read_bytes()
            except Exception:
                payload = (TEMPLATES_DIR / "docs.json").read_bytes()
        else:
            payload = (TEMPLATES_DIR / "docs.json").read_bytes()

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        # Silence default access logs so stdout and stderr remain clean
        pass


def _print_stop_prompt(server: Any) -> None:
    """Print Ctrl+C prompt if server is running in blocking mode and prompt hasn't been emitted."""
    if server is not None and getattr(server, "block", False):
        if not getattr(server, "stop_prompt_printed", False):
            server.stop_prompt_printed = True
            sys.stderr.write("Press Ctrl+C to stop.\n")
            sys.stderr.flush()


def _launch_browser_gracefully(
    url: str,
    force_isolate: bool = False,
    sleep_time: float = 0.25,
) -> None:
    """Launch url in the user's default browser with OS file-descriptor isolation.

    Captures file descriptors 1 (stdout) and 2 (stderr) during browser launch
    to prevent Chromium zygote IPC teardown broken-pipe warnings from polluting
    the terminal. Emits a clean Step 2 status line indicating handoff or launch success.
    """
    is_monkeypatched = getattr(webbrowser.open, "__module__", "") != "webbrowser"
    in_test_env = "PYTEST_CURRENT_TEST" in os.environ

    if (is_monkeypatched or in_test_env) and not force_isolate:
        success = False
        try:
            res = webbrowser.open(url)
            success = res is not False
        except Exception:
            success = False

        if success:
            sys.stderr.write("  ✓ Browser launched successfully\n")
        else:
            sys.stderr.write("  ! Could not auto-launch browser. Open the URL above manually.\n")
        sys.stderr.flush()
        return

    captured_output = ""
    success = False

    sys.stdout.flush()
    sys.stderr.flush()

    saved_stdout = -1
    saved_stderr = -1
    has_saved_fds = False

    try:
        saved_stdout = os.dup(1)
        saved_stderr = os.dup(2)
        has_saved_fds = True
    except Exception:
        has_saved_fds = False

    if has_saved_fds:
        temp_file = None
        try:
            temp_file = tempfile.TemporaryFile(mode="w+b")
            os.dup2(temp_file.fileno(), 1)
            os.dup2(temp_file.fileno(), 2)
            try:
                res = webbrowser.open(url)
                success = res is not False
            except Exception:
                success = False

            if sleep_time > 0:
                time.sleep(sleep_time)
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            try:
                os.dup2(saved_stdout, 1)
                os.dup2(saved_stderr, 2)
                os.close(saved_stdout)
                os.close(saved_stderr)
            except Exception:
                pass

            if temp_file is not None:
                try:
                    temp_file.seek(0)
                    captured_output = temp_file.read().decode("utf-8", errors="replace")
                    temp_file.close()
                except Exception:
                    pass
    else:
        try:
            res = webbrowser.open(url)
            success = res is not False
        except Exception:
            success = False
        if sleep_time > 0:
            time.sleep(sleep_time)

    # Filter out Chromium internal zygote broken-pipe lines
    filtered_lines = [
        line
        for line in captured_output.splitlines()
        if "zygote_linux.cc" not in line
        and "zygote_main_linux.cc" not in line
        and not ("broken pipe" in line.lower() and "zygote" in line.lower())
    ]
    _ = "\n".join(filtered_lines)

    if "opening in existing browser session" in captured_output.lower():
        sys.stderr.write("  ✓ Browser handoff complete (opened tab in existing browser session)\n")
    elif success:
        sys.stderr.write("  ✓ Browser launched successfully\n")
    else:
        sys.stderr.write("  ! Could not auto-launch browser. Open the URL above manually.\n")
    sys.stderr.flush()


def create_dashboard_server(
    directory: Path,
    preferred_port: int = 8765,
    host: str = "0.0.0.0",
    entry_page: str = "report.html",
) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Create a ThreadingHTTPServer bound to host (default 0.0.0.0).

    Tries preferred_port first then port 0.
    """
    handler_factory = functools.partial(
        DashboardRequestHandler,
        directory=str(directory),
        entry_page=entry_page,
    )
    try:
        server = http.server.ThreadingHTTPServer((host, preferred_port), handler_factory)
        server.initial_page_connected = False
        server.stop_prompt_printed = False
        return server, server.server_address[1]
    except OSError:
        server = http.server.ThreadingHTTPServer((host, 0), handler_factory)
        server.initial_page_connected = False
        server.stop_prompt_printed = False
        return server, server.server_address[1]


def run_dashboard_server(
    directory: Path,
    port: int = 8765,
    host: str = "0.0.0.0",
    open_browser: bool = True,
    block: bool = True,
    entry_page: str = "report.html",
) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Run local HTTP server and optionally open the user's default browser."""
    server, actual_port = create_dashboard_server(
        directory,
        preferred_port=port,
        host=host,
        entry_page=entry_page,
    )
    server.block = block
    clean_entry = entry_page.lstrip("/")
    display_host = "127.0.0.1" if host in ("0.0.0.0", "127.0.0.1") else host
    browser_url = (
        f"http://{display_host}:{actual_port}/{clean_entry}"
        if clean_entry
        else f"http://{display_host}:{actual_port}/"
    )

    sys.stderr.write(f"  ✓ Local dashboard server ready at {browser_url}\n")
    sys.stderr.flush()

    if open_browser:
        _launch_browser_gracefully(browser_url)
    elif block:
        _print_stop_prompt(server)

    if block:
        fallback_timer: threading.Timer | None = None
        if open_browser:

            def _fallback_prompt() -> None:
                _print_stop_prompt(server)

            fallback_timer = threading.Timer(3.0, _fallback_prompt)
            fallback_timer.daemon = True
            fallback_timer.start()

        try:
            server.serve_forever()
        except KeyboardInterrupt:
            sys.stderr.write("\nDashboard server stopped.\n")
            sys.stderr.flush()
        finally:
            if fallback_timer is not None:
                fallback_timer.cancel()
            server.server_close()
    else:
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

    return server, actual_port


# Alias for backward and cross-module compatibility
serve_project_dashboard = run_dashboard_server
