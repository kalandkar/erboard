from __future__ import annotations

import contextvars
import ctypes
import hashlib
import json
import logging
import os
import platform
import re
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from erboard.repository.secret_redactor import redact_secrets

DEFAULT_SOFT_FILE_CAP_BYTES = 20 * 1024 * 1024  # 20 MB
DEFAULT_HARD_FILE_CAP_BYTES = 22 * 1024 * 1024  # 22 MB
DEFAULT_GLOBAL_MAX_TOTAL_BYTES = 100 * 1024 * 1024  # 100 MB
DEFAULT_MAX_FILES_PER_PROJECT = 30

_MAX_STRING_LEN = 2000
_MAX_TRACEBACK_LEN = 8000

_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "OFF"})
_LEVEL_NAME_TO_INT: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

LIVE_MARKER_RE = re.compile(
    r"^(?P<project_dir>.+)--(?P<log_stem>erboard_(?P<timestamp>\d{8}_\d{6})_"
    r"(?P<command>[a-z0-9_-]+)_(?P<run_id>[0-9a-f]{6}))\.pid(?P<pid>\d+)$"
)
_LOG_FILENAME_RE = re.compile(
    r"^erboard_(?P<timestamp>\d{8}_\d{6})_(?P<command>[a-z0-9_-]+)_(?P<run_id>[0-9a-f]{6})\.jsonl$"
)

# Captured at import time so pytest tests that do NOT sandbox HOME/ERB_HOME skip writing
# to the developer's real ~/.erboard/logs directory.
_INITIAL_HOME_DIR: Path | None = None
try:
    _INITIAL_HOME_DIR = Path.home()
except Exception:
    _INITIAL_HOME_DIR = None

_ctx_run_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "erb_log_run_id", default=None
)
_ctx_command: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "erb_log_command", default=None
)
_ctx_agent: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "erb_log_agent", default=None
)
_ctx_provider: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "erb_log_provider", default=None
)
_ctx_model: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "erb_log_model", default=None
)
_ctx_session: contextvars.ContextVar[LogSession | None] = contextvars.ContextVar(
    "erb_log_session", default=None
)
_ctx_debug: contextvars.ContextVar[bool] = contextvars.ContextVar("erb_debug", default=False)


def is_cli_debug_enabled() -> bool:
    """Return True if the active logging session was started with CLI `--debug`."""
    return bool(_ctx_debug.get())


_UNSET = object()


@dataclass(frozen=True)
class LiveMarkerInfo:
    """Parsed metadata from a 0-byte `_live/*.pid<PID>` marker filename."""

    project_dir: str
    log_stem: str
    timestamp: str
    command: str
    run_id: str
    pid: int
    filename: str = ""


@dataclass
class LogSession:
    """Active diagnostic logging session metadata and exit state."""

    run_id: str
    command: str
    log_path: Path | None
    live_marker_path: Path | None
    log_level: str
    exit_code: int = 0
    status: str = "completed"
    _status_explicit: bool = False
    _logged_exception_ids: set[int] = field(default_factory=set, init=False, repr=False)
    _logged_exceptions_keepalive: list[BaseException] = field(
        default_factory=list, init=False, repr=False
    )
    _exc_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def set_exit_status(self, exit_code: int, status: str) -> None:
        """Record the final exit code and status for the run_end event."""
        self.exit_code = int(exit_code)
        self.status = str(status)
        self._status_explicit = True

    def mark_exception_logged(self, exc: BaseException) -> None:
        """Record that `exc` has already been written to this session's log."""
        with self._exc_lock:
            exc_id = id(exc)
            if exc_id not in self._logged_exception_ids:
                self._logged_exception_ids.add(exc_id)
                self._logged_exceptions_keepalive.append(exc)

    def is_exception_logged(self, exc: BaseException) -> bool:
        """Return True if `exc` was already logged during this session."""
        with self._exc_lock:
            return id(exc) in self._logged_exception_ids


def get_logs_root(logs_root: Path | None = None) -> Path:
    """Return the root ERBoard logs directory (`<erb_home>/logs`)."""
    if logs_root is not None:
        return Path(logs_root)
    from erboard.llm.settings import get_erb_home

    return get_erb_home() / "logs"


def resolve_project_log_dir_name(repo_path: Path | str | None) -> str:
    """Resolve the deterministic project log subdirectory name or `_global`."""
    if repo_path is None:
        return "_global"
    from erboard.reporting.html_dashboard import sanitize_project_name

    abs_path = Path(repo_path).resolve()
    slug = sanitize_project_name(abs_path.name)
    short_hash = hashlib.sha256(str(abs_path).encode("utf-8")).hexdigest()[:6]
    return f"{slug}-{short_hash}"


def resolve_project_log_dir(
    repo_path: Path | str | None,
    *,
    logs_root: Path | None = None,
) -> Path:
    """Resolve the full path to a project's log directory under `<logs_root>`."""
    return get_logs_root(logs_root) / resolve_project_log_dir_name(repo_path)


def _sanitize_command(command: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", (command or "").strip().lower()).strip("_")
    return cleaned or "run"


def _resolve_configured_log_level() -> str:
    raw = os.environ.get("ERB_LOG_LEVEL", "INFO").strip().upper()
    if raw in _VALID_LOG_LEVELS:
        return raw
    return "INFO"


def _resolve_max_files_per_project() -> int:
    raw = os.environ.get("ERB_LOG_MAX_FILES")
    if raw is None or not raw.strip():
        return DEFAULT_MAX_FILES_PER_PROJECT
    try:
        parsed = int(raw.strip())
    except ValueError:
        return DEFAULT_MAX_FILES_PER_PROJECT
    return max(1, min(1000, parsed))


def scrub_home_path(text: str) -> str:
    """Replace the active user's home directory path with `~`."""
    if not text:
        return text
    try:
        home_str = str(Path.home()).rstrip("/\\")
    except Exception:
        return text
    if len(home_str) <= 1:
        return text
    result = text.replace(home_str, "~")
    home_fwd = home_str.replace("\\", "/")
    if home_fwd != home_str and len(home_fwd) > 1:
        result = result.replace(home_fwd, "~")
    return result


def scrub_text(text: str, *, max_len: int = _MAX_STRING_LEN) -> str:
    """Redact secrets, scrub home directory paths, and cap string length."""
    if not text:
        return text
    redacted = redact_secrets(text).text
    scrubbed = scrub_home_path(redacted)
    if max_len > 0 and len(scrubbed) > max_len:
        return scrubbed[:max_len] + "... [truncated]"
    return scrubbed


def _scrub_value(value: Any, *, max_len: int = _MAX_STRING_LEN) -> Any:
    """Recursively scrub strings inside structured log payloads."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return scrub_text(value, max_len=max_len)
    if isinstance(value, Path):
        return scrub_text(str(value), max_len=max_len)
    if isinstance(value, dict):
        return {
            scrub_text(str(k), max_len=200): _scrub_value(v, max_len=max_len)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_scrub_value(item, max_len=max_len) for item in value]
    return scrub_text(str(value), max_len=max_len)


def parse_live_marker(filename: str) -> LiveMarkerInfo | None:
    """Parse a `_live/` marker filename into a `LiveMarkerInfo`, or None if invalid."""
    if not filename or "/" in filename or "\\" in filename:
        return None
    match = LIVE_MARKER_RE.match(filename)
    if not match:
        return None
    try:
        pid = int(match.group("pid"))
    except ValueError:
        return None
    return LiveMarkerInfo(
        project_dir=match.group("project_dir"),
        log_stem=match.group("log_stem"),
        timestamp=match.group("timestamp"),
        command=match.group("command"),
        run_id=match.group("run_id"),
        pid=pid,
        filename=filename,
    )


def is_pid_alive(pid: int) -> bool:
    """Cross-platform check for whether a process with `pid` is currently alive."""
    if pid <= 0:
        return False

    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            return True
        except (ProcessLookupError, OSError):
            return False

    # Windows: NEVER call os.kill(pid, 0). Query kernel32 directly via ctypes.
    process_query_limited_information = 0x1000
    error_access_denied = 5
    still_active = 259

    kernel32 = getattr(ctypes, "windll", None)
    if kernel32 is None:
        return False
    kernel32 = kernel32.kernel32
    handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
    if not handle:
        get_last_error = getattr(ctypes, "get_last_error", None)
        last_err = get_last_error() if callable(get_last_error) else 0
        return last_err == error_access_denied
    try:
        exit_code = ctypes.c_ulong(0)
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        return bool(ok and exit_code.value == still_active)
    finally:
        kernel32.CloseHandle(handle)


def _last_line_is_run_end(log_path: Path) -> bool:
    """Return True if the last non-empty JSONL line of `log_path` has event == 'run_end'."""
    try:
        size = log_path.stat().st_size
        if size == 0:
            return False
        read_start = max(0, size - 8192)
        with log_path.open("rb") as fh:
            if read_start > 0:
                fh.seek(read_start)
            tail = fh.read().decode("utf-8", errors="replace")
        lines = [line.strip() for line in tail.splitlines() if line.strip()]
        if not lines:
            return False
        last_record = json.loads(lines[-1])
        return isinstance(last_record, dict) and last_record.get("event") == "run_end"
    except Exception:
        return False


def cleanup_stale_live_markers(logs_root: Path) -> int:
    """Remove stale `_live/` PID markers and return the number unlinked."""
    live_dir = Path(logs_root) / "_live"
    if not live_dir.is_dir():
        return 0

    removed = 0
    try:
        entries = list(live_dir.iterdir())
    except OSError:
        return 0

    for entry in entries:
        info = parse_live_marker(entry.name)
        is_stale = False
        if info is None:
            is_stale = True
        elif not is_pid_alive(info.pid):
            is_stale = True
        else:
            target_log = Path(logs_root) / info.project_dir / f"{info.log_stem}.jsonl"
            if not target_log.is_file() or _last_line_is_run_end(target_log):
                is_stale = True

        if is_stale:
            try:
                entry.unlink()
                removed += 1
            except OSError:
                pass

    return removed


def _extract_log_sort_key(path: Path) -> tuple[str, int, str]:
    """Extract chronological sort key `(YYYYMMDD_HHMMSS, mtime_ns, filename)` from a log path."""
    match = _LOG_FILENAME_RE.match(path.name)
    ts = match.group("timestamp") if match else "00000000_000000"
    try:
        mtime_ns = path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    return (ts, mtime_ns, path.name)


def prune_logs(
    logs_root: Path,
    project_dir_name: str,
    *,
    current_log_path: Path | None = None,
    max_files_per_project: int | None = None,
    max_total_bytes: int = DEFAULT_GLOBAL_MAX_TOTAL_BYTES,
) -> int:
    """Enforce per-project count cap and global size cap while protecting active live logs."""
    root = Path(logs_root)
    if not root.is_dir():
        return 0

    cleanup_stale_live_markers(root)

    protected: set[Path] = set()
    if current_log_path is not None:
        protected.add(current_log_path.resolve())

    live_dir = root / "_live"
    if live_dir.is_dir():
        try:
            for marker in live_dir.iterdir():
                info = parse_live_marker(marker.name)
                if info is not None:
                    protected.add((root / info.project_dir / f"{info.log_stem}.jsonl").resolve())
        except OSError:
            pass

    max_files = (
        max(1, min(1000, max_files_per_project))
        if max_files_per_project is not None
        else _resolve_max_files_per_project()
    )

    deleted_count = 0

    # Pass 1: Per-project count cap
    project_dir = root / project_dir_name
    if project_dir.is_dir():
        try:
            closed_files = sorted(
                (
                    p
                    for p in project_dir.glob("erboard_*.jsonl")
                    if p.is_file() and not p.is_symlink() and p.resolve() not in protected
                ),
                key=_extract_log_sort_key,
            )
        except OSError:
            closed_files = []

        reserved_slot = 1 if current_log_path is not None else 0
        while len(closed_files) + reserved_slot > max_files and closed_files:
            oldest = closed_files.pop(0)
            try:
                oldest.unlink()
                deleted_count += 1
            except OSError:
                pass

    # Pass 2: Global total size cap across all project directories (sorted by filename timestamp)
    all_files: list[Path] = []
    try:
        for subdir in root.iterdir():
            if not subdir.is_dir() or subdir.is_symlink() or subdir.name == "_live":
                continue
            for p in subdir.glob("erboard_*.jsonl"):
                if p.is_file() and not p.is_symlink():
                    all_files.append(p)
    except OSError:
        return deleted_count

    total_bytes = 0
    file_sizes: dict[Path, int] = {}
    for p in all_files:
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        file_sizes[p] = size
        total_bytes += size

    if total_bytes > max_total_bytes:
        candidates = sorted(
            (p for p in all_files if p.resolve() not in protected),
            key=_extract_log_sort_key,
        )
        while total_bytes > max_total_bytes and candidates:
            oldest = candidates.pop(0)
            size = file_sizes.get(oldest, 0)
            try:
                oldest.unlink()
                deleted_count += 1
                total_bytes -= size
            except OSError:
                pass

        # Clean up empty project directories (excluding _live and active project_dir)
        try:
            for subdir in root.iterdir():
                if (
                    subdir.is_dir()
                    and not subdir.is_symlink()
                    and subdir.name not in ("_live", project_dir_name)
                ):
                    try:
                        if not any(subdir.iterdir()):
                            subdir.rmdir()
                    except OSError:
                        pass
        except OSError:
            pass

    return deleted_count


class JsonlFormatter(logging.Formatter):
    """Formats log records as single-line, secret-redacted compact JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload = self.build_payload(record)
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)

    def build_payload(self, record: logging.LogRecord) -> dict[str, Any]:
        ts_dt = datetime.fromtimestamp(record.created, tz=UTC)
        ts = ts_dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(record.msecs):03d}Z"

        run_id = getattr(record, "erb_run_id", None) or _ctx_run_id.get()
        command = getattr(record, "erb_command", None) or _ctx_command.get()
        event = getattr(record, "erb_event", None)
        agent = getattr(record, "erb_agent", None) or _ctx_agent.get()
        provider = getattr(record, "erb_provider", None) or _ctx_provider.get()
        model = getattr(record, "erb_model", None) or _ctx_model.get()
        raw_data = getattr(record, "erb_data", None)

        payload: dict[str, Any] = {
            "ts": ts,
            "level": record.levelname,
        }
        if run_id:
            payload["run_id"] = run_id
        if command:
            payload["command"] = command
        payload["logger"] = record.name
        if event:
            payload["event"] = str(event)
        if agent:
            payload["agent"] = str(agent)
        if provider:
            payload["provider"] = str(provider)
        if model:
            payload["model"] = str(model)

        payload["msg"] = scrub_text(record.getMessage(), max_len=_MAX_STRING_LEN)

        if isinstance(raw_data, dict) and raw_data:
            scrubbed_data = _scrub_value(raw_data, max_len=_MAX_STRING_LEN)
            if scrubbed_data:
                payload["data"] = scrubbed_data

        if record.exc_info and record.exc_info[0] is not None:
            exc_type = record.exc_info[0].__name__
            exc_val = record.exc_info[1]
            exc_msg = scrub_text(
                str(exc_val) if exc_val is not None else "",
                max_len=_MAX_STRING_LEN,
            )
            tb_str = "".join(traceback.format_exception(*record.exc_info))
            exc_tb = scrub_text(tb_str, max_len=_MAX_TRACEBACK_LEN)
            payload["exc"] = {
                "type": exc_type,
                "message": exc_msg,
                "traceback": exc_tb,
            }

        return payload


def _open_secure_append(path: Path) -> Any:
    """Open `path` for line-buffered UTF-8 append, enforcing 0o600 on POSIX."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    if sys.platform != "win32":
        fd = os.open(path, flags, 0o600)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    else:
        fd = os.open(path, flags)
    return os.fdopen(fd, "a", encoding="utf-8", buffering=1)


class JsonlRunFileHandler(logging.Handler):
    """Flush-per-line JSONL file handler with soft and hard byte caps."""

    def __init__(
        self,
        log_path: Path,
        *,
        soft_cap_bytes: int = DEFAULT_SOFT_FILE_CAP_BYTES,
        hard_cap_bytes: int = DEFAULT_HARD_FILE_CAP_BYTES,
        session: LogSession | None = None,
    ) -> None:
        super().__init__(level=logging.DEBUG)
        self.log_path = Path(log_path)
        self.soft_cap_bytes = max(0, int(soft_cap_bytes))
        self.hard_cap_bytes = max(self.soft_cap_bytes, int(hard_cap_bytes))
        self._session = session
        self.setFormatter(JsonlFormatter())
        self._stream = _open_secure_append(self.log_path)
        try:
            self.bytes_written = self.log_path.stat().st_size
        except OSError:
            self.bytes_written = 0
        self._soft_cap_triggered = self.bytes_written >= self.soft_cap_bytes

    def _write_line(self, line: str) -> None:
        if self._stream is None:
            return
        text_line = line + "\n"
        encoded_len = len(text_line.encode("utf-8"))
        self._stream.write(text_line)
        self._stream.flush()
        self.bytes_written += encoded_len

    def _emit_soft_cap_notice(self, logger_name: str) -> None:
        notice_record = logging.LogRecord(
            name=logger_name or "erboard.logging",
            level=logging.WARNING,
            pathname=__file__,
            lineno=0,
            msg="Soft log cap reached; suppressing DEBUG/INFO entries for remainder of run.",
            args=(),
            exc_info=None,
        )
        notice_record.erb_event = "log_soft_cap_reached"
        self._write_line(self.format(notice_record))

    def emit(self, record: logging.LogRecord) -> None:
        if self._stream is None:
            return

        event = getattr(record, "erb_event", None)
        is_run_end = event == "run_end"

        try:
            if not is_run_end and self.bytes_written >= self.hard_cap_bytes:
                return

            if not is_run_end and self.bytes_written >= self.soft_cap_bytes:
                if not self._soft_cap_triggered:
                    self._soft_cap_triggered = True
                    self._emit_soft_cap_notice(record.name)
                if record.levelno < logging.WARNING:
                    return

            line = self.format(record)
            self._write_line(line)
            active_session = self._session or _ctx_session.get()
            if (
                active_session is not None
                and record.exc_info
                and len(record.exc_info) >= 2
                and isinstance(record.exc_info[1], BaseException)
            ):
                active_session.mark_exception_logged(record.exc_info[1])

            if (
                not is_run_end
                and not self._soft_cap_triggered
                and self.bytes_written >= self.soft_cap_bytes
                and self.bytes_written < self.hard_cap_bytes
            ):
                self._soft_cap_triggered = True
                self._emit_soft_cap_notice(record.name)
        except OSError:
            pass
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        self.acquire()
        try:
            if self._stream is not None:
                try:
                    self._stream.flush()
                except OSError:
                    pass
                try:
                    self._stream.close()
                except OSError:
                    pass
                self._stream = None
        finally:
            self.release()
            super().close()


def get_logger(name: str) -> logging.Logger:
    """Return a logger under the `erboard` namespace."""
    if name == "erboard" or name.startswith("erboard."):
        return logging.getLogger(name)
    return logging.getLogger(f"erboard.{name}")


def log_event(
    logger: logging.Logger,
    level: int | str,
    event: str,
    msg: str,
    *,
    data: dict[str, Any] | None = None,
    exc_info: bool | tuple[Any, ...] | BaseException = False,
    agent: str | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> None:
    """Emit a structured JSONL event if `logger` is enabled for `level`."""
    if isinstance(level, str):
        level_no = _LEVEL_NAME_TO_INT.get(level.strip().upper(), logging.INFO)
    else:
        level_no = int(level)

    if not logger.isEnabledFor(level_no):
        return

    extra: dict[str, Any] = {"erb_event": event}
    if data is not None:
        extra["erb_data"] = data
    if agent is not None:
        extra["erb_agent"] = agent
    if provider is not None:
        extra["erb_provider"] = provider
    if model is not None:
        extra["erb_model"] = model

    logger.log(level_no, msg, exc_info=exc_info, extra=extra)


def log_review_summary(
    logger: logging.Logger,
    *,
    findings_count: int,
    duration_seconds: float,
    usage: Any = None,
    agents_completed: int,
    agents_failed: int,
    agents_skipped: int,
    provider: str | None = None,
    model: str | None = None,
) -> None:
    """Emit the aggregate `review_summary` event before report rendering."""
    in_raw = getattr(usage, "input_tokens", None) if usage is not None else None
    out_raw = getattr(usage, "output_tokens", None) if usage is not None else None
    tot_raw = getattr(usage, "total_tokens", None) if usage is not None else None
    input_tokens = int(in_raw) if in_raw is not None else 0
    output_tokens = int(out_raw) if out_raw is not None else 0
    total_tokens = int(tot_raw) if tot_raw is not None else (input_tokens + output_tokens)
    log_event(
        logger,
        logging.INFO,
        "review_summary",
        f"Review execution summary: {findings_count} finding(s), "
        f"{total_tokens} total tokens in {duration_seconds:.2f}s",
        data={
            "findings_count": findings_count,
            "duration_seconds": round(float(duration_seconds), 3),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "agents_completed": agents_completed,
            "agents_failed": agents_failed,
            "agents_skipped": agents_skipped,
        },
        provider=provider,
        model=model,
    )


@contextmanager
def log_context(
    *,
    run_id: str | None | object = _UNSET,
    command: str | None | object = _UNSET,
    agent: str | None | object = _UNSET,
    provider: str | None | object = _UNSET,
    model: str | None | object = _UNSET,
) -> Iterator[None]:
    """Bind contextual fields (`agent`, `provider`, `model`, etc.) to log records."""
    tokens: list[tuple[contextvars.ContextVar[str | None], contextvars.Token[str | None]]] = []
    bindings: tuple[tuple[contextvars.ContextVar[str | None], Any], ...] = (
        (_ctx_run_id, run_id),
        (_ctx_command, command),
        (_ctx_agent, agent),
        (_ctx_provider, provider),
        (_ctx_model, model),
    )
    for var, value in bindings:
        if value is not _UNSET:
            tokens.append((var, var.set(str(value) if value is not None else None)))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


def _should_skip_unsandboxed_pytest(
    *,
    logs_root: Path | None,
    explicit_log_file: str,
) -> bool:
    """Avoid polluting the user's real ~/.erboard/logs during unsandboxed pytest runs."""
    if logs_root is not None or explicit_log_file:
        return False
    if "PYTEST_CURRENT_TEST" not in os.environ or "ERB_HOME" in os.environ:
        return False
    try:
        return _INITIAL_HOME_DIR is not None and Path.home() == _INITIAL_HOME_DIR
    except Exception:
        return True


def _get_erboard_version() -> str:
    try:
        from erboard import __version__

        return str(__version__)
    except Exception:
        return "unknown"


@contextmanager
def logging_session(
    command: str,
    *,
    repo_path: Path | str | None = None,
    debug: bool = False,
    argv: list[str] | None = None,
    logs_root: Path | None = None,
    soft_cap_bytes: int = DEFAULT_SOFT_FILE_CAP_BYTES,
    hard_cap_bytes: int = DEFAULT_HARD_FILE_CAP_BYTES,
    max_total_bytes: int = DEFAULT_GLOBAL_MAX_TOTAL_BYTES,
) -> Iterator[LogSession]:
    """Manage a command's diagnostic JSONL log file, `_live/` marker, and lifecycle events."""
    run_id = uuid.uuid4().hex[:6]
    sanitized_cmd = _sanitize_command(command)
    configured_level = _resolve_configured_log_level()
    explicit_log_file = os.environ.get("ERB_LOG_FILE", "").strip()

    if configured_level == "OFF" or _should_skip_unsandboxed_pytest(
        logs_root=logs_root,
        explicit_log_file=explicit_log_file,
    ):
        session = LogSession(
            run_id=run_id,
            command=sanitized_cmd,
            log_path=None,
            live_marker_path=None,
            log_level="OFF" if configured_level == "OFF" else configured_level,
        )
        debug_token = _ctx_debug.set(bool(debug))
        try:
            yield session
        finally:
            _ctx_debug.reset(debug_token)
        return

    active_level_name = "DEBUG" if debug else configured_level
    active_level_no = _LEVEL_NAME_TO_INT.get(active_level_name, logging.INFO)

    log_path: Path | None = None
    live_marker_path: Path | None = None
    handler: JsonlRunFileHandler | None = None
    project_dir_name = resolve_project_log_dir_name(repo_path)

    try:
        if explicit_log_file:
            candidate_path = Path(explicit_log_file).expanduser()
            candidate_path.parent.mkdir(parents=True, exist_ok=True)
            handler = JsonlRunFileHandler(
                candidate_path,
                soft_cap_bytes=soft_cap_bytes,
                hard_cap_bytes=hard_cap_bytes,
            )
            log_path = candidate_path
        else:
            root = get_logs_root(logs_root)
            project_dir = root / project_dir_name
            live_dir = root / "_live"
            project_dir.mkdir(parents=True, exist_ok=True)
            live_dir.mkdir(parents=True, exist_ok=True)

            ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
            log_stem = f"erboard_{ts}_{sanitized_cmd}_{run_id}"
            candidate_path = project_dir / f"{log_stem}.jsonl"

            prune_logs(
                root,
                project_dir_name,
                current_log_path=candidate_path,
                max_total_bytes=max_total_bytes,
            )

            handler = JsonlRunFileHandler(
                candidate_path,
                soft_cap_bytes=soft_cap_bytes,
                hard_cap_bytes=hard_cap_bytes,
            )
            log_path = candidate_path

            marker_candidate = live_dir / f"{project_dir_name}--{log_stem}.pid{os.getpid()}"
            try:
                with marker_candidate.open("wb"):
                    pass
                live_marker_path = marker_candidate
            except OSError:
                live_marker_path = None
    except OSError:
        if handler is not None:
            handler.close()
        session = LogSession(
            run_id=run_id,
            command=sanitized_cmd,
            log_path=None,
            live_marker_path=None,
            log_level=active_level_name,
        )
        yield session
        return

    session = LogSession(
        run_id=run_id,
        command=sanitized_cmd,
        log_path=log_path,
        live_marker_path=live_marker_path,
        log_level=active_level_name,
    )
    handler._session = session

    root_erboard_logger = logging.getLogger("erboard")
    prev_propagate = root_erboard_logger.propagate
    prev_level = root_erboard_logger.level
    root_erboard_logger.propagate = False
    root_erboard_logger.setLevel(active_level_no)
    root_erboard_logger.addHandler(handler)

    session_logger = get_logger("erboard.session")
    started_monotonic = time.monotonic()

    resolved_repo_str: str | None = None
    project_label = "_global"
    if repo_path is not None:
        resolved_repo = Path(repo_path).resolve()
        resolved_repo_str = str(resolved_repo)
        project_label = resolved_repo.name

    prev_excepthook = threading.excepthook

    def _erboard_thread_excepthook(args: threading.ExceptHookArgs) -> None:
        try:
            thread_name = args.thread.name if args.thread is not None else "unknown"
            exc_type_name = args.exc_type.__name__ if args.exc_type is not None else "BaseException"
            exc_val_str = str(args.exc_value) if args.exc_value is not None else ""
            exc_info_arg: tuple[Any, ...] | bool = (
                (args.exc_type, args.exc_value, args.exc_traceback)
                if args.exc_type is not None
                else False
            )
            with log_context(run_id=run_id, command=sanitized_cmd):
                log_event(
                    session_logger,
                    logging.ERROR,
                    "thread_exception",
                    f"Uncaught exception in background thread {thread_name}: "
                    f"{exc_type_name}: {exc_val_str}",
                    data={"thread_name": thread_name},
                    exc_info=exc_info_arg,
                )
        except Exception:
            pass
        prev_excepthook(args)

    session_token = _ctx_session.set(session)
    debug_token = _ctx_debug.set(bool(debug))
    with log_context(run_id=run_id, command=sanitized_cmd):
        log_event(
            session_logger,
            logging.INFO,
            "run_start",
            f"ERBoard {sanitized_cmd} session started",
            data={
                "pid": os.getpid(),
                "project": project_label,
                "project_dir": project_dir_name,
                "repo_path": resolved_repo_str,
                "erboard_version": _get_erboard_version(),
                "python_version": platform.python_version(),
                "os": f"{platform.system()} {platform.release()}",
                "log_level": active_level_name,
                "args": list(argv) if argv is not None else list(sys.argv[1:]),
            },
        )
        threading.excepthook = _erboard_thread_excepthook
        try:
            yield session
        except KeyboardInterrupt:
            session.set_exit_status(130, "cancelled")
            log_event(
                session_logger,
                logging.WARNING,
                "run_cancelled",
                "Session cancelled via KeyboardInterrupt (SIGINT)",
                data={"exit_code": 130},
            )
            raise
        except BaseException as exc:
            exit_attr = getattr(exc, "exit_code", None)
            if exit_attr is not None:
                code = int(exit_attr)
                if not session._status_explicit:
                    if code == 0:
                        session.set_exit_status(0, "completed")
                    elif code == 130:
                        session.set_exit_status(130, "cancelled")
                    else:
                        session.set_exit_status(code, "failed")
            elif isinstance(exc, SystemExit):
                code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
                if not session._status_explicit:
                    if code == 0:
                        session.set_exit_status(0, "completed")
                    elif code == 130:
                        session.set_exit_status(130, "cancelled")
                    else:
                        session.set_exit_status(code, "failed")
            else:
                if not session._status_explicit:
                    session.set_exit_status(1, "failed")
                if not session.is_exception_logged(exc):
                    log_event(
                        session_logger,
                        logging.ERROR,
                        "unhandled_exception",
                        f"Unhandled {exc.__class__.__name__}: {exc}",
                        exc_info=True,
                    )
            raise
        finally:
            threading.excepthook = prev_excepthook
            duration_seconds = round(time.monotonic() - started_monotonic, 4)
            log_event(
                session_logger,
                logging.INFO,
                "run_end",
                f"ERBoard {sanitized_cmd} session finished ({session.status})",
                data={
                    "exit_code": session.exit_code,
                    "duration_seconds": duration_seconds,
                    "status": session.status,
                },
            )
            _ctx_debug.reset(debug_token)
            _ctx_session.reset(session_token)
            root_erboard_logger.removeHandler(handler)
            root_erboard_logger.propagate = prev_propagate
            root_erboard_logger.setLevel(prev_level)
            handler.close()

            if live_marker_path is not None:
                try:
                    live_marker_path.unlink()
                except OSError:
                    pass


def _newest_log_in_dir(directory: Path) -> Path | None:
    if not directory.is_dir():
        return None
    try:
        candidates = [
            p for p in directory.glob("erboard_*.jsonl") if p.is_file() and not p.is_symlink()
        ]
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=_extract_log_sort_key)


def find_latest_log(
    target: str | None = None,
    *,
    logs_root: Path | None = None,
) -> Path | None:
    """Locate the most recent ERBoard `.jsonl` log file globally or for a target."""
    root = get_logs_root(logs_root)
    if not root.is_dir():
        return None

    if target is None or not str(target).strip():
        all_logs: list[Path] = []
        try:
            for subdir in root.iterdir():
                if not subdir.is_dir() or subdir.is_symlink() or subdir.name == "_live":
                    continue
                for p in subdir.glob("erboard_*.jsonl"):
                    if p.is_file() and not p.is_symlink():
                        all_logs.append(p)
        except OSError:
            return None
        if not all_logs:
            return None
        return max(all_logs, key=_extract_log_sort_key)

    cleaned = str(target).strip()
    if cleaned == "_global":
        return _newest_log_in_dir(root / "_global")

    candidate_path = Path(cleaned)
    if candidate_path.exists():
        dir_name = resolve_project_log_dir_name(candidate_path)
        return _newest_log_in_dir(root / dir_name)

    exact_dir = root / cleaned
    if exact_dir.is_dir() and cleaned != "_live":
        return _newest_log_in_dir(exact_dir)

    from erboard.reporting.html_dashboard import sanitize_project_name

    slug = sanitize_project_name(cleaned)
    matches: list[Path] = []
    try:
        for subdir in root.iterdir():
            if not subdir.is_dir() or subdir.is_symlink() or subdir.name in ("_live", "_global"):
                continue
            dir_slug = subdir.name.rsplit("-", 1)[0] if "-" in subdir.name else subdir.name
            if dir_slug in (slug, cleaned):
                if _newest_log_in_dir(subdir) is not None:
                    matches.append(subdir)
    except OSError:
        return None

    if len(matches) == 1:
        return _newest_log_in_dir(matches[0])

    return None
