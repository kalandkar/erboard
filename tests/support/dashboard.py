from __future__ import annotations

import http.server
import threading
from pathlib import Path

from erboard.reporting.server import create_dashboard_server


class ManagedDashboardServer:
    """Managed dashboard HTTP server running on an ephemeral port in a daemon thread."""

    def __init__(self, directory: Path, host: str = "127.0.0.1") -> None:
        self.directory = directory
        self.host = host
        self.server: http.server.ThreadingHTTPServer | None = None
        self.port: int = 0
        self.thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> ManagedDashboardServer:
        self.server, self.port = create_dashboard_server(
            self.directory,
            preferred_port=0,
            host=self.host,
        )
        self.server.quiet = True  # Suppress verbose terminal output in test harness
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=3.0)


def serve_dashboard(
    directory: Path,
    host: str = "127.0.0.1",
) -> ManagedDashboardServer:
    """Start and return a managed dashboard server bound to an ephemeral loopback port."""
    server = ManagedDashboardServer(directory=directory, host=host)
    return server.start()
