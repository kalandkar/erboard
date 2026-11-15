from __future__ import annotations

import http.server
import json
import re
import socketserver
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Reply:
    """Configurable response payload returned by FakeLLMServer."""

    status: int = 200
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0.0

    @classmethod
    def completion(
        cls,
        content: str | dict[str, Any],
        prompt_tokens: int = 120,
        completion_tokens: int = 45,
        model: str = "fake-model",
        headers: dict[str, str] | None = None,
        delay: float = 0.0,
    ) -> Reply:
        """Create a valid OpenAI-compatible chat completion response."""
        content_str = content if isinstance(content, str) else json.dumps(content)
        total_tokens = prompt_tokens + completion_tokens
        body = {
            "id": f"chatcmpl-fake-{int(time.time() * 1000)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": content_str,
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
        }
        resp_headers = {"content-type": "application/json"}
        if headers:
            resp_headers.update(headers)
        return cls(status=200, body=body, headers=resp_headers, delay=delay)

    @classmethod
    def error(
        cls,
        status: int = 500,
        message: str = "Internal server error",
        error_type: str = "server_error",
        code: str | None = None,
        headers: dict[str, str] | None = None,
        delay: float = 0.0,
    ) -> Reply:
        """Create an OpenAI-compatible error response."""
        err_obj: dict[str, Any] = {
            "message": message,
            "type": error_type,
            "param": None,
            "code": code or str(status),
        }
        body = {"error": err_obj}
        resp_headers = {"content-type": "application/json"}
        if headers:
            resp_headers.update(headers)
        return cls(status=status, body=body, headers=resp_headers, delay=delay)


@dataclass
class RecordedRequest:
    """Structured record of an HTTP request received by FakeLLMServer."""

    path: str
    headers: dict[str, str]
    json_body: dict[str, Any]
    detected_role: str
    schema_name: str | None
    system_prompt: str
    user_prompt: str
    timestamp: float = field(default_factory=time.monotonic)

    def evidence_by_path(self) -> dict[str, str]:
        """Extract mapping from file path (full and basename) to evidence ID from prompt."""
        mapping: dict[str, str] = {}
        pattern = re.compile(
            r"Evidence ID:\s*(ev-[0-9a-fA-F]+)\s*\n\s*Path:\s*([^\n\r]+)",
            re.MULTILINE,
        )
        for match in pattern.finditer(self.user_prompt):
            ev_id = match.group(1).strip()
            raw_path = match.group(2).strip().replace("\\", "/")
            mapping[raw_path] = ev_id
            basename = raw_path.split("/")[-1]
            mapping[basename] = ev_id
        return mapping


def detect_role(system_prompt: str, user_prompt: str, schema_name: str | None = None) -> str:
    """Detect agent role from system/user prompt or schema name."""
    s_clean = system_prompt.strip()
    s_first_line = s_clean.splitlines()[0].lower() if s_clean else ""

    if "repository analyst" in s_first_line:
        return "repository analyst"
    if "review synthesis" in s_first_line or "synthesis" in s_first_line:
        return "review synthesis"
    if "hiring signal" in s_first_line:
        return "hiring signals"

    m = re.search(r"you are (?:the )?([a-z0-9 -]+?)(?: review)? agent", s_first_line)
    if m:
        return m.group(1).strip().lower().replace("_", "-")

    if schema_name:
        sc_low = schema_name.lower()
        if "analyst" in sc_low:
            return "repository analyst"
        if "synthesis" in sc_low:
            return "review synthesis"
        if "hiring" in sc_low:
            return "hiring signals"

    u_low = user_prompt.lower()
    if "specialist findings to consolidate" in u_low:
        return "review synthesis"
    if "repository intelligence" in u_low:
        return "repository analyst"

    return "unknown"


def default_repository_analyst_payload() -> dict[str, Any]:
    """Default clean payload for repository-analyst agent."""
    return {
        "summary": "Repository analysis completed successfully.",
        "primary_language": "Python",
        "languages": ["Python"],
        "frameworks": ["FastAPI"],
        "package_managers": ["pip", "uv"],
        "components": [
            {
                "name": "core",
                "responsibility": "Core business logic",
                "evidence": "src/core",
            }
        ],
        "interactions": [],
        "architectural_patterns": [],
        "strengths": ["Clear repository layout"],
        "risks_to_investigate": [],
        "unknowns": [],
        "confidence": 0.95,
    }


def parse_source_findings_from_prompt(user_prompt: str) -> list[dict[str, Any]]:
    """Parse specialist finding blocks from synthesis user prompt."""
    findings: list[dict[str, Any]] = []
    blocks = re.split(r"\n---\s*\n?", user_prompt)
    for block in blocks:
        if not block.strip() or "Finding ID:" not in block:
            continue
        finding_id_m = re.search(r"Finding ID:\s*([^\n\r]+)", block)
        title_m = re.search(r"Title:\s*([^\n\r]+)", block)
        cat_m = re.search(r"Category:\s*([^\n\r]+)", block)
        sev_m = re.search(r"Severity:\s*([^\n\r]+)", block)
        conf_m = re.search(r"Confidence:\s*([0-9.]+)", block)
        sum_m = re.search(r"Summary:\s*([^\n\r]+)", block)
        imp_m = re.search(r"Impact:\s*([^\n\r]+)", block)
        rec_m = re.search(r"Recommendation:\s*([^\n\r]+)", block)
        ev_m = re.search(r"Evidence IDs:\s*([^\n\r]+)", block)

        if not (finding_id_m and title_m):
            continue

        fid = finding_id_m.group(1).strip()
        title = title_m.group(1).strip()
        category = cat_m.group(1).strip().lower() if cat_m else "general"
        severity = sev_m.group(1).strip().lower() if sev_m else "medium"
        confidence = float(conf_m.group(1).strip()) if conf_m else 0.85
        summary = sum_m.group(1).strip() if sum_m else title
        impact = imp_m.group(1).strip() if imp_m else "Potential system impact."
        recommendation = (
            rec_m.group(1).strip() if rec_m else "Review and apply recommended safeguards."
        )
        evidence_ids = (
            [e.strip() for e in ev_m.group(1).split(",") if e.strip()] if ev_m else ["ev-general"]
        )

        findings.append(
            {
                "finding_ids": [fid],
                "title": title,
                "summary": summary,
                "impact": impact,
                "recommendation": recommendation,
                "category": category,
                "severity": severity,
                "confidence": confidence,
                "evidence_ids": evidence_ids,
            }
        )
    return findings


def default_synthesis_payload(user_prompt: str) -> dict[str, Any]:
    """Build a valid synthesized ReviewSynthesis response echoing source findings."""
    synthesized_findings = parse_source_findings_from_prompt(user_prompt)
    themes = []
    if synthesized_findings:
        all_ids = [fid for sf in synthesized_findings for fid in sf["finding_ids"]]
        themes.append(
            {
                "title": "Consolidated Issues",
                "summary": "Key defects identified by review specialists.",
                "finding_ids": all_ids,
            }
        )

    return {
        "findings": synthesized_findings,
        "themes": themes,
        "executive_summary": (
            "Review synthesis completed. "
            f"{len(synthesized_findings)} actionable finding(s) verified."
        ),
    }


def finding_payload(
    *,
    category: str = "security",
    severity: str = "critical",
    title: str = "Sample Finding",
    description: str = "Detailed description of the finding.",
    impact: str = "High risk of security compromise.",
    recommendation: str = "Apply corrective measures.",
    confidence: float = 0.95,
    evidence_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Helper factory for building valid Finding dicts."""
    return {
        "category": category,
        "severity": severity,
        "title": title,
        "description": description,
        "impact": impact,
        "recommendation": recommendation,
        "confidence": confidence,
        "evidence_ids": evidence_ids or ["ev-default"],
    }


class FakeLLMHandler(http.server.BaseHTTPRequestHandler):
    """HTTP request handler for FakeLLMServer."""

    server: FakeLLMServer  # type hint

    def log_message(self, format: str, *args: Any) -> None:
        """Silence standard request logging."""
        pass

    def handle_one_request(self) -> None:
        """Tolerate client broken pipes or connection resets cleanly."""
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        """Handle GET requests (e.g. /v1/models)."""
        if self.path in ("/v1/models", "/models"):
            body = {
                "object": "list",
                "data": [
                    {"id": "fake-model", "object": "model"},
                    {"id": "gpt-4o", "object": "model"},
                    {"id": "gemini-2.5-pro", "object": "model"},
                ],
            }
            payload = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        self.send_error(404, "Endpoint not found")

    def do_POST(self) -> None:
        """Handle POST requests (e.g. /v1/chat/completions)."""
        if self.path not in ("/v1/chat/completions", "/chat/completions"):
            self.send_error(404, "Endpoint not found")
            return

        content_len = int(self.headers.get("content-length", 0))
        raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"

        try:
            json_body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            json_body = {}

        # Lower-case headers for uniform matching
        headers_dict = {k.lower(): v for k, v in self.headers.items()}

        messages = json_body.get("messages", [])
        system_prompt = ""
        user_prompt = ""
        for m in messages:
            role = m.get("role")
            cnt = m.get("content", "")
            if role == "system":
                system_prompt = cnt
            elif role == "user":
                user_prompt = cnt

        schema_name = None
        resp_fmt = json_body.get("response_format")
        if isinstance(resp_fmt, dict):
            js = resp_fmt.get("json_schema")
            if isinstance(js, dict):
                schema_name = js.get("name")

        detected_role = detect_role(system_prompt, user_prompt, schema_name)

        recorded = RecordedRequest(
            path=self.path,
            headers=headers_dict,
            json_body=json_body,
            detected_role=detected_role,
            schema_name=schema_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )

        reply = self.server.record_and_dispatch(recorded)

        if reply.delay > 0:
            threading.Event().wait(reply.delay)

        status = reply.status
        if isinstance(reply.body, (dict, list)):
            body_bytes = json.dumps(reply.body).encode("utf-8")
        elif isinstance(reply.body, str):
            body_bytes = reply.body.encode("utf-8")
        elif isinstance(reply.body, bytes):
            body_bytes = reply.body
        else:
            body_bytes = b""

        self.send_response(status)
        for h_key, h_val in reply.headers.items():
            self.send_header(h_key, h_val)
        if "content-length" not in [k.lower() for k in reply.headers.keys()]:
            self.send_header("content-length", str(len(body_bytes)))
        self.end_headers()

        try:
            self.wfile.write(body_bytes)
        except (BrokenPipeError, ConnectionResetError):
            pass


class FakeLLMServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """Scriptable loopback OpenAI-compatible test server."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        super().__init__((host, port), FakeLLMHandler)
        self.requests_lock = threading.Lock()
        self.recorded_requests: list[RecordedRequest] = []
        self.overrides: list[Callable[[RecordedRequest], Reply | None]] = []
        self.findings_by_role: dict[str, Callable[[RecordedRequest], list[dict[str, Any]]]] = {}
        self.synthesis_fails: bool = False
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        """Return base URL for configuring OpenAI / Ollama clients."""
        host, port = self.server_address
        return f"http://{host}:{port}"

    def start(self) -> FakeLLMServer:
        """Start server in background thread."""
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Shutdown and release resources cleanly."""
        self.shutdown()
        self.server_close()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def record_and_dispatch(self, req: RecordedRequest) -> Reply:
        """Record incoming request and compute response."""
        with self.requests_lock:
            self.recorded_requests.append(req)

        # 1. Check user overrides
        for override in list(self.overrides):
            try:
                rep = override(req)
                if rep is not None:
                    return rep
            except Exception as exc:
                return Reply.error(500, f"Override error: {exc}")

        # 2. Synthesis failure switch
        if self.synthesis_fails and req.detected_role in ("review synthesis", "synthesis"):
            return Reply.error(500, "Synthesis service failed")

        # 3. Default behavior based on detected role
        role = req.detected_role

        if role == "repository analyst":
            payload = default_repository_analyst_payload()
            return Reply.completion(payload)

        if role in ("review synthesis", "synthesis"):
            payload = default_synthesis_payload(req.user_prompt)
            return Reply.completion(payload)

        if role in ("hiring signals", "hiring-signals"):
            ev_map = req.evidence_by_path()
            first_ev = next(iter(ev_map.values()), "ev-hiring-1")
            findings = [
                finding_payload(
                    category="hiring_signals",
                    severity="high",
                    title="[DEMONSTRATED] Layered Architecture & Modular Design",
                    description="Repository shows clean modular component boundaries.",
                    impact="Maintains high system comprehensibility and test isolation.",
                    recommendation="Continue maintaining strict separation of concerns.",
                    confidence=0.92,
                    evidence_ids=[first_ev],
                )
            ]
            agent_res = {
                "agent_name": "hiring-signals",
                "summary": "Demonstrated modular architecture craft signal.",
                "score": 4.5,
                "findings": findings,
                "strengths": ["Clean separation of concerns"],
                "limitations": [],
                "data": {},
            }
            return Reply.completion(agent_res)

        # Specialist agents
        if role in self.findings_by_role:
            findings = self.findings_by_role[role](req)
        else:
            findings = []

        agent_res = {
            "agent_name": role,
            "summary": f"{role.capitalize()} review completed ({len(findings)} findings).",
            "score": 5.0 if not findings else 3.0,
            "findings": findings,
            "strengths": ["No major flaws noted" if not findings else "Partial coverage"],
            "limitations": [],
            "data": {},
        }
        return Reply.completion(agent_res)

    def requests_for(self, role: str) -> list[RecordedRequest]:
        """Return recorded requests matching role."""
        with self.requests_lock:
            norm = role.strip().lower().replace("_", "-")
            return [r for r in self.recorded_requests if r.detected_role == norm]

    def roles_called(self) -> list[str]:
        """Return distinct detected roles called in order of first request."""
        with self.requests_lock:
            seen: set[str] = set()
            res: list[str] = []
            for r in self.recorded_requests:
                if r.detected_role not in seen:
                    seen.add(r.detected_role)
                    res.append(r.detected_role)
            return res

    def clear(self) -> None:
        """Clear recorded requests and reset overrides."""
        with self.requests_lock:
            self.recorded_requests.clear()
            self.overrides.clear()
            self.findings_by_role.clear()
            self.synthesis_fails = False


def plant_findings(server: FakeLLMServer) -> None:
    """Configure server to report all planted issues for the planted-issues fixture."""

    def security_findings(req: RecordedRequest) -> list[dict[str, Any]]:
        ev = req.evidence_by_path()
        findings: list[dict[str, Any]] = []

        db_ev = ev.get("database.py") or ev.get("src/planted_service/database.py")
        if db_ev:
            findings.append(
                finding_payload(
                    category="security",
                    severity="critical",
                    title="SQL Injection in database.py",
                    description=(
                        "User input is concatenated directly into SQL query string without "
                        "parameterization in database.py."
                    ),
                    impact="Remote attacker can read, modify, or delete database contents.",
                    recommendation="Refactor queries to use parameterized cursor.execute() calls.",
                    confidence=0.95,
                    evidence_ids=[db_ev],
                )
            )

        parser_ev = ev.get("parser.py") or ev.get("src/planted_service/parser.py")
        if parser_ev:
            findings.append(
                finding_payload(
                    category="security",
                    severity="critical",
                    title="Insecure Deserialization via pickle.loads",
                    description=(
                        "Untrusted input is deserialized using pickle.loads without validation."
                    ),
                    impact="Allows arbitrary remote code execution on the server.",
                    recommendation=(
                        "Replace pickle with safe formats such as JSON or Protocol Buffers."
                    ),
                    confidence=0.95,
                    evidence_ids=[parser_ev],
                )
            )
        return findings

    def reliability_findings(req: RecordedRequest) -> list[dict[str, Any]]:
        ev = req.evidence_by_path()
        findings: list[dict[str, Any]] = []

        client_ev = ev.get("client.py") or ev.get("src/planted_service/client.py")
        if client_ev:
            findings.append(
                finding_payload(
                    category="reliability",
                    severity="high",
                    title="Missing HTTP request timeout in client.py",
                    description="Outbound HTTP calls do not specify an explicit request timeout.",
                    impact="Requests may hang indefinitely, exhausting thread pool connections.",
                    recommendation="Set explicit timeout=10.0 on all HTTP client calls.",
                    confidence=0.90,
                    evidence_ids=[client_ev],
                )
            )

        worker_ev = ev.get("worker.py") or ev.get("src/planted_service/worker.py")
        if worker_ev:
            findings.append(
                finding_payload(
                    category="reliability",
                    severity="medium",
                    title="Broad exception handling in worker.py",
                    description=(
                        "Broad 'except Exception: pass' swallows critical errors silently."
                    ),
                    impact="Hides failures and makes operational debugging impossible.",
                    recommendation="Catch specific exceptions and log or re-raise errors.",
                    confidence=0.85,
                    evidence_ids=[worker_ev],
                )
            )
        return findings

    def dependency_findings(req: RecordedRequest) -> list[dict[str, Any]]:
        ev = req.evidence_by_path()
        findings: list[dict[str, Any]] = []

        proj_ev = ev.get("pyproject.toml")
        if proj_ev:
            findings.append(
                finding_payload(
                    category="dependency-security",
                    severity="medium",
                    title="Unpinned dependencies or missing lockfile",
                    description=(
                        "Dependencies in pyproject.toml lack upper version bounds and no lockfile "
                        "is tracked."
                    ),
                    impact="Builds are non-reproducible and vulnerable to supply chain drift.",
                    recommendation="Add dependency version constraints and commit a lockfile.",
                    confidence=0.85,
                    evidence_ids=[proj_ev],
                )
            )
        return findings

    server.findings_by_role["security"] = security_findings
    server.findings_by_role["reliability"] = reliability_findings
    server.findings_by_role["dependency-security"] = dependency_findings
