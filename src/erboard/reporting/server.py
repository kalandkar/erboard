from __future__ import annotations

import functools
import http.server
import ipaddress
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from erboard.logging import get_logger, log_event
from erboard.reporting.browser import (
    KNOWN_CHROMIUM_BINARIES as KNOWN_CHROMIUM_BINARIES,
)
from erboard.reporting.browser import (
    _launch_browser_gracefully as _launch_browser_gracefully,
)
from erboard.reporting.browser import (
    find_headless_browser_binary as find_headless_browser_binary,
)
from erboard.reporting.html_dashboard import (
    compute_finding_fingerprint,
    scan_hiring_signals_reports_dir,
    scan_reports_dir,
)
from erboard.reporting.pdf_renderer import (
    DEFECT_REVIEW_FOOTER_LABEL as DEFECT_REVIEW_FOOTER_LABEL,
)
from erboard.reporting.pdf_renderer import (
    ENGINEERING_REVIEW_FOOTER_LABEL as ENGINEERING_REVIEW_FOOTER_LABEL,
)
from erboard.reporting.pdf_renderer import (
    HIRING_SIGNALS_FOOTER_LABEL as HIRING_SIGNALS_FOOTER_LABEL,
)
from erboard.reporting.pdf_renderer import (
    RUNNING_FOOTER_CSS as RUNNING_FOOTER_CSS,
)
from erboard.reporting.pdf_renderer import (
    _pdf_has_running_footer as _pdf_has_running_footer,
)
from erboard.reporting.pdf_renderer import (
    _stamp_running_footer_fallback as _stamp_running_footer_fallback,
)
from erboard.reporting.pdf_renderer import (
    ensure_running_footer_styles as ensure_running_footer_styles,
)
from erboard.reporting.pdf_renderer import (
    get_running_footer_css as get_running_footer_css,
)
from erboard.reporting.pdf_renderer import (
    render_html_to_pdf_bytes as _render_html_to_pdf_bytes,
)
from erboard.reporting.pdf_renderer import (
    resolve_footer_label as resolve_footer_label,
)
from erboard.reporting.qr import render_terminal_qr
from erboard.repository.ignore import IgnoreMatcher
from erboard.repository.scanner import SECRET_DIRECTORIES, is_secret_or_credential_file
from erboard.repository.secret_redactor import redact_secrets

_logger = get_logger(__name__)


def render_html_to_pdf_bytes(
    html_content: str,
    base_dir: Path,
    footer_label: str | None = None,
    filename: str = "",
    *,
    browser_finder: Callable[[], str | None] | None = None,
    subprocess_runner: Callable[..., subprocess.CompletedProcess[Any]] | None = None,
) -> bytes | None:
    """Convert HTML content into PDF bytes using an automatic local engine cascade."""
    return _render_html_to_pdf_bytes(
        html_content,
        base_dir,
        footer_label=footer_label,
        filename=filename,
        browser_finder=(
            browser_finder if browser_finder is not None else find_headless_browser_binary
        ),
        subprocess_runner=(subprocess_runner if subprocess_runner is not None else subprocess.run),
    )


class DashboardRequestHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP request handler serving static dashboard files and dynamic /api endpoints."""

    def __init__(
        self,
        *args: Any,
        directory: str | None = None,
        entry_page: str = "report.html",
        repo_path: str | Path | None = None,
        **kwargs: Any,
    ) -> None:
        self.entry_page = entry_page
        self._repo_path = Path(repo_path).resolve() if repo_path else None
        super().__init__(*args, directory=directory, **kwargs)

    @property
    def project_dir(self) -> Path:
        return Path(self.directory) if self.directory else Path.cwd()

    @property
    def repo_path(self) -> Path:
        if hasattr(self, "_repo_path") and self._repo_path is not None:
            return self._repo_path
        server = getattr(self, "server", None)
        if server is not None and getattr(server, "repo_path", None) is not None:
            return Path(server.repo_path).resolve()
        report_file = self.project_dir / "report.json"
        if report_file.is_file():
            try:
                data = json.loads(report_file.read_text(encoding="utf-8"))
                repo_field = data.get("repository_path") or data.get("repository")
                if repo_field and Path(repo_field).is_dir():
                    return Path(repo_field).resolve()
            except Exception:
                pass
        return self.project_dir.resolve()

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
        client_addr = getattr(self, "client_address", None)
        client_ip = client_addr[0] if client_addr else None
        if not _is_loopback_client(client_ip):
            log_event(
                _logger,
                logging.WARNING,
                "api_export_pdf_blocked",
                "Blocked non-loopback /api/export-pdf request",
                data={"client_ip": client_ip},
            )
            self._send_json_error(
                403,
                "Server-side PDF export is restricted to localhost; "
                "use your browser's Print / Save as PDF instead.",
            )
            return

        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length)
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            log_event(
                _logger,
                logging.WARNING,
                "api_export_pdf_error",
                "Invalid JSON body in /api/export-pdf",
                exc_info=True,
            )
            self.send_error(400, "Invalid JSON body")
            return

        html_content = data.get("html", "")
        if not html_content or not isinstance(html_content, str):
            self.send_error(400, "Missing or invalid 'html' in request body")
            return

        raw_filename = data.get("filename", "erb_report.pdf")
        if not isinstance(raw_filename, str) or not raw_filename.strip():
            raw_filename = "erb_report.pdf"

        footer_label = data.get("footer_label")

        # Sanitize filename: strip directory traversal, ensure .pdf extension
        safe_filename = re.sub(r'[/\\?%*:|"<>]+', "_", Path(raw_filename).name).strip()
        if not safe_filename.lower().endswith(".pdf"):
            safe_filename = f"{safe_filename}.pdf"
        if safe_filename in ("", ".pdf"):
            safe_filename = "erb_report.pdf"

        project_dir = self.project_dir.resolve()
        pdf_bytes = render_html_to_pdf_bytes(
            html_content, project_dir, footer_label=footer_label, filename=safe_filename
        )

        if pdf_bytes is None:
            log_event(
                _logger,
                logging.WARNING,
                "api_export_pdf",
                "PDF export fell back to browser print (no headless PDF engine found)",
                data={"filename": safe_filename, "status": "fallback"},
            )
            resp_payload = json.dumps(
                {
                    "status": "fallback",
                    "message": "No headless PDF engine found; falling back to print",
                }
            ).encode("utf-8")
            self.send_response(501)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp_payload)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(resp_payload)
            return

        log_event(
            _logger,
            logging.INFO,
            "api_export_pdf",
            f"Exported PDF '{safe_filename}' ({len(pdf_bytes)} bytes)",
            data={
                "filename": safe_filename,
                "status": "success",
                "bytes_count": len(pdf_bytes),
            },
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_filename}"')
        self.send_header("Content-Length", str(len(pdf_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(pdf_bytes)

    def handle_api_triage(self) -> None:
        client_addr = getattr(self, "client_address", None)
        client_ip = client_addr[0] if client_addr else None
        if not _is_loopback_client(client_ip):
            log_event(
                _logger,
                logging.WARNING,
                "api_triage_blocked",
                "Blocked triage mutation from non-loopback client (read-only LAN mode)",
                data={"client_ip": client_ip},
            )
            self._send_json_error(403, "Cannot edit: read-only mode (LAN)")
            return

        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length)
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            log_event(
                _logger,
                logging.WARNING,
                "api_triage_error",
                "Invalid JSON body in /api/triage",
                exc_info=True,
            )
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
                    if (fingerprint and of_fp == fingerprint) or (
                        finding_id and of_id == finding_id
                    ):
                        of["triage_status"] = triage_status
                        other_updated = True
                if other_updated:
                    self._atomic_write_json(other_json, rep)
            except Exception:
                continue

        log_event(
            _logger,
            logging.INFO,
            "api_triage_updated",
            f"Updated triage status to '{triage_status}'",
            data={
                "finding_id": finding_id,
                "fingerprint": fingerprint,
                "status": triage_status,
                "report_filename": report_filename,
            },
        )
        resp_payload = json.dumps(
            {
                "status": "ok",
                "saved": True,
                "updated": True,
                "triage_status": triage_status,
            }
        ).encode("utf-8")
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

        if path in ("/api/file-content", "/api/file-content/"):
            self.send_api_file_content(parsed_url)
            return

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
            if (
                not (dir_path / "portfolio_manifest.json").is_file()
                and (dir_path / "hiring-signals_manifest.json").is_file()
            ):
                self.path = "/hiring-signals_manifest.json"

        if path in ("/hiring-signals_manifest.json", "/hiring-signals_manifest.json/"):
            dir_path = Path(self.directory) if self.directory else Path.cwd()
            if (
                not (dir_path / "hiring-signals_manifest.json").is_file()
                and (dir_path / "portfolio_manifest.json").is_file()
            ):
                self.path = "/portfolio_manifest.json"

        if path in ("/defects/", "/report/"):
            location = f"/defects?{parsed_url.query}" if parsed_url.query else "/defects"
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path in ("/signals/", "/hiring-signals/"):
            location = f"/signals?{parsed_url.query}" if parsed_url.query else "/signals"
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path in ("/defects", "/report"):
            self.path = f"/report.html?{parsed_url.query}" if parsed_url.query else "/report.html"
        elif path in ("/signals", "/hiring-signals"):
            self.path = (
                f"/hiring-signals-report.html?{parsed_url.query}"
                if parsed_url.query
                else "/hiring-signals-report.html"
            )
        elif path == "/":
            dir_path = Path(self.directory) if self.directory else Path.cwd()
            entry_page_attr = getattr(self, "entry_page", None)
            if entry_page_attr and entry_page_attr.lstrip("/") != "report.html":
                self.path = f"/{entry_page_attr.lstrip('/')}"
            elif (
                not (dir_path / "report.html").is_file()
                and (dir_path / "hiring-signals-report.html").is_file()
            ):
                self.path = "/hiring-signals-report.html"
            elif entry_page_attr:
                self.path = f"/{entry_page_attr.lstrip('/')}"
            else:
                self.path = "/report.html"

        # Check for initial browser tab connection confirmation
        target_pages = {
            "/",
            "/defects",
            "/report",
            "/report.html",
            "/signals",
            "/hiring-signals",
            "/hiring-signals-report.html",
        }
        entry_page_attr = getattr(self, "entry_page", None)
        if entry_page_attr:
            target_pages.add(f"/{entry_page_attr.lstrip('/')}")

        if path in target_pages:
            server = getattr(self, "server", None)
            if server is not None and not getattr(server, "initial_page_connected", False):
                server.initial_page_connected = True
                page_name = self.path.split("?", 1)[0].lstrip("/")
                if page_name not in ("report.html", "hiring-signals-report.html"):
                    page_name = entry_page_attr.lstrip("/") if entry_page_attr else "report.html"

                log_event(
                    _logger,
                    logging.INFO,
                    "dashboard_browser_connected",
                    f"Browser tab connected — {page_name} loaded",
                    data={"page": page_name, "request_path": path},
                )

                is_pytest = "PYTEST_CURRENT_TEST" in os.environ
                quiet = getattr(server, "quiet", None)
                should_log = (quiet is False) or (not is_pytest and not quiet)

                if should_log:
                    sys.stderr.write(f"  ✓ Browser tab connected — {page_name} loaded\n")
                    sys.stderr.flush()
                    _print_stop_prompt(server)

        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "frame-ancestors 'none'",
        )
        super().end_headers()

    def _send_json_error(self, code: int, message: str) -> None:
        payload = json.dumps({"error": message, "status": code}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(payload)

    def send_api_file_content(self, parsed_url: urllib.parse.ParseResult) -> None:
        """Serve repository file contents safely, rejecting path traversal and sensitive files."""
        query_params = urllib.parse.parse_qs(parsed_url.query)
        raw_paths = query_params.get("path")
        if not raw_paths or not raw_paths[0].strip():
            self._send_json_error(400, "Missing 'path' parameter")
            return

        rel_path_str = raw_paths[0].strip()

        # Reject path traversal attempts with ".."
        if ".." in rel_path_str.split("/") or ".." in rel_path_str.split("\\"):
            self._send_json_error(403, "Path traversal forbidden")
            return

        base_repo = self.repo_path.resolve()
        target_file = (base_repo / rel_path_str).resolve()

        # Check that target_file is strictly within base_repo
        try:
            target_rel = target_file.relative_to(base_repo)
        except ValueError:
            self._send_json_error(403, "Path traversal forbidden")
            return

        # Reject secret/credential directories, secret filenames, and ignored files
        target_name = target_file.name
        rel_parts = [p.lower() for p in target_rel.parts]

        if any(part in SECRET_DIRECTORIES for part in rel_parts[:-1]):
            self._send_json_error(403, "Access to sensitive file is forbidden")
            return

        if is_secret_or_credential_file(target_name):
            self._send_json_error(403, "Access to sensitive file is forbidden")
            return

        if IgnoreMatcher(base_repo).is_ignored(target_rel):
            self._send_json_error(403, "Access to sensitive or ignored file is forbidden")
            return

        if not target_file.is_file():
            self._send_json_error(404, f"File not found: {rel_path_str}")
            return

        # Check binary file
        try:
            raw_bytes = target_file.read_bytes()
            if b"\x00" in raw_bytes[:4096]:
                self._send_json_error(400, "Binary files cannot be displayed")
                return
            content = redact_secrets(raw_bytes.decode("utf-8"), file_path=target_file).text
        except UnicodeDecodeError:
            self._send_json_error(400, "Binary files cannot be displayed")
            return
        except Exception as exc:
            log_event(
                _logger,
                logging.ERROR,
                "api_file_content_error",
                f"Failed to read file '{rel_path_str}': {exc}",
                data={"path": rel_path_str},
                exc_info=True,
            )
            self._send_json_error(500, f"Failed to read file: {exc}")
            return

        total_lines = len(content.splitlines())
        payload = json.dumps(
            {
                "path": str(target_rel).replace("\\", "/"),
                "total_lines": total_lines,
                "content": content,
            }
        ).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(payload)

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
        from erboard.reporting.html_dashboard import TEMPLATES_DIR, _ensure_project_docs_json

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


def _is_loopback_client(client_host: str | None) -> bool:
    """Return True only if client_host is a loopback address or localhost."""
    if not client_host or not isinstance(client_host, str):
        return False
    cleaned = client_host.strip()
    if not cleaned:
        return False
    if cleaned.lower() == "localhost":
        return True
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return addr.is_loopback


def _detect_lan_ip() -> str | None:
    """Detect the host's outbound LAN IPv4 address via a non-blocking UDP socket probe."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.connect(("8.8.8.8", 80))
            ip = str(sock.getsockname()[0]).strip()
            if not ip or ip.startswith("127.") or ip == "0.0.0.0":
                return None
            return ip
    except OSError:
        return None


def _print_stop_prompt(server: Any) -> None:
    """Print Ctrl+C prompt if server is running in blocking mode and prompt hasn't been emitted."""
    if server is not None and getattr(server, "block", False):
        if not getattr(server, "stop_prompt_printed", False):
            server.stop_prompt_printed = True
            sys.stderr.write("Press Ctrl+C to stop.\n")
            sys.stderr.flush()


def create_dashboard_server(
    directory: Path,
    preferred_port: int = 8765,
    host: str = "127.0.0.1",
    entry_page: str = "report.html",
    repo_path: str | Path | None = None,
) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Create a ThreadingHTTPServer bound to host (default 127.0.0.1).

    Tries preferred_port first then port 0.
    """
    handler_factory = functools.partial(
        DashboardRequestHandler,
        directory=str(directory),
        entry_page=entry_page,
        repo_path=repo_path,
    )
    resolved_repo = Path(repo_path).resolve() if repo_path else None
    try:
        server = http.server.ThreadingHTTPServer((host, preferred_port), handler_factory)
        server.initial_page_connected = False
        server.stop_prompt_printed = False
        server.repo_path = resolved_repo
        return server, server.server_address[1]
    except OSError:
        server = http.server.ThreadingHTTPServer((host, 0), handler_factory)
        server.initial_page_connected = False
        server.stop_prompt_printed = False
        server.repo_path = resolved_repo
        return server, server.server_address[1]


def _entry_page_to_route(entry_page: str) -> str:
    """Map an entry HTML filename to its clean intent-based URL route."""
    cleaned = entry_page.lstrip("/")
    if cleaned == "report.html":
        return "defects"
    if cleaned == "hiring-signals-report.html":
        return "signals"
    return cleaned


def _should_render_qr(host: str, lan_url: str | None, show_qr: bool) -> bool:
    """Return True when a terminal QR code should be rendered to stderr for LAN sharing."""
    if not show_qr or not lan_url or _is_loopback_client(host):
        return False
    if "PYTEST_CURRENT_TEST" in os.environ:
        return False
    return bool(getattr(sys.stderr, "isatty", lambda: False)())


def run_dashboard_server(
    directory: Path,
    port: int = 8765,
    host: str = "127.0.0.1",
    open_browser: bool = True,
    block: bool = True,
    entry_page: str = "report.html",
    repo_path: str | Path | None = None,
    show_qr: bool = True,
) -> tuple[http.server.ThreadingHTTPServer, int]:
    """Run local HTTP server and optionally open the user's default browser."""
    server, actual_port = create_dashboard_server(
        directory,
        preferred_port=port,
        host=host,
        entry_page=entry_page,
        repo_path=repo_path,
    )
    server.block = block
    route = _entry_page_to_route(entry_page)
    display_host = "127.0.0.1" if host in ("0.0.0.0", "127.0.0.1", "::") else host
    browser_url = (
        f"http://{display_host}:{actual_port}/{route}"
        if route
        else f"http://{display_host}:{actual_port}/"
    )

    sys.stderr.write(f"  ✓ Local dashboard server ready at {browser_url}\n")
    lan_url: str | None = None
    if host in ("0.0.0.0", "::"):
        lan_ip = _detect_lan_ip()
        if lan_ip:
            lan_url = (
                f"http://{lan_ip}:{actual_port}/{route}"
                if route
                else f"http://{lan_ip}:{actual_port}/"
            )
            sys.stderr.write(f"  ✓ Network (LAN): {lan_url} (read-only on LAN)\n")
        else:
            sys.stderr.write(
                f"  ✓ Network (LAN): listening on {host}:{actual_port} (read-only on LAN)\n"
            )
    elif _is_loopback_client(host):
        sys.stderr.write("    Network: pass --lan (or --host 0.0.0.0) to share on local network\n")
    else:
        lan_url = browser_url
        sys.stderr.write(f"  ✓ Network (LAN): {lan_url} (read-only on LAN)\n")

    if _should_render_qr(host, lan_url, show_qr):
        assert lan_url is not None
        qr_block = render_terminal_qr(lan_url)
        if qr_block:
            sys.stderr.write("    Scan to open on phone/tablet (read-only LAN view):\n")
            sys.stderr.write(f"{qr_block}\n")

    sys.stderr.flush()
    log_event(
        _logger,
        logging.INFO,
        "dashboard_server_started",
        f"Local dashboard server started at {browser_url}",
        data={
            "host": host,
            "port": actual_port,
            "entry_page": entry_page,
            "url": browser_url,
            "block": block,
            "lan_enabled": host not in ("127.0.0.1", "localhost", "::1"),
        },
    )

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
        except Exception:
            log_event(
                _logger,
                logging.ERROR,
                "dashboard_server_error",
                "Dashboard HTTP server failed unexpectedly",
                exc_info=True,
            )
            raise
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
