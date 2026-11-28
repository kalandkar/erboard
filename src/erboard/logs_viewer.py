from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from erboard.logging import (
    cleanup_stale_live_markers,
    find_latest_log,
    get_logs_root,
    is_pid_alive,
    parse_live_marker,
    resolve_project_log_dir_name,
    scrub_home_path,
)
from erboard.reporting.html_dashboard import sanitize_project_name

_LOG_FILENAME_RE = re.compile(
    r"^erboard_(?P<timestamp>\d{8}_\d{6})_(?P<command>[a-z0-9_-]+)_(?P<run_id>[0-9a-f]{6})\.jsonl$"
)

LEVEL_RANK: dict[str, int] = {
    "DEBUG": 10,
    "INFO": 20,
    "WARNING": 30,
    "WARN": 30,
    "ERROR": 40,
    "CRITICAL": 50,
}

_VALID_FILTER_LEVELS: dict[str, str] = {
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARNING": "WARNING",
    "WARN": "WARNING",
    "ERROR": "ERROR",
    "CRITICAL": "CRITICAL",
}


@dataclass(frozen=True)
class LogSessionSummary:
    """Metadata summary for a single ERBoard `.jsonl` diagnostic session."""

    path: Path
    project_dir: str
    project_name: str
    repo_path: str | None
    command: str
    run_id: str
    started_at: str
    status: str
    exit_code: int | None
    duration_seconds: float | None
    size_bytes: int
    is_live: bool
    pid: int | None


@dataclass(frozen=True)
class LogProjectSummary:
    """Aggregated summary for a project log directory under `~/.erboard/logs/`."""

    project_dir: str
    display_name: str
    repo_path: str | None
    session_count: int
    live_count: int
    latest_timestamp: str


@dataclass(frozen=True)
class LiveSessionInfo:
    """Active running session discovered via a 0-byte `_live/` PID marker."""

    marker_path: Path
    log_path: Path
    project_dir: str
    log_stem: str
    timestamp: str
    command: str
    run_id: str
    pid: int
    started_at: str


def validate_log_level(level: str) -> str:
    """Validate and normalize a `--level` filter string, raising ValueError if invalid."""
    normalized = _VALID_FILTER_LEVELS.get((level or "").strip().upper())
    if normalized is None:
        raise ValueError(
            f"Invalid log level '{level}'. Choose from: debug, info, warning, error, critical."
        )
    return normalized


def _extract_sort_key(path: Path) -> tuple[str, int, str]:
    match = _LOG_FILENAME_RE.match(path.name)
    ts = match.group("timestamp") if match else "00000000_000000"
    try:
        mtime_ns = path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    return (ts, mtime_ns, path.name)


def _format_filename_ts(ts_str: str) -> str:
    if len(ts_str) == 15 and "_" in ts_str:
        date_part, time_part = ts_str.split("_", 1)
        if len(date_part) == 8 and len(time_part) == 6:
            return (
                f"{date_part[0:4]}-{date_part[4:6]}-{date_part[6:8]} "
                f"{time_part[0:2]}:{time_part[2:4]}:{time_part[4:6]} UTC"
            )
    return ts_str


def _format_iso_ts(raw_ts: str | None, fallback_filename_ts: str) -> str:
    if raw_ts and isinstance(raw_ts, str):
        cleaned = raw_ts.strip()
        if "T" in cleaned:
            date_p, rest = cleaned.split("T", 1)
            time_p = rest.rstrip("Z").split(".", 1)[0]
            return f"{date_p} {time_p} UTC"
        return cleaned
    return _format_filename_ts(fallback_filename_ts)


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def _format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    if seconds < 60:
        return f"{seconds:.1f}s"
    mins = int(seconds // 60)
    rem = seconds % 60
    return f"{mins}m {rem:.0f}s"


def build_live_map(logs_root: Path) -> dict[Path, int]:
    """Cleanup stale `_live/` markers and return `{resolved_log_path: pid}` for active runs."""
    root = Path(logs_root)
    cleanup_stale_live_markers(root)
    live_dir = root / "_live"
    live_map: dict[Path, int] = {}
    if not live_dir.is_dir():
        return live_map

    try:
        entries = list(live_dir.iterdir())
    except OSError:
        return live_map

    for entry in entries:
        info = parse_live_marker(entry.name)
        if info is None or not is_pid_alive(info.pid):
            continue
        target_log = root / info.project_dir / f"{info.log_stem}.jsonl"
        if target_log.is_file():
            live_map[target_log.resolve()] = info.pid
    return live_map


def discover_live_sessions(
    logs_root: Path,
    *,
    project_dirs: list[str] | None = None,
) -> list[LiveSessionInfo]:
    """Discover active running ERBoard sessions from 0-byte `_live/` PID markers."""
    root = Path(logs_root)
    cleanup_stale_live_markers(root)
    live_dir = root / "_live"
    if not live_dir.is_dir():
        return []

    allowed = set(project_dirs) if project_dirs is not None else None
    sessions: list[LiveSessionInfo] = []
    try:
        entries = list(live_dir.iterdir())
    except OSError:
        return []

    for entry in entries:
        info = parse_live_marker(entry.name)
        if info is None:
            continue
        if allowed is not None and info.project_dir not in allowed:
            continue
        if not is_pid_alive(info.pid):
            continue
        target_log = root / info.project_dir / f"{info.log_stem}.jsonl"
        if not target_log.is_file():
            continue
        sessions.append(
            LiveSessionInfo(
                marker_path=entry,
                log_path=target_log,
                project_dir=info.project_dir,
                log_stem=info.log_stem,
                timestamp=info.timestamp,
                command=info.command,
                run_id=info.run_id,
                pid=info.pid,
                started_at=_format_filename_ts(info.timestamp),
            )
        )

    sessions.sort(key=lambda s: (s.timestamp, s.log_stem), reverse=True)
    return sessions


def _read_first_line_json(log_path: Path) -> dict[str, Any] | None:
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped:
                    parsed = json.loads(stripped)
                    return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None
    return None


def _read_last_line_json(log_path: Path, size_bytes: int) -> dict[str, Any] | None:
    if size_bytes <= 0:
        return None
    try:
        read_start = max(0, size_bytes - 4096)
        with log_path.open("rb") as fh:
            if read_start > 0:
                fh.seek(read_start)
            tail = fh.read().decode("utf-8", errors="replace")
        lines = [line.strip() for line in tail.splitlines() if line.strip()]
        if not lines:
            return None
        parsed = json.loads(lines[-1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def read_session_summary(
    log_path: Path,
    live_pids: dict[Path, int] | None = None,
) -> LogSessionSummary:
    """Build a `LogSessionSummary` using fast head/tail reads without loading the whole file."""
    path = Path(log_path)
    project_dir = path.parent.name
    try:
        size_bytes = path.stat().st_size
    except OSError:
        size_bytes = 0

    match = _LOG_FILENAME_RE.match(path.name)
    file_ts = match.group("timestamp") if match else ""
    file_cmd = match.group("command") if match else "run"
    file_run_id = match.group("run_id") if match else ""

    first_rec = _read_first_line_json(path)
    last_rec = _read_last_line_json(path, size_bytes)

    first_data = (first_rec.get("data") or {}) if isinstance(first_rec, dict) else {}
    if not isinstance(first_data, dict):
        first_data = {}

    default_proj_name = (
        "_global"
        if project_dir == "_global"
        else (project_dir.rsplit("-", 1)[0] if "-" in project_dir else project_dir)
    )
    project_name = str(first_data.get("project") or default_proj_name)
    repo_path_val = first_data.get("repo_path")
    repo_path = str(repo_path_val) if repo_path_val else None
    command = str((first_rec.get("command") if first_rec else None) or file_cmd)
    run_id = str((first_rec.get("run_id") if first_rec else None) or file_run_id)
    started_at = _format_iso_ts(
        first_rec.get("ts") if first_rec else None,
        file_ts,
    )
    pid_val = first_data.get("pid")
    pid: int | None = int(pid_val) if isinstance(pid_val, int) else None

    resolved_path = path.resolve()
    live_map = live_pids or {}
    is_live = resolved_path in live_map

    status = "crashed"
    exit_code: int | None = None
    duration_seconds: float | None = None

    if is_live:
        status = "live"
        pid = live_map[resolved_path]
    elif isinstance(last_rec, dict) and last_rec.get("event") == "run_end":
        end_data = last_rec.get("data") or {}
        if isinstance(end_data, dict):
            raw_status = end_data.get("status")
            status = str(raw_status) if raw_status else "completed"
            raw_code = end_data.get("exit_code")
            if isinstance(raw_code, int):
                exit_code = raw_code
            raw_dur = end_data.get("duration_seconds")
            if isinstance(raw_dur, (int, float)):
                duration_seconds = float(raw_dur)
        else:
            status = "completed"

    return LogSessionSummary(
        path=path,
        project_dir=project_dir,
        project_name=project_name,
        repo_path=repo_path,
        command=command,
        run_id=run_id,
        started_at=started_at,
        status=status,
        exit_code=exit_code,
        duration_seconds=duration_seconds,
        size_bytes=size_bytes,
        is_live=is_live,
        pid=pid,
    )


def list_project_sessions(
    project_dir_path: Path,
    live_map: dict[Path, int] | None = None,
) -> list[LogSessionSummary]:
    """List all `.jsonl` sessions in a project directory sorted newest-first."""
    directory = Path(project_dir_path)
    if not directory.is_dir():
        return []

    try:
        files = sorted(
            (p for p in directory.glob("erboard_*.jsonl") if p.is_file() and not p.is_symlink()),
            key=_extract_sort_key,
            reverse=True,
        )
    except OSError:
        return []

    return [read_session_summary(p, live_map) for p in files]


def list_log_projects(logs_root: Path) -> list[LogProjectSummary]:
    """List all projects with logs under `logs_root` (excluding `_live/`), newest first."""
    root = Path(logs_root)
    if not root.is_dir():
        return []

    live_map = build_live_map(root)
    entries: list[tuple[tuple[str, int, str], LogProjectSummary]] = []

    try:
        subdirs = list(root.iterdir())
    except OSError:
        return []

    for subdir in subdirs:
        if not subdir.is_dir() or subdir.is_symlink() or subdir.name == "_live":
            continue
        sessions = list_project_sessions(subdir, live_map)
        if not sessions:
            continue

        newest = sessions[0]
        display_name = (
            "_global (setup, models, etc.)" if subdir.name == "_global" else newest.project_name
        )
        live_count = sum(1 for s in sessions if s.is_live)
        summary = LogProjectSummary(
            project_dir=subdir.name,
            display_name=display_name,
            repo_path=newest.repo_path,
            session_count=len(sessions),
            live_count=live_count,
            latest_timestamp=newest.started_at,
        )
        entries.append((_extract_sort_key(newest.path), summary))

    entries.sort(key=lambda item: item[0], reverse=True)
    return [summary for _, summary in entries]


def resolve_log_target(target: str, logs_root: Path) -> list[Path]:
    """Resolve a target string (path, folder name, `_global`, or slug) to log directories."""
    root = Path(logs_root)
    if not root.is_dir():
        return []

    cleaned = (target or "").strip()
    if not cleaned:
        return []

    if cleaned == "_global":
        global_dir = root / "_global"
        if global_dir.is_dir() and list_project_sessions(global_dir):
            return [global_dir]
        return []

    expanded = Path(cleaned).expanduser()
    if expanded.exists():
        dir_name = resolve_project_log_dir_name(expanded.resolve())
        candidate = root / dir_name
        if candidate.is_dir() and list_project_sessions(candidate):
            return [candidate]
        return []

    exact_dir = root / cleaned
    if exact_dir.is_dir() and cleaned != "_live" and list_project_sessions(exact_dir):
        return [exact_dir]

    slug = sanitize_project_name(cleaned)
    exact_slug_matches: list[Path] = []
    prefix_matches: list[Path] = []

    try:
        for subdir in sorted(root.iterdir(), key=lambda p: p.name):
            if not subdir.is_dir() or subdir.is_symlink() or subdir.name in ("_live", "_global"):
                continue
            if not list_project_sessions(subdir):
                continue
            dir_slug = subdir.name.rsplit("-", 1)[0] if "-" in subdir.name else subdir.name
            if dir_slug in (slug, cleaned):
                exact_slug_matches.append(subdir)
            elif subdir.name.startswith(slug) or subdir.name.startswith(cleaned):
                prefix_matches.append(subdir)
    except OSError:
        return []

    return exact_slug_matches or prefix_matches


def record_matches_filters(
    record: dict[str, Any],
    *,
    level: str | None = None,
    agent: str | None = None,
    keep_lifecycle: bool = False,
) -> bool:
    """Return True if a JSONL log record satisfies optional `--level` and `--agent` filters."""
    event_name = record.get("event")
    if keep_lifecycle and event_name in ("run_start", "run_end"):
        return True

    if level is not None:
        normalized_min = validate_log_level(level)
        min_rank = LEVEL_RANK[normalized_min]
        rec_level = str(record.get("level") or "INFO").strip().upper()
        rec_rank = LEVEL_RANK.get(rec_level, 20)
        if rec_rank < min_rank:
            return False

    if agent is not None:
        rec_agent = str(record.get("agent") or "").strip().lower()
        if rec_agent != agent.strip().lower():
            return False

    return True


def _short_time_from_ts(raw_ts: Any) -> str:
    if not isinstance(raw_ts, str):
        return "??:??:??.???"
    cleaned = raw_ts.strip()
    if "T" in cleaned:
        return cleaned.split("T", 1)[1].rstrip("Z")[:12]
    return cleaned[:12]


def _format_data_summary(data: Any) -> str:
    if not isinstance(data, dict) or not data:
        return ""
    parts: list[str] = []
    for k, v in data.items():
        if isinstance(v, (dict, list)):
            compact = json.dumps(v, separators=(",", ":"), ensure_ascii=False, default=str)
            if len(compact) > 80:
                compact = compact[:77] + "..."
            parts.append(f"{k}={compact}")
        elif v is not None:
            parts.append(f"{k}={v}")
    return ", ".join(parts)


def format_log_record(record: dict[str, Any], *, use_color: bool = True) -> str:
    """Format a parsed JSONL log record into a crisp terminal line (with optional ANSI color)."""
    time_str = _short_time_from_ts(record.get("ts"))
    raw_level = str(record.get("level") or "INFO").upper()
    level_label_map = {
        "DEBUG": "DEBUG",
        "INFO": "INFO ",
        "WARNING": "WARN ",
        "WARN": "WARN ",
        "ERROR": "ERROR",
        "CRITICAL": "CRIT ",
    }
    level_label = level_label_map.get(raw_level, f"{raw_level:<5}"[:5])
    level_style_map = {
        "DEBUG": "dim",
        "INFO": "cyan",
        "WARNING": "yellow",
        "WARN": "yellow",
        "ERROR": "bold red",
        "CRITICAL": "bold red",
    }
    level_style = level_style_map.get(raw_level, "white")

    agent = record.get("agent")
    event = record.get("event")
    msg = str(record.get("msg") or "")
    data_summary = _format_data_summary(record.get("data"))

    text = Text()
    text.append(time_str, style="dim" if use_color else "")
    text.append("  ")
    text.append(level_label, style=level_style if use_color else "")
    text.append("  ")
    if agent:
        text.append(f"[{agent}] ", style="bold blue" if use_color else "")
    if event:
        text.append(f"{event}: ", style="bold" if use_color else "")
    text.append(msg)
    if data_summary:
        text.append(f" ({data_summary})", style="dim" if use_color else "")

    exc = record.get("exc")
    if isinstance(exc, dict):
        exc_type = exc.get("type") or "Exception"
        exc_msg = exc.get("message") or ""
        text.append(f"\n    {exc_type}: {exc_msg}", style="red" if use_color else "")
        tb = exc.get("traceback")
        if isinstance(tb, str) and tb.strip():
            for tb_line in tb.rstrip().splitlines():
                text.append(f"\n    {tb_line}", style="dim red" if use_color else "")

    render_console = Console(
        color_system="standard" if use_color else None,
        no_color=not use_color,
        width=10_000,
        soft_wrap=True,
    )
    with render_console.capture() as capture:
        render_console.print(text, end="")
    return capture.get()


def _format_raw_or_corrupt_line(raw_line: str, *, use_color: bool = True) -> str:
    try:
        parsed = json.loads(raw_line)
        if isinstance(parsed, dict):
            return format_log_record(parsed, use_color=use_color)
    except Exception:
        pass
    if use_color:
        render_console = Console(color_system="standard", width=10_000, soft_wrap=True)
        with render_console.capture() as capture:
            render_console.print(Text(raw_line, style="dim"), end="")
        return capture.get()
    return raw_line


def _should_use_pager_styles(*, raw: bool) -> bool:
    if raw:
        return False
    if sys.platform == "win32":
        pager_cmd = os.environ.get("PAGER", "").strip().lower()
        return pager_cmd.endswith("less") or pager_cmd.endswith("less.exe")
    return True


def render_log_lines(
    log_path: Path,
    *,
    raw: bool = False,
    level: str | None = None,
    agent: str | None = None,
    use_color: bool = True,
) -> list[str]:
    """Stream and format matching lines from `log_path`."""
    if level is not None:
        validate_log_level(level)

    lines: list[str] = []
    with Path(log_path).open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            stripped = raw_line.rstrip("\r\n")
            if not stripped.strip():
                continue
            try:
                parsed = json.loads(stripped)
            except Exception:
                if level is None and agent is None:
                    lines.append(
                        stripped
                        if raw
                        else _format_raw_or_corrupt_line(stripped, use_color=use_color)
                    )
                continue

            if not isinstance(parsed, dict):
                if level is None and agent is None:
                    lines.append(stripped)
                continue

            if not record_matches_filters(parsed, level=level, agent=agent, keep_lifecycle=False):
                continue

            if raw:
                lines.append(stripped)
            else:
                lines.append(format_log_record(parsed, use_color=use_color))
    return lines


def open_log_in_pager(
    log_path: Path,
    *,
    raw: bool = False,
    level: str | None = None,
    agent: str | None = None,
    console: Console | None = None,
) -> None:
    """Render filtered log lines and display them inside a cross-platform pager."""
    target_console = console or Console()
    use_styles = _should_use_pager_styles(raw=raw)
    rendered_lines = render_log_lines(
        log_path,
        raw=raw,
        level=level,
        agent=agent,
        use_color=use_styles,
    )

    body = (
        "\n".join(rendered_lines)
        if rendered_lines
        else "(no log entries matched the selected filters)"
    )

    prev_less: str | None = None
    injected_less = False
    if sys.platform != "win32" and "LESS" not in os.environ:
        os.environ["LESS"] = "-R -M"
        injected_less = True
    else:
        prev_less = os.environ.get("LESS")

    try:
        with target_console.pager(styles=use_styles):
            if use_styles:
                target_console.print(Text.from_ansi(body), soft_wrap=True)
            else:
                target_console.print(body, markup=False, highlight=False, soft_wrap=True)
    finally:
        if injected_less:
            os.environ.pop("LESS", None)
        elif prev_less is not None and sys.platform != "win32":
            os.environ["LESS"] = prev_less


def _next_available_path(target: Path) -> Path:
    stem = target.stem
    suffix = target.suffix or ".jsonl"
    parent = target.parent
    counter = 1
    while True:
        candidate = parent / f"{stem}-{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _default_overwrite_prompt(target: Path) -> bool:
    ans = input(f"File already exists: {target}. Overwrite? [y/N]: ").strip().lower()
    return ans in ("y", "yes")


def copy_log_file(
    src: Path,
    dest: Path | str | None = None,
    *,
    interactive: bool = False,
    overwrite_prompt: Callable[[Path], bool] | None = None,
) -> Path:
    """Safely copy a redacted log file to `dest` without silently overwriting existing files."""
    source = Path(src)
    if dest is None:
        raw_dest = Path.cwd()
        treat_as_dir = True
    else:
        dest_str = str(dest)
        expanded = Path(os.path.expanduser(dest_str))
        treat_as_dir = (
            expanded.is_dir()
            or dest_str in (".", "./", ".\\")
            or dest_str.endswith(("/", "\\"))
            or (not expanded.exists() and not expanded.suffix)
        )
        raw_dest = expanded

    if treat_as_dir:
        raw_dest = raw_dest.resolve()
        raw_dest.mkdir(parents=True, exist_ok=True)
        target = raw_dest / source.name
    else:
        raw_dest = raw_dest.resolve()
        raw_dest.parent.mkdir(parents=True, exist_ok=True)
        target = raw_dest

    if target.exists():
        if interactive:
            prompt_fn = overwrite_prompt or _default_overwrite_prompt
            if prompt_fn(target):
                if source.resolve() == target.resolve():
                    return target
            else:
                target = _next_available_path(target)
        else:
            target = _next_available_path(target)

    shutil.copy2(source, target)
    return target


def _status_pill(status: str) -> str:
    s = status.lower()
    if s == "live":
        return "[bold green][LIVE][/bold green]"
    if s == "completed":
        return "[green]completed[/green]"
    if s in ("policy_failed", "cancelled"):
        return f"[yellow]{escape(s)}[/yellow]"
    if s in ("failed", "crashed"):
        return f"[red]{escape(s)}[/red]"
    return escape(status)


def _prompt_project_selection(
    projects: list[LogProjectSummary],
    *,
    console: Console,
    input_fn: Callable[[str], str],
) -> LogProjectSummary | None:
    table = Table(
        title="Available ERBoard Diagnostic Log Projects",
        box=box.ROUNDED,
        border_style="cyan",
        header_style="bold cyan",
        show_header=True,
    )
    table.add_column("#", justify="right", style="bold cyan", no_wrap=True)
    table.add_column("Project", style="bold")
    table.add_column("Sessions", justify="right")
    table.add_column("Live", justify="right")
    table.add_column("Latest", style="dim")
    table.add_column("Repository Path", style="dim")

    for idx, proj in enumerate(projects, 1):
        live_str = (
            f"[bold green]{proj.live_count}[/bold green]" if proj.live_count > 0 else "[dim]0[/dim]"
        )
        repo_display = scrub_home_path(proj.repo_path) if proj.repo_path else "-"
        table.add_row(
            str(idx),
            escape(proj.display_name),
            str(proj.session_count),
            live_str,
            escape(proj.latest_timestamp),
            escape(repo_display),
        )

    console.print()
    console.print(table)
    console.print()

    while True:
        console.print(
            f"[bold cyan]Select project [1-{len(projects)}][/bold cyan] "
            r"[dim](default: 1, \[q] Quit):[/dim] ",
            end="",
        )
        try:
            choice = input_fn("").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not choice:
            return projects[0]
        if choice.lower() in ("q", "quit"):
            return None
        if choice.isdigit() and 1 <= int(choice) <= len(projects):
            return projects[int(choice) - 1]
        matched = [
            p
            for p in projects
            if p.project_dir.lower() == choice.lower() or p.display_name.lower() == choice.lower()
        ]
        if len(matched) == 1:
            return matched[0]
        console.print(f"[yellow]Invalid selection '{escape(choice)}'.[/yellow]")


def _prompt_session_selection(
    sessions: list[LogSessionSummary],
    *,
    project_label: str,
    allow_back: bool,
    console: Console,
    input_fn: Callable[[str], str],
) -> tuple[str, LogSessionSummary | None]:
    table = Table(
        title=f"Diagnostic Log Sessions — {escape(project_label)}",
        box=box.ROUNDED,
        border_style="cyan",
        header_style="bold cyan",
        show_header=True,
    )
    table.add_column("#", justify="right", style="bold cyan", no_wrap=True)
    table.add_column("Timestamp", style="dim")
    table.add_column("Command", style="bold")
    table.add_column("Status")
    table.add_column("Duration", justify="right", style="dim")
    table.add_column("Size", justify="right", style="dim")

    for idx, sess in enumerate(sessions, 1):
        table.add_row(
            str(idx),
            escape(sess.started_at),
            escape(sess.command),
            _status_pill(sess.status),
            _format_duration(sess.duration_seconds),
            _format_size(sess.size_bytes),
        )

    console.print()
    console.print(table)
    console.print()

    back_hint = r", \[b] Back" if allow_back else ""
    while True:
        console.print(
            f"[bold cyan]Select session [1-{len(sessions)}][/bold cyan] "
            rf"[dim](default: 1{back_hint}, \[q] Quit):[/dim] ",
            end="",
        )
        try:
            choice = input_fn("").strip()
        except (EOFError, KeyboardInterrupt):
            return ("quit", None)
        if not choice:
            return ("selected", sessions[0])
        lower = choice.lower()
        if lower in ("q", "quit"):
            return ("quit", None)
        if allow_back and lower in ("b", "back"):
            return ("back", None)
        if choice.isdigit() and 1 <= int(choice) <= len(sessions):
            return ("selected", sessions[int(choice) - 1])
        console.print(f"[yellow]Invalid selection '{escape(choice)}'.[/yellow]")


def _run_post_pager_action_bar(
    session: LogSessionSummary,
    *,
    raw: bool,
    level: str | None,
    agent: str | None,
    allow_back: bool,
    console: Console,
    input_fn: Callable[[str], str],
    pager_fn: Callable[..., None],
    overwrite_prompt: Callable[[Path], bool] | None = None,
) -> str:
    current_raw = raw
    pager_fn(session.path, raw=current_raw, level=level, agent=agent, console=console)

    while True:
        toggle_key = r"\[f]" if current_raw else r"\[r]"
        toggle_desc = " View formatted" if current_raw else " View raw JSONL"
        back_label = r"   [bold cyan]\[b][/bold cyan] Back" if allow_back else ""
        console.print(
            rf"\n[bold cyan]\[c][/bold cyan] Copy to... (default: ./)   "
            f"[bold cyan]{toggle_key}[/bold cyan]{toggle_desc}   "
            rf"[bold cyan]\[o][/bold cyan] Re-open{back_label}   "
            r"[bold cyan]\[q][/bold cyan] Quit"
        )
        console.print("[dim]Action:[/dim] ", end="")
        try:
            action = input_fn("").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return "quit"

        if action in ("q", "quit", ""):
            if action == "":
                continue
            return "quit"
        if action in ("b", "back") and allow_back:
            return "back"
        if action in ("o", "open"):
            pager_fn(session.path, raw=current_raw, level=level, agent=agent, console=console)
        elif action == "r" and not current_raw:
            current_raw = True
            pager_fn(session.path, raw=current_raw, level=level, agent=agent, console=console)
        elif action == "f" and current_raw:
            current_raw = False
            pager_fn(session.path, raw=current_raw, level=level, agent=agent, console=console)
        elif action in ("c", "copy"):
            console.print("[bold cyan]Destination path [./]:[/bold cyan] ", end="")
            try:
                raw_dest = input_fn("").strip()
            except (EOFError, KeyboardInterrupt):
                return "quit"
            dest_path: Path | str = raw_dest if raw_dest else Path.cwd()
            try:
                written = copy_log_file(
                    session.path,
                    dest_path,
                    interactive=True,
                    overwrite_prompt=overwrite_prompt,
                )
                console.print(f"[green]✓[/green] Copied to: {escape(str(written))}")
            except OSError as exc:
                console.print(f"[red]Copy failed:[/red] {escape(str(exc))}")
        else:
            console.print("[yellow]Unknown action.[/yellow]")


def format_plain_session_list(sessions: list[LogSessionSummary]) -> str:
    """Format a plain-text newest-first list of sessions for `--list` and non-TTY pipes."""
    if not sessions:
        return ""
    lines: list[str] = []
    for sess in sessions:
        dur = _format_duration(sess.duration_seconds)
        size = _format_size(sess.size_bytes)
        lines.append(
            f"{sess.started_at}  {sess.project_dir}  {sess.command:<10}  "
            f"{sess.status:<13}  {dur:>6}  {size:>8}  {sess.path}"
        )
    return "\n".join(lines)


def run_interactive_logs_browser(
    *,
    target: str | None = None,
    logs_root: Path | None = None,
    raw: bool = False,
    level: str | None = None,
    agent: str | None = None,
    list_only: bool = False,
    console: Console | None = None,
    err_console: Console | None = None,
    input_fn: Callable[[str], str] = input,
    pager_fn: Callable[..., None] = open_log_in_pager,
    overwrite_prompt: Callable[[Path], bool] | None = None,
    is_tty: bool | None = None,
) -> int:
    """Browse ERBoard logs interactively (TTY) or print plain listings (non-TTY / `--list`)."""
    root = get_logs_root(logs_root)
    out = console or Console()
    err = err_console or Console(stderr=True)
    tty_active = (
        bool(sys.stdin.isatty() and sys.stdout.isatty()) if is_tty is None else bool(is_tty)
    )

    if level is not None:
        validate_log_level(level)

    live_map = build_live_map(root)

    if target is not None:
        matched_dirs = resolve_log_target(target, root)
        if not matched_dirs:
            err.print("No ERBoard log files found.")
            return 1
        projects = [p for p in list_log_projects(root) if (root / p.project_dir) in matched_dirs]
        if not projects:
            err.print("No ERBoard log files found.")
            return 1
    else:
        projects = list_log_projects(root)
        if not projects:
            err.print("No ERBoard log files found.")
            return 1

    # Non-TTY or --list mode: stream filtered log lines when filter flags are set without --list,
    # otherwise emit the plain newest-first session listing.
    if list_only or not tty_active:
        if not list_only and (raw or level is not None or agent is not None):
            target_log = find_latest_log(target, logs_root=root)
            if target_log is None:
                proj_sessions = list_project_sessions(root / projects[0].project_dir, live_map)
                if not proj_sessions:
                    err.print("No ERBoard log files found.")
                    return 1
                target_log = proj_sessions[0].path

            lines = render_log_lines(
                target_log,
                raw=raw,
                level=level,
                agent=agent,
                use_color=False,
            )
            try:
                for line in lines:
                    sys.stdout.write(line + "\n")
                sys.stdout.flush()
            except BrokenPipeError:
                pass
            return 0

        all_sessions: list[LogSessionSummary] = []
        for proj in projects:
            all_sessions.extend(list_project_sessions(root / proj.project_dir, live_map))
        all_sessions.sort(key=lambda s: _extract_sort_key(s.path), reverse=True)
        plain_out = format_plain_session_list(all_sessions)
        if not plain_out:
            err.print("No ERBoard log files found.")
            return 1
        sys.stdout.write(plain_out + "\n")
        sys.stdout.flush()
        return 0

    allow_project_back = len(projects) > 1
    selected_project: LogProjectSummary | None = projects[0] if len(projects) == 1 else None

    while True:
        if selected_project is None:
            selected_project = _prompt_project_selection(
                projects,
                console=out,
                input_fn=input_fn,
            )
            if selected_project is None:
                return 0

        sessions = list_project_sessions(root / selected_project.project_dir, live_map)
        if not sessions:
            err.print("No ERBoard log files found.")
            return 1

        while True:
            nav, chosen_sess = _prompt_session_selection(
                sessions,
                project_label=selected_project.display_name,
                allow_back=allow_project_back,
                console=out,
                input_fn=input_fn,
            )
            if nav == "quit" or chosen_sess is None:
                return 0
            if nav == "back":
                selected_project = None
                break

            action_res = _run_post_pager_action_bar(
                chosen_sess,
                raw=raw,
                level=level,
                agent=agent,
                allow_back=True,
                console=out,
                input_fn=input_fn,
                pager_fn=pager_fn,
                overwrite_prompt=overwrite_prompt,
            )
            if action_res == "quit":
                return 0


def _prompt_live_session_selection(
    live_sessions: list[LiveSessionInfo],
    *,
    show_project: bool,
    console: Console,
    input_fn: Callable[[str], str],
) -> LiveSessionInfo | None:
    table = Table(
        title="Active Running ERBoard Sessions",
        box=box.ROUNDED,
        border_style="green",
        header_style="bold green",
        show_header=True,
    )
    table.add_column("#", justify="right", style="bold cyan", no_wrap=True)
    if show_project:
        table.add_column("Project", style="bold")
    table.add_column("Command", style="bold")
    table.add_column("Started", style="dim")
    table.add_column("PID", justify="right", style="green")
    table.add_column("Run ID", style="dim")

    for idx, sess in enumerate(live_sessions, 1):
        row = [str(idx)]
        if show_project:
            row.append(escape(sess.project_dir))
        row.extend(
            [
                escape(sess.command),
                escape(sess.started_at),
                str(sess.pid),
                escape(sess.run_id),
            ]
        )
        table.add_row(*row)

    console.print()
    console.print(table)
    console.print()

    while True:
        console.print(
            f"[bold cyan]Select live session to follow [1-{len(live_sessions)}][/bold cyan] "
            r"[dim](default: 1, \[q] Quit):[/dim] ",
            end="",
        )
        try:
            choice = input_fn("").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not choice:
            return live_sessions[0]
        if choice.lower() in ("q", "quit"):
            return None
        if choice.isdigit() and 1 <= int(choice) <= len(live_sessions):
            return live_sessions[int(choice) - 1]
        console.print(f"[yellow]Invalid selection '{escape(choice)}'.[/yellow]")


def follow_log_file(
    log_path: Path,
    *,
    pid: int,
    raw: bool = False,
    level: str | None = None,
    agent: str | None = None,
    poll_interval: float = 0.25,
    pid_check_interval: float = 2.0,
    console: Console | None = None,
    err_console: Console | None = None,
) -> int:
    """Stream live JSONL records from `log_path` until `run_end` or process exit."""
    if level is not None:
        validate_log_level(level)

    out = console or Console(highlight=False)
    err = err_console or Console(stderr=True)
    use_color = bool(not raw and out.is_terminal)

    err.print(
        f"[dim]Following live session: {escape(log_path.name)} "
        f"(PID {pid}) — press Ctrl+C to stop[/dim]",
        highlight=False,
    )

    partial_buffer = ""
    idle_elapsed = 0.0

    def _emit_complete_lines(lines: list[str]) -> tuple[bool, dict[str, Any] | None]:
        for raw_line in lines:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
            except Exception:
                if level is None and agent is None:
                    if raw:
                        sys.stdout.write(stripped + "\n")
                        sys.stdout.flush()
                    else:
                        out.print(
                            _format_raw_or_corrupt_line(stripped, use_color=use_color),
                            soft_wrap=True,
                        )
                continue

            if not isinstance(parsed, dict):
                if level is None and agent is None:
                    if raw:
                        sys.stdout.write(stripped + "\n")
                        sys.stdout.flush()
                    else:
                        out.print(stripped, markup=False, highlight=False, soft_wrap=True)
                continue

            is_run_end = parsed.get("event") == "run_end"
            if is_run_end or record_matches_filters(
                parsed, level=level, agent=agent, keep_lifecycle=True
            ):
                if raw:
                    sys.stdout.write(stripped + "\n")
                    sys.stdout.flush()
                else:
                    formatted = format_log_record(parsed, use_color=use_color)
                    if use_color:
                        out.print(Text.from_ansi(formatted), soft_wrap=True)
                    else:
                        out.print(formatted, markup=False, highlight=False, soft_wrap=True)

            if is_run_end:
                return True, parsed
        return False, None

    try:
        with Path(log_path).open("r", encoding="utf-8", errors="replace") as fh:
            while True:
                chunk = fh.read()
                if chunk:
                    idle_elapsed = 0.0
                    combined = partial_buffer + chunk
                    parts = combined.split("\n")
                    complete_lines = parts[:-1]
                    partial_buffer = parts[-1]
                    finished, end_rec = _emit_complete_lines(complete_lines)
                    if finished:
                        end_data = (end_rec.get("data") or {}) if end_rec else {}
                        err.print(
                            f"[dim]Session finished (status={end_data.get('status', 'completed')}, "
                            f"exit_code={end_data.get('exit_code', 0)}, "
                            f"duration={end_data.get('duration_seconds', 0)}s).[/dim]",
                            highlight=False,
                        )
                        return 0
                else:
                    time.sleep(poll_interval)
                    idle_elapsed += poll_interval
                    if idle_elapsed >= pid_check_interval:
                        idle_elapsed = 0.0
                        if not is_pid_alive(pid):
                            final_chunk = fh.read()
                            if final_chunk:
                                combined = partial_buffer + final_chunk
                                parts = combined.split("\n")
                                complete_lines = parts[:-1]
                                partial_buffer = parts[-1]
                                finished, end_rec = _emit_complete_lines(complete_lines)
                                if finished:
                                    end_data = (end_rec.get("data") or {}) if end_rec else {}
                                    err.print(
                                        f"[dim]Session finished "
                                        f"(status={end_data.get('status', 'completed')}, "
                                        f"exit_code={end_data.get('exit_code', 0)}, "
                                        f"duration={end_data.get('duration_seconds', 0)}s).[/dim]",
                                        highlight=False,
                                    )
                                    return 0
                            err.print(
                                f"[yellow]Watched process (PID {pid}) exited unexpectedly "
                                f"without writing run_end.[/yellow]",
                                highlight=False,
                            )
                            return 0
    except KeyboardInterrupt:
        return 0


def run_live_follow(
    *,
    target: str | None = None,
    logs_root: Path | None = None,
    raw: bool = False,
    level: str | None = None,
    agent: str | None = None,
    poll_interval: float = 0.25,
    pid_check_interval: float = 2.0,
    console: Console | None = None,
    err_console: Console | None = None,
    input_fn: Callable[[str], str] = input,
    is_tty: bool | None = None,
) -> int:
    """Resolve and stream a live running session via `_live/*.pid<PID>` markers."""
    root = get_logs_root(logs_root)
    out = console or Console(highlight=False)
    err = err_console or Console(stderr=True)
    tty_active = (
        bool(sys.stdin.isatty() and sys.stdout.isatty()) if is_tty is None else bool(is_tty)
    )

    if level is not None:
        validate_log_level(level)

    project_dirs: list[str] | None = None
    if target is not None:
        matched_dirs = resolve_log_target(target, root)
        if not matched_dirs:
            # Also check if the target folder exists in _live even if resolved directly
            cleaned = target.strip()
            if cleaned == "_global":
                project_dirs = ["_global"]
            elif Path(cleaned).expanduser().exists():
                project_dirs = [resolve_project_log_dir_name(Path(cleaned).expanduser().resolve())]
            else:
                project_dirs = [cleaned]
        else:
            project_dirs = [d.name for d in matched_dirs]

    live_sessions = discover_live_sessions(root, project_dirs=project_dirs)
    if not live_sessions:
        if target is not None:
            err.print("No running ERBoard session for this repo.")
        else:
            err.print("No running ERBoard sessions found.")
        return 1

    if len(live_sessions) == 1:
        chosen = live_sessions[0]
    elif tty_active:
        chosen = _prompt_live_session_selection(
            live_sessions,
            show_project=(target is None or len(project_dirs or []) > 1),
            console=err,
            input_fn=input_fn,
        )
        if chosen is None:
            return 0
    else:
        err.print("Multiple live ERBoard sessions are running:")
        for sess in live_sessions:
            err.print(
                f"  - {sess.project_dir}  {sess.command}  PID={sess.pid}  "
                f"run_id={sess.run_id}  ({sess.started_at})",
                highlight=False,
            )
        err.print("Specify a narrower target or run in an interactive TTY to pick one.")
        return 1

    return follow_log_file(
        chosen.log_path,
        pid=chosen.pid,
        raw=raw,
        level=level,
        agent=agent,
        poll_interval=poll_interval,
        pid_check_interval=pid_check_interval,
        console=out,
        err_console=err,
    )


__all__ = [
    "LEVEL_RANK",
    "LiveSessionInfo",
    "LogProjectSummary",
    "LogSessionSummary",
    "build_live_map",
    "copy_log_file",
    "discover_live_sessions",
    "find_latest_log",
    "follow_log_file",
    "format_log_record",
    "format_plain_session_list",
    "list_log_projects",
    "list_project_sessions",
    "open_log_in_pager",
    "read_session_summary",
    "record_matches_filters",
    "render_log_lines",
    "resolve_log_target",
    "run_interactive_logs_browser",
    "run_live_follow",
    "validate_log_level",
]
