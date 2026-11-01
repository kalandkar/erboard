from __future__ import annotations

import functools
import http.server
import json
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

from erb.reporting.html_dashboard import scan_hiring_signals_reports_dir, scan_reports_dir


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
        return server, server.server_address[1]
    except OSError:
        server = http.server.ThreadingHTTPServer((host, 0), handler_factory)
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
    url = f"http://{host}:{actual_port}/{entry_page}"

    sys.stderr.write(f"\nServing HTML dashboard at {url}\nPress Ctrl+C to stop.\n\n")
    sys.stderr.flush()

    if open_browser:
        browser_url = f"http://127.0.0.1:{actual_port}/{entry_page}" if host == "0.0.0.0" else url
        try:
            webbrowser.open(browser_url)
        except Exception:
            pass

    if block:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            sys.stderr.write("\nDashboard server stopped.\n")
            sys.stderr.flush()
        finally:
            server.server_close()
    else:
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

    return server, actual_port


# Alias for backward and cross-module compatibility
serve_project_dashboard = run_dashboard_server
