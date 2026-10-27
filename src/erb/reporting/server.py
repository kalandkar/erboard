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

from erb.reporting.html_dashboard import scan_reports_dir


class DashboardRequestHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP request handler serving static dashboard files and dynamic /api/reports endpoint."""

    def __init__(self, *args: Any, directory: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self) -> None:
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path in ("/api/reports", "/api/reports/"):
            self.send_api_reports()
            return

        if path == "/":
            self.path = "/report.html"

        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def send_api_reports(self) -> None:
        """Serve dynamic list of available JSON reports."""
        dir_path = Path(self.directory)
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

    def log_message(self, format: str, *args: Any) -> None:
        # Silence default access logs so stdout and stderr remain clean
        pass


def create_dashboard_server(
    directory: Path,
    preferred_port: int = 8765,
    host: str = "0.0.0.0",
) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Create a ThreadingHTTPServer bound to host (default 0.0.0.0).

    Tries preferred_port first then port 0.
    """
    handler_factory = functools.partial(DashboardRequestHandler, directory=str(directory))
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
) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Run local HTTP server and optionally open the user's default browser."""
    server, actual_port = create_dashboard_server(directory, preferred_port=port, host=host)
    url = f"http://{host}:{actual_port}/report.html"

    sys.stderr.write(f"\nServing HTML dashboard at {url}\nPress Ctrl+C to stop.\n\n")
    sys.stderr.flush()

    if open_browser:
        browser_url = (
            f"http://127.0.0.1:{actual_port}/report.html"
            if host == "0.0.0.0"
            else url
        )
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
