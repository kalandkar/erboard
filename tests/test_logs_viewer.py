from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from rich.console import Console
from typer.testing import CliRunner

from erboard.cli import app
from erboard.logging import get_logs_root, resolve_project_log_dir_name
from erboard.logs_viewer import (
    copy_log_file,
    discover_live_sessions,
    follow_log_file,
    format_log_record,
    list_log_projects,
    list_project_sessions,
    open_log_in_pager,
    read_session_summary,
    render_log_lines,
    resolve_log_target,
    run_interactive_logs_browser,
    run_live_follow,
)

runner = CliRunner()


def _sandbox_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    home_dir = tmp_path / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    erb_home = tmp_path / "erb_home"
    erb_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("USERPROFILE", str(home_dir))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    return home_dir, erb_home


def _write_jsonl(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, separators=(",", ":")) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _make_run_start(
    *,
    ts: str = "2026-11-28T15:10:02.000Z",
    run_id: str = "a4f9c2",
    command: str = "review",
    project: str = "demo",
    project_dir: str = "demo-111111",
    repo_path: str | None = "~/projects/demo",
    pid: int | None = None,
) -> dict:
    return {
        "ts": ts,
        "level": "INFO",
        "run_id": run_id,
        "command": command,
        "logger": "erboard.session",
        "event": "run_start",
        "msg": f"ERBoard {command} session started",
        "data": {
            "pid": pid if pid is not None else os.getpid(),
            "project": project,
            "project_dir": project_dir,
            "repo_path": repo_path,
        },
    }


def _make_run_end(
    *,
    ts: str = "2026-11-28T15:10:12.000Z",
    run_id: str = "a4f9c2",
    command: str = "review",
    exit_code: int = 0,
    duration_seconds: float = 10.2,
    status: str = "completed",
) -> dict:
    return {
        "ts": ts,
        "level": "INFO",
        "run_id": run_id,
        "command": command,
        "logger": "erboard.session",
        "event": "run_end",
        "msg": f"ERBoard {command} session finished ({status})",
        "data": {
            "exit_code": exit_code,
            "duration_seconds": duration_seconds,
            "status": status,
        },
    }


def test_project_and_session_discovery_excludes_live_and_detects_crashed_vs_live(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()
    live_dir = logs_root / "_live"
    live_dir.mkdir(parents=True)

    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_proc.wait(timeout=5)
    dead_pid = dead_proc.pid

    # Project 1: two closed sessions (older & newer)
    proj_a = logs_root / "alpha-111111"
    older_log = _write_jsonl(
        proj_a / "erboard_20261128_100000_review_aa1111.jsonl",
        [
            _make_run_start(
                ts="2026-11-28T10:00:00.000Z",
                run_id="aa1111",
                project="alpha",
                project_dir="alpha-111111",
                repo_path="~/alpha",
            ),
            _make_run_end(ts="2026-11-28T10:00:15.000Z", run_id="aa1111", duration_seconds=15.0),
        ],
    )
    newer_log = _write_jsonl(
        proj_a / "erboard_20261128_120000_review_aa2222.jsonl",
        [
            _make_run_start(
                ts="2026-11-28T12:00:00.000Z",
                run_id="aa2222",
                project="alpha",
                project_dir="alpha-111111",
                repo_path="~/alpha",
                pid=dead_pid,
            ),
            # No run_end and dead PID -> crashed
        ],
    )

    # Project 2: active live session
    proj_b = logs_root / "beta-222222"
    live_stem = "erboard_20261128_140000_review_bb1111"
    live_log = _write_jsonl(
        proj_b / f"{live_stem}.jsonl",
        [
            _make_run_start(
                ts="2026-11-28T14:00:00.000Z",
                run_id="bb1111",
                project="beta",
                project_dir="beta-222222",
                repo_path="~/beta",
                pid=os.getpid(),
            ),
        ],
    )
    (live_dir / f"beta-222222--{live_stem}.pid{os.getpid()}").write_bytes(b"")

    # _global project
    proj_global = logs_root / "_global"
    _write_jsonl(
        proj_global / "erboard_20261128_090000_setup_cc1111.jsonl",
        [
            _make_run_start(
                ts="2026-11-28T09:00:00.000Z",
                run_id="cc1111",
                command="setup",
                project="_global",
                project_dir="_global",
                repo_path=None,
            ),
            _make_run_end(ts="2026-11-28T09:00:02.000Z", run_id="cc1111", command="setup"),
        ],
    )

    # Empty folder must be skipped
    (logs_root / "empty-999999").mkdir()

    projects = list_log_projects(logs_root)
    proj_dirs = [p.project_dir for p in projects]
    assert "_live" not in proj_dirs
    assert "empty-999999" not in proj_dirs
    assert proj_dirs == ["beta-222222", "alpha-111111", "_global"]
    assert projects[0].live_count == 1
    assert projects[2].display_name == "_global (setup, models, etc.)"

    alpha_sessions = list_project_sessions(proj_a)
    assert [s.path for s in alpha_sessions] == [newer_log, older_log]
    assert alpha_sessions[0].status == "crashed"
    assert alpha_sessions[0].is_live is False
    assert alpha_sessions[1].status == "completed"

    live_map = {live_log.resolve(): os.getpid()}
    beta_summary = read_session_summary(live_log, live_map)
    assert beta_summary.is_live is True
    assert beta_summary.status == "live"
    assert beta_summary.pid == os.getpid()


def test_resolve_log_target_variants(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()

    repo_one = tmp_path / "dir1" / "app"
    repo_two = tmp_path / "dir2" / "app"
    repo_unique = tmp_path / "uniqueproj"
    repo_one.mkdir(parents=True)
    repo_two.mkdir(parents=True)
    repo_unique.mkdir(parents=True)

    d1 = resolve_project_log_dir_name(repo_one)
    d2 = resolve_project_log_dir_name(repo_two)
    du = resolve_project_log_dir_name(repo_unique)

    for d_name, r_path in ((d1, repo_one), (d2, repo_two), (du, repo_unique), ("_global", None)):
        _write_jsonl(
            logs_root / d_name / "erboard_20261128_150000_review_123456.jsonl",
            [_make_run_start(project_dir=d_name, repo_path=str(r_path) if r_path else None)],
        )

    monkeypatch.chdir(repo_one)
    assert resolve_log_target(".", logs_root) == [logs_root / d1]
    assert resolve_log_target(str(repo_two), logs_root) == [logs_root / d2]
    assert resolve_log_target(du, logs_root) == [logs_root / du]
    assert resolve_log_target("uniqueproj", logs_root) == [logs_root / du]
    assert resolve_log_target("_global", logs_root) == [logs_root / "_global"]

    ambiguous = resolve_log_target("app", logs_root)
    assert set(ambiguous) == {logs_root / d1, logs_root / d2}


def test_interactive_pickers_and_post_pager_action_bar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()

    # 1. Single project auto-skips project picker
    p_single = logs_root / "solo-111111"
    log_solo = _write_jsonl(
        p_single / "erboard_20261128_150000_review_abcdef.jsonl",
        [
            _make_run_start(project="solo", project_dir="solo-111111"),
            _make_run_end(run_id="abcdef"),
        ],
    )

    pager_calls: list[tuple[Path, bool]] = []

    def fake_pager(path: Path, *, raw: bool = False, **_kwargs) -> None:
        pager_calls.append((path, raw))

    # Inputs: select session 1 -> 'r' (raw) -> 'f' (formatted) -> 'o' (re-open) -> 'q' (quit)
    inputs_single = iter(["1", "r", "f", "o", "q"])
    out_single = Console(record=True, force_terminal=False)
    code = run_interactive_logs_browser(
        logs_root=logs_root,
        console=out_single,
        input_fn=lambda _p: next(inputs_single),
        pager_fn=fake_pager,
        is_tty=True,
    )
    assert code == 0
    assert pager_calls == [
        (log_solo, False),
        (log_solo, True),
        (log_solo, False),
        (log_solo, False),
    ]
    rendered_text = out_single.export_text()
    assert "^C" not in rendered_text
    assert "[c] Copy to... (default: ./)" in rendered_text
    assert "[r] View raw JSONL" in rendered_text
    assert "[f] View formatted" in rendered_text
    assert "[b] Back" in rendered_text
    assert "[q] Quit" in rendered_text
    assert "Available ERBoard Diagnostic Log Projects" not in rendered_text

    # 2. Multiple projects: pick project 2 -> session 1 -> [c] copy -> [b] back -> [b] back -> [q]
    p_second = logs_root / "other-222222"
    log_other = _write_jsonl(
        p_second / "erboard_20261128_140000_review_fedcba.jsonl",
        [
            _make_run_start(
                ts="2026-11-28T14:00:00.000Z", project="other", project_dir="other-222222"
            ),
            _make_run_end(run_id="fedcba"),
        ],
    )
    copy_dest_dir = tmp_path / "copied_out"
    pager_calls.clear()
    inputs_multi = iter(["2", "1", "c", f"{copy_dest_dir}/", "b", "b", "q"])
    out_multi = Console(record=True, force_terminal=False)
    code_multi = run_interactive_logs_browser(
        logs_root=logs_root,
        console=out_multi,
        input_fn=lambda _p: next(inputs_multi),
        pager_fn=fake_pager,
        is_tty=True,
    )
    assert code_multi == 0
    assert pager_calls == [(log_other, False)]
    assert (copy_dest_dir / log_other.name).is_file()
    multi_text = out_multi.export_text()
    assert "Available ERBoard Diagnostic Log Projects" in multi_text
    assert "^C" not in multi_text


def test_pager_env_safety_posix_and_windows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    log_file = _write_jsonl(
        tmp_path / "sample.jsonl",
        [_make_run_start(), _make_run_end()],
    )

    observed_pager_calls: list[tuple[bool, str | None]] = []

    class FakeConsole:
        def __init__(self) -> None:
            self.printed: list[str] = []

        @contextmanager
        def pager(self, *, styles: bool = False):
            observed_pager_calls.append((styles, os.environ.get("LESS")))
            yield

        def print(self, obj, **_kwargs) -> None:
            self.printed.append(str(obj))

    # 1. POSIX without LESS -> sets -R -M during pager and restores unset afterwards
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("LESS", raising=False)
    open_log_in_pager(log_file, console=FakeConsole())  # type: ignore[arg-type]
    assert observed_pager_calls[-1] == (True, "-R -M")
    assert "LESS" not in os.environ

    # 2. POSIX with existing user LESS -> preserves user value
    monkeypatch.setenv("LESS", "-S")
    open_log_in_pager(log_file, console=FakeConsole())  # type: ignore[arg-type]
    assert observed_pager_calls[-1] == (True, "-S")
    assert os.environ.get("LESS") == "-S"

    # 3. Windows without less -> styles=False
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("PAGER", raising=False)
    open_log_in_pager(log_file, console=FakeConsole())  # type: ignore[arg-type]
    assert observed_pager_calls[-1][0] is False

    # 4. Windows with PAGER=less -> styles=True
    monkeypatch.setenv("PAGER", "C:\\Program Files\\Git\\usr\\bin\\less")
    open_log_in_pager(log_file, console=FakeConsole())  # type: ignore[arg-type]
    assert observed_pager_calls[-1][0] is True


def test_safe_copy_and_cli_copy_collision_handling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()
    repo = tmp_path / "copyrepo"
    repo.mkdir()
    proj_dir = logs_root / resolve_project_log_dir_name(repo)
    src = _write_jsonl(
        proj_dir / "erboard_20261128_150000_review_112233.jsonl",
        [_make_run_start(project="copyrepo", project_dir=proj_dir.name), _make_run_end()],
    )

    work_dir = tmp_path / "workdir"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)

    # 1. Default copy to ./ preserves filename
    p1 = copy_log_file(src, None, interactive=False)
    assert p1 == work_dir / src.name
    assert p1.is_file()

    # 2. Non-interactive collisions auto-suffix -1.jsonl, -2.jsonl
    p2 = copy_log_file(src, Path("."), interactive=False)
    p3 = copy_log_file(src, Path("."), interactive=False)
    assert p2 == work_dir / f"{src.stem}-1.jsonl"
    assert p3 == work_dir / f"{src.stem}-2.jsonl"

    # 3. Explicit nested file path creates parent dirs
    custom_file = tmp_path / "nested" / "dir" / "bug.jsonl"
    p_custom = copy_log_file(src, custom_file, interactive=False)
    assert p_custom == custom_file
    assert p_custom.is_file()

    # 4. Interactive overwrite prompt: 'n' -> auto-suffix, 'y' -> overwrite
    custom_file.write_text("OLD_CONTENT", encoding="utf-8")
    p_declined = copy_log_file(
        src, custom_file, interactive=True, overwrite_prompt=lambda _p: False
    )
    assert p_declined == custom_file.parent / "bug-1.jsonl"
    assert custom_file.read_text(encoding="utf-8") == "OLD_CONTENT"

    p_accepted = copy_log_file(src, custom_file, interactive=True, overwrite_prompt=lambda _p: True)
    assert p_accepted == custom_file
    assert "run_start" in custom_file.read_text(encoding="utf-8")

    # 5. CLI erboard logs . --copy <dest>
    cli_dest = tmp_path / "cli_copy_dest"
    res = runner.invoke(app, ["logs", str(repo), "--copy", str(cli_dest)])
    assert res.exit_code == 0
    assert (cli_dest / src.name).is_file()
    assert res.stdout.strip() == str(cli_dest / src.name)


def test_non_tty_list_filters_and_invalid_flag_combinations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()
    repo = tmp_path / "filterrepo"
    repo.mkdir()
    proj_dir = logs_root / resolve_project_log_dir_name(repo)
    log_path = _write_jsonl(
        proj_dir / "erboard_20261128_150000_review_abcdef.jsonl",
        [
            _make_run_start(project="filterrepo", project_dir=proj_dir.name),
            {
                "ts": "2026-11-28T15:10:03.000Z",
                "level": "INFO",
                "agent": "architecture",
                "event": "agent_start",
                "msg": "Arch started",
            },
            {
                "ts": "2026-11-28T15:10:04.000Z",
                "level": "ERROR",
                "agent": "security",
                "event": "agent_failed",
                "msg": "Security failed",
                "exc": {"type": "RuntimeError", "message": "boom", "traceback": "tb line 1"},
            },
            _make_run_end(run_id="abcdef"),
        ],
    )

    # Non-TTY CliRunner never hangs on input prompts and outputs plain list
    res_plain = runner.invoke(app, ["logs", str(repo)])
    assert res_plain.exit_code == 0
    assert str(log_path) in res_plain.stdout

    res_list = runner.invoke(app, ["logs", "--list"])
    assert res_list.exit_code == 0
    assert "filterrepo" in res_list.stdout

    # Piped / non-TTY --raw streams 100% valid line-by-line JSONL (not session table)
    res_piped_raw = runner.invoke(app, ["logs", str(repo), "--raw"])
    assert res_piped_raw.exit_code == 0
    raw_stdout_lines = [ln for ln in res_piped_raw.stdout.splitlines() if ln.strip()]
    assert len(raw_stdout_lines) == 4
    parsed_events = [json.loads(ln)["event"] for ln in raw_stdout_lines]
    assert parsed_events == ["run_start", "agent_start", "agent_failed", "run_end"]

    # Piped / non-TTY --raw combined with --level / --agent streams filtered JSONL lines
    res_piped_raw_err = runner.invoke(app, ["logs", str(repo), "--raw", "--level", "error"])
    assert res_piped_raw_err.exit_code == 0
    err_jsonl_lines = [ln for ln in res_piped_raw_err.stdout.splitlines() if ln.strip()]
    assert len(err_jsonl_lines) == 1
    assert json.loads(err_jsonl_lines[0])["agent"] == "security"

    # Piped / non-TTY --level / --agent streams formatted lines (not session list)
    res_piped_err = runner.invoke(app, ["logs", str(repo), "--level", "error"])
    assert res_piped_err.exit_code == 0
    assert "Security failed" in res_piped_err.stdout
    assert "RuntimeError: boom" in res_piped_err.stdout
    assert str(log_path) not in res_piped_err.stdout
    assert "Arch started" not in res_piped_err.stdout

    res_piped_agent = runner.invoke(app, ["logs", str(repo), "--agent", "security"])
    assert res_piped_agent.exit_code == 0
    assert "Security failed" in res_piped_agent.stdout
    assert str(log_path) not in res_piped_agent.stdout
    assert "Arch started" not in res_piped_agent.stdout

    # --list takes precedence over --raw to still show session list
    res_list_raw = runner.invoke(app, ["logs", str(repo), "--list", "--raw"])
    assert res_list_raw.exit_code == 0
    assert str(log_path) in res_list_raw.stdout

    # Piped --raw with nonexistent target exits 1 cleanly on stderr
    res_piped_missing = runner.invoke(app, ["logs", str(tmp_path / "missing-repo"), "--raw"])
    assert res_piped_missing.exit_code == 1
    assert res_piped_missing.stdout == ""
    assert "No ERBoard log files found." in res_piped_missing.stderr

    # Filtering by --level error and --agent security
    err_lines = render_log_lines(log_path, level="error", use_color=False)
    assert len(err_lines) == 1
    assert "Security failed" in err_lines[0]
    assert "RuntimeError: boom" in err_lines[0]

    sec_lines = render_log_lines(log_path, agent="security", use_color=False)
    assert len(sec_lines) == 1
    assert "Security failed" in sec_lines[0]

    raw_lines = render_log_lines(log_path, raw=True, level="error")
    assert len(raw_lines) == 1
    assert json.loads(raw_lines[0])["agent"] == "security"

    # Format sanity with corrupt line
    formatted = format_log_record(
        {"ts": "2026-11-28T15:10:04.219Z", "level": "WARNING", "agent": "security", "msg": "hi"},
        use_color=False,
    )
    assert "15:10:04.219  WARN   [security] hi" == formatted

    # Invalid --level and conflicting flags exit 2
    bad_lvl = runner.invoke(app, ["logs", "--level", "bogus"])
    assert bad_lvl.exit_code == 2

    conflict_1 = runner.invoke(app, ["logs", "--follow", "--path"])
    assert conflict_1.exit_code == 2

    conflict_2 = runner.invoke(app, ["logs", "--copy", ".", "--path"])
    assert conflict_2.exit_code == 2


def test_live_follow_streaming_partial_lines_and_dead_pid_handling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()
    live_dir = logs_root / "_live"
    live_dir.mkdir(parents=True)

    repo = tmp_path / "liverepo"
    repo.mkdir()
    proj_dir_name = resolve_project_log_dir_name(repo)

    # 1. No live session -> exit 1 with message on stderr
    res_none_repo = runner.invoke(app, ["logs", str(repo), "-f"])
    assert res_none_repo.exit_code == 1
    assert "No running ERBoard session for this repo." in res_none_repo.stderr

    res_none_global = runner.invoke(app, ["logs", "-f"])
    assert res_none_global.exit_code == 1
    assert "No running ERBoard sessions found." in res_none_global.stderr

    # 2. Stale dead-PID marker in _live/ is cleaned up automatically
    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_proc.wait(timeout=5)
    dead_pid = dead_proc.pid

    stale_stem = "erboard_20261128_150000_review_dead00"
    _write_jsonl(
        logs_root / proj_dir_name / f"{stale_stem}.jsonl",
        [_make_run_start(project_dir=proj_dir_name, pid=dead_pid)],
    )
    stale_marker = live_dir / f"{proj_dir_name}--{stale_stem}.pid{dead_pid}"
    stale_marker.write_bytes(b"")
    assert discover_live_sessions(logs_root) == []
    assert not stale_marker.exists()

    # 3. Incremental streaming with split/partial JSON line & run_end termination
    stream_log = _write_jsonl(
        logs_root / proj_dir_name / "erboard_20261128_151000_review_live01.jsonl",
        [_make_run_start(run_id="live01", project_dir=proj_dir_name)],
    )

    def _writer() -> None:
        time.sleep(0.08)
        with stream_log.open("a", encoding="utf-8") as fh:
            split_line = json.dumps(
                {
                    "ts": "2026-11-28T15:10:05.000Z",
                    "level": "ERROR",
                    "agent": "security",
                    "event": "agent_failed",
                    "msg": "Split line message",
                }
            )
            half = len(split_line) // 2
            fh.write(split_line[:half])
            fh.flush()
            time.sleep(0.08)
            fh.write(split_line[half:] + "\n")
            fh.flush()
            time.sleep(0.05)
            fh.write(json.dumps(_make_run_end(run_id="live01")) + "\n")
            fh.flush()

    writer_thread = threading.Thread(target=_writer, daemon=True)
    writer_thread.start()

    out_console = Console(record=True, force_terminal=False)
    err_console = Console(record=True, stderr=True, force_terminal=False)
    code = follow_log_file(
        stream_log,
        pid=os.getpid(),
        raw=False,
        level="error",
        agent="security",
        poll_interval=0.03,
        pid_check_interval=0.2,
        console=out_console,
        err_console=err_console,
    )
    writer_thread.join(timeout=2.0)
    assert code == 0
    out_text = out_console.export_text()
    assert "Split line message" in out_text
    assert "run_end" in out_text
    assert "Session finished" in err_console.export_text()

    # 4. Dead PID without run_end exits cleanly with notice on stderr
    orphan_log = _write_jsonl(
        logs_root / proj_dir_name / "erboard_20261128_152000_review_orphan.jsonl",
        [_make_run_start(run_id="orphan", project_dir=proj_dir_name, pid=dead_pid)],
    )
    err_orphan = Console(record=True, stderr=True, force_terminal=False)
    code_orphan = follow_log_file(
        orphan_log,
        pid=dead_pid,
        poll_interval=0.03,
        pid_check_interval=0.06,
        console=Console(record=True, force_terminal=False),
        err_console=err_orphan,
    )
    assert code_orphan == 0
    assert "exited unexpectedly without writing run_end" in err_orphan.export_text()

    # 5. KeyboardInterrupt during follow exits 0
    with patch("time.sleep", side_effect=KeyboardInterrupt()):
        code_sigint = follow_log_file(
            orphan_log,
            pid=os.getpid(),
            poll_interval=0.03,
            console=Console(record=True, force_terminal=False),
            err_console=Console(record=True, stderr=True, force_terminal=False),
        )
    assert code_sigint == 0


def test_erboard_logs_never_self_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()
    repo = tmp_path / "noselflog"
    repo.mkdir()
    proj_dir = logs_root / resolve_project_log_dir_name(repo)
    initial_log = _write_jsonl(
        proj_dir / "erboard_20261128_150000_review_999999.jsonl",
        [_make_run_start(project="noselflog", project_dir=proj_dir.name), _make_run_end()],
    )

    copy_dir = tmp_path / "copy_here"
    runner.invoke(app, ["logs"])
    runner.invoke(app, ["logs", "--list"])
    runner.invoke(app, ["logs", "--path"])
    runner.invoke(app, ["logs", str(repo), "--copy", str(copy_dir)])
    runner.invoke(app, ["logs", str(repo), "-f"])

    # Also test run_live_follow returning 1 does not write any log files
    run_live_follow(target=str(repo), logs_root=logs_root, is_tty=False)

    all_logs = list(logs_root.rglob("*.jsonl"))
    assert all_logs == [initial_log]
    live_dir = logs_root / "_live"
    assert not live_dir.exists() or list(live_dir.iterdir()) == []
