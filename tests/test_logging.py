from __future__ import annotations

import ctypes
import json
import logging
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from erboard.cli import app
from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.llm.format_retry import emit_format_retry_diagnostic
from erboard.llm.providers.ollama import OllamaProvider
from erboard.logging import (
    cleanup_stale_live_markers,
    find_latest_log,
    get_logger,
    get_logs_root,
    is_pid_alive,
    log_context,
    log_event,
    logging_session,
    parse_live_marker,
    prune_logs,
    resolve_project_log_dir_name,
)
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.execution import AgentExecutionStatus, ReviewExecution
from erboard.review.state import ReviewState
from erboard.synthesis.models import ReviewSynthesis, SynthesizedFinding

runner = CliRunner()


def _sandbox_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    home_dir = tmp_path / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    erb_home = tmp_path / "erb_home"
    erb_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("USERPROFILE", str(home_dir))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("ERB_LOG_LEVEL", raising=False)
    monkeypatch.delenv("ERB_LOG_FILE", raising=False)
    monkeypatch.delenv("ERB_LOG_MAX_FILES", raising=False)
    return home_dir, erb_home


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _mock_review_state(
    repo: Path,
    *,
    with_critical_finding: bool = False,
) -> ReviewState:
    intelligence = RepositoryAnalyzer(repo).analyze()
    state = ReviewState(repository=intelligence)
    now = datetime.now(UTC)
    state.execution = ReviewExecution(
        repository_name=intelligence.repository_name,
        repository_path=str(repo),
        provider="ollama",
        model="qwen3.5:9b",
        started_at=now,
        completed_at=now,
        duration_ms=10.0,
        status=AgentExecutionStatus.COMPLETED,
    )
    findings = []
    if with_critical_finding:
        findings.append(
            SynthesizedFinding(
                finding_ids=["f1"],
                title="Critical issue",
                summary="Critical security defect",
                impact="High impact",
                recommendation="Fix it",
                category=FindingCategory.SECURITY,
                severity=FindingSeverity.CRITICAL,
                confidence=0.95,
                evidence_ids=[],
            )
        )
    state.synthesis = ReviewSynthesis(
        findings=findings,
        themes=[],
        executive_summary="Done",
    )
    return state


def test_directory_and_filename_layout_and_permissions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo_a = tmp_path / "dir_a" / "app"
    repo_b = tmp_path / "dir_b" / "app"
    repo_a.mkdir(parents=True)
    repo_b.mkdir(parents=True)

    dir_a_name = resolve_project_log_dir_name(repo_a)
    dir_b_name = resolve_project_log_dir_name(repo_b)
    assert dir_a_name.startswith("app-")
    assert dir_b_name.startswith("app-")
    assert len(dir_a_name.rsplit("-", 1)[1]) == 6
    assert dir_a_name != dir_b_name
    assert resolve_project_log_dir_name(None) == "_global"

    with logging_session("review", repo_path=repo_a) as sess_repo:
        assert sess_repo.log_path is not None
        log_path = sess_repo.log_path
        assert log_path.parent == get_logs_root() / dir_a_name
        assert log_path.name.startswith("erboard_")
        assert "_review_" in log_path.name
        assert log_path.name.endswith(".jsonl")
        assert ":" not in log_path.name
        if sys.platform != "win32":
            assert stat.S_IMODE(log_path.stat().st_mode) == 0o600

    with logging_session("setup", repo_path=None) as sess_global:
        assert sess_global.log_path is not None
        assert sess_global.log_path.parent == get_logs_root() / "_global"
        assert ":" not in sess_global.log_path.name


def test_live_marker_lifecycle_normal_exception_and_sigint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "myrepo"
    repo.mkdir()
    live_dir = get_logs_root() / "_live"

    # 1. Normal exit
    with logging_session("review", repo_path=repo) as session:
        assert session.live_marker_path is not None
        assert session.live_marker_path.parent == live_dir
        assert session.live_marker_path.is_file()
        assert session.live_marker_path.stat().st_size == 0
        parsed = parse_live_marker(session.live_marker_path.name)
        assert parsed is not None
        assert parsed.pid == os.getpid()
        assert parsed.run_id == session.run_id
    assert list(live_dir.iterdir()) == []

    # 2. Exception exit
    with pytest.raises(RuntimeError, match="boom"):
        with logging_session("review", repo_path=repo) as session:
            marker = session.live_marker_path
            assert marker is not None and marker.is_file()
            raise RuntimeError("boom")
    assert list(live_dir.iterdir()) == []
    assert session.log_path is not None
    records = _read_jsonl(session.log_path)
    assert records[-1]["event"] == "run_end"
    assert records[-1]["data"]["status"] == "failed"

    # 3. KeyboardInterrupt (SIGINT)
    with pytest.raises(KeyboardInterrupt):
        with logging_session("review", repo_path=repo) as session:
            marker = session.live_marker_path
            assert marker is not None and marker.is_file()
            raise KeyboardInterrupt()
    assert list(live_dir.iterdir()) == []
    assert session.log_path is not None
    records = _read_jsonl(session.log_path)
    assert records[-1]["event"] == "run_end"
    assert records[-1]["data"]["exit_code"] == 130
    assert records[-1]["data"]["status"] == "cancelled"


def test_parse_live_marker_handles_double_dash_and_global() -> None:
    normal = parse_live_marker("erboard-3fa91c--erboard_20261128_151002_review_a4f9c2.pid41203")
    assert normal is not None
    assert normal.project_dir == "erboard-3fa91c"
    assert normal.log_stem == "erboard_20261128_151002_review_a4f9c2"
    assert normal.timestamp == "20261128_151002"
    assert normal.command == "review"
    assert normal.run_id == "a4f9c2"
    assert normal.pid == 41203

    double_dash = parse_live_marker(
        "my--app-3fa91c--erboard_20261128_151002_review_a4f9c2.pid12345"
    )
    assert double_dash is not None
    assert double_dash.project_dir == "my--app-3fa91c"
    assert double_dash.pid == 12345

    global_marker = parse_live_marker("_global--erboard_20261128_150811_dashboard_9b1e04.pid40912")
    assert global_marker is not None
    assert global_marker.project_dir == "_global"
    assert global_marker.command == "dashboard"
    assert global_marker.pid == 40912

    assert parse_live_marker("invalid_marker.txt") is None
    assert (
        parse_live_marker("dir/my--app-3fa91c--erboard_20261128_151002_review_a4f9c2.pid1") is None
    )


def test_is_pid_alive_real_and_cleanup_stale_live_markers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    assert is_pid_alive(os.getpid()) is True
    assert is_pid_alive(0) is False
    assert is_pid_alive(-12) is False

    # Spawn a short-lived process and wait for it to exit so we get a guaranteed dead PID
    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_proc.wait(timeout=5)
    dead_pid = dead_proc.pid
    assert is_pid_alive(dead_pid) is False

    logs_root = get_logs_root()
    live_dir = logs_root / "_live"
    proj_dir = logs_root / "myrepo-abc123"
    live_dir.mkdir(parents=True)
    proj_dir.mkdir(parents=True)

    # 1. Active marker (alive PID, existing log without run_end) -> preserved
    active_stem = "erboard_20261128_151002_review_aaaaaa"
    (proj_dir / f"{active_stem}.jsonl").write_text(
        json.dumps({"event": "run_start"}) + "\n", encoding="utf-8"
    )
    active_marker = live_dir / f"myrepo-abc123--{active_stem}.pid{os.getpid()}"
    active_marker.write_bytes(b"")

    # 2. Dead PID marker -> removed
    dead_stem = "erboard_20261128_151001_review_bbbbbb"
    (proj_dir / f"{dead_stem}.jsonl").write_text(
        json.dumps({"event": "run_start"}) + "\n", encoding="utf-8"
    )
    dead_marker = live_dir / f"myrepo-abc123--{dead_stem}.pid{dead_pid}"
    dead_marker.write_bytes(b"")

    # 3. Missing target log -> removed
    missing_stem = "erboard_20261128_151000_review_cccccc"
    missing_marker = live_dir / f"myrepo-abc123--{missing_stem}.pid{os.getpid()}"
    missing_marker.write_bytes(b"")

    # 4. Already run_end in target log -> removed
    ended_stem = "erboard_20261128_150959_review_dddddd"
    (proj_dir / f"{ended_stem}.jsonl").write_text(
        json.dumps({"event": "run_start"}) + "\n" + json.dumps({"event": "run_end"}) + "\n",
        encoding="utf-8",
    )
    ended_marker = live_dir / f"myrepo-abc123--{ended_stem}.pid{os.getpid()}"
    ended_marker.write_bytes(b"")

    # 5. Unparseable marker -> removed
    garbage_marker = live_dir / "garbage.tmp"
    garbage_marker.write_bytes(b"")

    removed = cleanup_stale_live_markers(logs_root)
    assert removed == 4
    assert active_marker.is_file()
    assert not dead_marker.exists()
    assert not missing_marker.exists()
    assert not ended_marker.exists()
    assert not garbage_marker.exists()


def test_is_pid_alive_mocked_windows_kernel32(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")

    def _fail_os_kill(*_args, **_kwargs) -> None:
        raise AssertionError("os.kill must NEVER be called on Windows")

    monkeypatch.setattr(os, "kill", _fail_os_kill)

    mock_kernel32 = MagicMock()
    mock_windll = SimpleNamespace(kernel32=mock_kernel32)
    monkeypatch.setattr(ctypes, "windll", mock_windll, raising=False)

    # Case 1: OpenProcess returns handle, GetExitCodeProcess sets 259 (STILL_ACTIVE) -> True
    def _get_exit_active(_handle, byref_code) -> int:
        byref_code._obj.value = 259
        return 1

    mock_kernel32.OpenProcess.return_value = 101
    mock_kernel32.GetExitCodeProcess.side_effect = _get_exit_active
    assert is_pid_alive(4242) is True
    mock_kernel32.OpenProcess.assert_called_with(0x1000, False, 4242)
    mock_kernel32.CloseHandle.assert_called_with(101)

    # Case 2: GetExitCodeProcess sets 0 -> False, CloseHandle still called
    mock_kernel32.reset_mock()

    def _get_exit_dead(_handle, byref_code) -> int:
        byref_code._obj.value = 0
        return 1

    mock_kernel32.OpenProcess.return_value = 202
    mock_kernel32.GetExitCodeProcess.side_effect = _get_exit_dead
    assert is_pid_alive(4242) is False
    mock_kernel32.CloseHandle.assert_called_with(202)

    # Case 3: OpenProcess returns 0 and get_last_error == 5 (ERROR_ACCESS_DENIED) -> True
    mock_kernel32.reset_mock()
    mock_kernel32.OpenProcess.return_value = 0
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    assert is_pid_alive(4242) is True
    mock_kernel32.CloseHandle.assert_not_called()

    # Case 4: OpenProcess returns 0 and get_last_error != 5 -> False
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 87, raising=False)
    assert is_pid_alive(4242) is False


def test_lifecycle_records_redaction_and_home_scrubbing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home_dir, _ = _sandbox_env(tmp_path, monkeypatch)
    repo = home_dir / "projects" / "demo-repo"
    repo.mkdir(parents=True)

    gemini_key = "AIzaSySecretKeyValue9876543210ABCDEFGHI"
    vertex_key = "AQ.Abcdefghijklmnopqrstuvwxyz123456"
    openai_key = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz123456"
    github_key = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"
    bearer_tok = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9_secret_token_12345"
    pem_block = (
        "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEF\n-----END PRIVATE KEY-----"
    )

    with logging_session(
        "review",
        repo_path=repo,
        argv=["review", str(repo), "--api-key", gemini_key],
    ) as session:
        logger = get_logger("erboard.test")
        with log_context(agent="security", provider="gemini", model="gemini-3.5-flash-lite"):
            log_event(
                logger,
                logging.INFO,
                "secret_check",
                f"Checking {home_dir}/file.py with {gemini_key} and {bearer_tok}",
                data={
                    "nested": [f"{home_dir}/nested", openai_key, vertex_key],
                    "map": {"gh": github_key, "pem": pem_block, "count": 3},
                },
            )
            try:
                raise RuntimeError(
                    f"Boom at {home_dir}/secret.py using {gemini_key} and {github_key}"
                )
            except RuntimeError:
                log_event(
                    logger,
                    logging.ERROR,
                    "err_check",
                    "Captured error",
                    exc_info=True,
                )

    assert session.log_path is not None
    raw_disk = session.log_path.read_text(encoding="utf-8")
    for secret in (
        gemini_key,
        vertex_key,
        openai_key,
        github_key,
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9_secret_token_12345",
        "MIIEvQIBADANBgkqhkiG9w0BAQEF",
    ):
        assert secret not in raw_disk
    assert str(home_dir) not in raw_disk

    records = _read_jsonl(session.log_path)
    assert records[0]["event"] == "run_start"
    assert records[0]["data"]["pid"] == os.getpid()
    assert records[0]["data"]["project"] == "demo-repo"
    assert records[0]["data"]["repo_path"] == "~/projects/demo-repo"
    assert "erboard_version" in records[0]["data"]

    sec_rec = records[1]
    assert sec_rec["agent"] == "security"
    assert sec_rec["provider"] == "gemini"
    assert sec_rec["model"] == "gemini-3.5-flash-lite"
    assert "~/file.py" in sec_rec["msg"]
    assert sec_rec["data"]["nested"][0] == "~/nested"
    assert sec_rec["data"]["map"]["count"] == 3

    err_rec = records[2]
    assert err_rec["exc"]["type"] == "RuntimeError"
    assert "~/secret.py" in err_rec["exc"]["message"]
    assert "~/secret.py" in err_rec["exc"]["traceback"]

    assert records[-1]["event"] == "run_end"
    assert records[-1]["data"]["exit_code"] == 0
    assert records[-1]["data"]["status"] == "completed"
    assert records[-1]["data"]["duration_seconds"] >= 0.0


def test_soft_and_hard_file_caps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "caprepo"
    repo.mkdir()

    with logging_session(
        "review",
        repo_path=repo,
        soft_cap_bytes=1024,
        hard_cap_bytes=2048,
    ) as session:
        logger = get_logger("erboard.captest")
        for idx in range(25):
            log_event(
                logger,
                logging.INFO,
                "spam_info",
                f"Info message {idx}: " + ("x" * 180),
            )
        log_event(logger, logging.WARNING, "important_warn", "Warn still fits before hard cap")
        for idx in range(25):
            log_event(
                logger,
                logging.WARNING,
                "spam_warn",
                f"Warn message {idx}: " + ("y" * 180),
            )
        log_event(logger, logging.ERROR, "dropped_after_hard", "Should be dropped after hard cap")

    assert session.log_path is not None
    records = _read_jsonl(session.log_path)
    events = [r.get("event") for r in records]
    assert events.count("log_soft_cap_reached") == 1
    assert "important_warn" in events
    assert "dropped_after_hard" not in events
    assert events[-1] == "run_end"

    soft_idx = events.index("log_soft_cap_reached")
    assert "spam_info" not in events[soft_idx:]


def test_two_pass_pruning_and_clamping_and_explicit_log_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()
    proj_a = logs_root / "a-project-111111"
    proj_z = logs_root / "z-project-222222"
    live_dir = logs_root / "_live"
    proj_a.mkdir(parents=True)
    proj_z.mkdir(parents=True)
    live_dir.mkdir(parents=True)

    # Create 6 files in proj_a
    for i in range(6):
        (proj_a / f"erboard_2026110{i}_120000_review_00000{i}.jsonl").write_text(
            "x" * 200 + "\n", encoding="utf-8"
        )

    # Clamping checks: 0 -> 1, -5 -> 1, "invalid" -> 30, 99999 -> 1000
    monkeypatch.setenv("ERB_LOG_MAX_FILES", "0")
    prune_logs(logs_root, "a-project-111111")
    assert len(list(proj_a.glob("erboard_*.jsonl"))) == 1

    for i in range(4):
        (proj_a / f"erboard_2026111{i}_120000_review_11111{i}.jsonl").write_text(
            "x" * 200 + "\n", encoding="utf-8"
        )
    monkeypatch.setenv("ERB_LOG_MAX_FILES", "-5")
    prune_logs(logs_root, "a-project-111111")
    assert len(list(proj_a.glob("erboard_*.jsonl"))) == 1

    # Invalid falls back to 30 (all 1 + 2 = 3 remain)
    (proj_a / "erboard_20261120_120000_review_222220.jsonl").write_text(
        "x" * 200 + "\n", encoding="utf-8"
    )
    monkeypatch.setenv("ERB_LOG_MAX_FILES", "not-an-int")
    prune_logs(logs_root, "a-project-111111")
    assert len(list(proj_a.glob("erboard_*.jsonl"))) == 2

    # 99999 clamps to 1000 without error
    monkeypatch.setenv("ERB_LOG_MAX_FILES", "99999")
    prune_logs(logs_root, "a-project-111111")
    assert len(list(proj_a.glob("erboard_*.jsonl"))) == 2

    # Pass 2: Global total size cap ordered strictly by filename timestamp (not folder name)
    for p in proj_a.glob("*.jsonl"):
        p.unlink()

    # Older file in z-project, newer file in a-project, plus live protected older file in a-project
    a_live = proj_a / "erboard_20261001_000000_review_aaaa00.jsonl"
    a_live.write_bytes(b"a" * 300)
    (live_dir / f"a-project-111111--{a_live.stem}.pid{os.getpid()}").write_bytes(b"")

    z_oldest = proj_z / "erboard_20261002_000000_review_bbbb00.jsonl"
    z_oldest.write_bytes(b"z" * 400)

    a_newer = proj_a / "erboard_20261005_000000_review_cccc00.jsonl"
    a_newer.write_bytes(b"a" * 400)

    # Total = 1100 bytes; cap = 800 -> deletes z_oldest (400), keeping a_live + a_newer (700)
    prune_logs(logs_root, "a-project-111111", max_total_bytes=800)
    assert a_live.is_file()
    assert a_newer.is_file()
    assert not z_oldest.exists()

    # Explicit ERB_LOG_FILE override: writes to custom path, creates no _live marker, never pruned
    custom_log = tmp_path / "custom" / "ci_run.jsonl"
    monkeypatch.setenv("ERB_LOG_FILE", str(custom_log))
    for marker in live_dir.iterdir():
        marker.unlink()

    with logging_session("review", repo_path=tmp_path) as session:
        assert session.log_path == custom_log
        assert session.live_marker_path is None
        assert list(live_dir.iterdir()) == []
    assert custom_log.is_file()
    assert _read_jsonl(custom_log)[-1]["event"] == "run_end"


def test_log_level_off_and_readonly_fs_degrade_silently(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()

    # ERB_LOG_LEVEL=OFF creates zero dirs/files
    monkeypatch.setenv("ERB_LOG_LEVEL", "OFF")
    with logging_session("review", repo_path=repo) as session:
        assert session.log_path is None
        assert session.log_level == "OFF"
    assert not get_logs_root().exists()

    # Invalid ERB_LOG_LEVEL falls back to INFO
    monkeypatch.setenv("ERB_LOG_LEVEL", "BOGUS_LEVEL")
    with logging_session("review", repo_path=repo) as session:
        assert session.log_level == "INFO"
        assert session.log_path is not None

    # Read-only logs directory degrades silently
    monkeypatch.delenv("ERB_LOG_LEVEL", raising=False)

    def _deny_mkdir(self, *args, **kwargs) -> None:
        raise PermissionError("Read-only filesystem")

    monkeypatch.setattr(Path, "mkdir", _deny_mkdir)
    with logging_session("review", repo_path=repo) as session:
        assert session.log_path is None
        log_event(get_logger("erboard.ro"), logging.ERROR, "noop", "Should not raise")

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_skipped_commands_create_zero_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    logs_root = get_logs_root()

    for args in (
        [],
        ["--help"],
        ["version"],
        ["doctor"],
        ["completion", "show", "bash"],
        ["_complete", "--cword", "1", "erboard"],
        ["logs", "--path"],
    ):
        runner.invoke(app, args)

    assert not logs_root.exists() or list(logs_root.rglob("*.jsonl")) == []
    assert not (logs_root / "_live").exists() or list((logs_root / "_live").iterdir()) == []


def test_cli_logs_path_command_and_find_latest_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)

    # No logs yet -> exit 1, stderr message, empty stdout
    missing = runner.invoke(app, ["logs", "--path"])
    assert missing.exit_code == 1
    assert missing.stdout == ""
    assert "No ERBoard log files found." in missing.stderr

    repo = tmp_path / "target_repo"
    repo.mkdir()
    with logging_session("review", repo_path=repo) as s1:
        first_log = s1.log_path
    with logging_session("setup", repo_path=None) as s2:
        global_log = s2.log_path

    assert first_log is not None and global_log is not None

    # Latest globally
    res_all = runner.invoke(app, ["logs", "--path"])
    assert res_all.exit_code == 0
    assert res_all.stdout.strip() == str(find_latest_log())

    # Target by repo path and slug
    res_repo = runner.invoke(app, ["logs", str(repo), "--path"])
    assert res_repo.exit_code == 0
    assert res_repo.stdout.strip() == str(first_log)

    res_slug = runner.invoke(app, ["logs", "target_repo", "--path"])
    assert res_slug.exit_code == 0
    assert res_slug.stdout.strip() == str(first_log)

    res_global = runner.invoke(app, ["logs", "_global", "--path"])
    assert res_global.exit_code == 0
    assert res_global.stdout.strip() == str(global_log)


def test_crash_footer_and_stdout_purity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "sample_repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")

    # 1. Exit 0 -> NO crash footer
    clean_state = _mock_review_state(repo, with_critical_finding=False)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=clean_state),
    ):
        res_ok = runner.invoke(
            app,
            ["--ollama", "--format", "json", "--debug", "review", str(repo), "-y", "--no-serve"],
        )
    assert res_ok.exit_code == 0
    parsed_json = json.loads(res_ok.stdout)
    assert parsed_json["policy"]["passed"] is True
    assert "Diagnostic log saved to:" not in res_ok.stderr
    assert "Diagnostic log saved to:" not in res_ok.stdout

    latest_log = find_latest_log(str(repo))
    assert latest_log is not None
    recs = _read_jsonl(latest_log)
    assert recs[0]["data"]["log_level"] == "DEBUG"
    assert recs[-1]["event"] == "run_end"
    assert recs[-1]["data"]["exit_code"] == 0

    # 2. Exit 1 (--fail-on policy breach) -> NO crash footer
    fail_state = _mock_review_state(repo, with_critical_finding=True)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=fail_state),
    ):
        res_policy = runner.invoke(
            app,
            [
                "--ollama",
                "--format",
                "json",
                "review",
                str(repo),
                "--fail-on",
                "critical",
                "-y",
                "--no-serve",
            ],
        )
    assert res_policy.exit_code == 1
    assert "Diagnostic log saved to:" not in res_policy.stderr
    assert "Diagnostic log saved to:" not in res_policy.stdout
    policy_log = find_latest_log(str(repo))
    assert policy_log is not None
    assert _read_jsonl(policy_log)[-1]["data"]["status"] == "policy_failed"

    # 3. Unexpected runtime error -> Diagnostic log saved to: on stderr ONLY, stdout untouched
    with (
        patch("erboard.cli.create_llm_provider"),
        patch(
            "erboard.cli.AgentRunner.run_review",
            side_effect=RuntimeError("Simulated provider crash"),
        ),
    ):
        res_crash = runner.invoke(
            app,
            ["--ollama", "--format", "json", "review", str(repo), "-y", "--no-serve"],
        )
    assert res_crash.exit_code == 2
    assert res_crash.stdout == ""
    assert "Diagnostic log saved to:" in res_crash.stderr


def test_debug_vs_info_snippets_and_thinking_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "snippet_repo"
    repo.mkdir()
    raw_bad = '{"bad": "AIzaSySecretKeyValue9876543210ABCDEFGHI"' + ("x" * 700)

    # INFO mode: no raw_snippet, no thinking_summary
    with logging_session("review", repo_path=repo, debug=False) as s_info:
        emit_format_retry_diagnostic(
            "[test]",
            1,
            5,
            debug=False,
            debug_sink=lambda _m: None,
            reason="invalid json",
            raw_response=raw_bad,
        )
        prov = OllamaProvider(model="qwen3.5:9b", base_url="http://localhost:11434")
        with patch.object(
            prov.client.chat.completions,
            "create",
            return_value={
                "choices": [{"message": {"content": "ok", "thinking": "secret reasoning step"}}]
            },
        ):
            prov.generate(system_prompt="sys", user_prompt="usr")

    assert s_info.log_path is not None
    info_recs = _read_jsonl(s_info.log_path)
    retry_info = next(r for r in info_recs if r.get("event") == "format_retry_triggered")
    assert "raw_snippet" not in retry_info["data"]
    think_info = next(r for r in info_recs if r.get("event") == "ollama_thinking_metadata")
    assert think_info["data"]["thinking_length"] == len("secret reasoning step")
    assert "thinking_summary" not in think_info["data"]

    # DEBUG mode: includes redacted 500-char capped raw_snippet & thinking_summary
    with logging_session("review", repo_path=repo, debug=True) as s_dbg:
        emit_format_retry_diagnostic(
            "[test]",
            1,
            5,
            debug=True,
            debug_sink=lambda _m: None,
            reason="invalid json",
            raw_response=raw_bad,
        )
        prov = OllamaProvider(
            model="qwen3.5:9b",
            base_url="http://localhost:11434",
            debug=True,
            debug_sink=lambda _m: None,
        )
        with patch.object(
            prov.client.chat.completions,
            "create",
            return_value={
                "choices": [{"message": {"content": "ok", "thinking": "secret reasoning step"}}]
            },
        ):
            prov.generate(system_prompt="sys", user_prompt="usr")

    assert s_dbg.log_path is not None
    dbg_recs = _read_jsonl(s_dbg.log_path)
    retry_dbg = next(r for r in dbg_recs if r.get("event") == "format_retry_triggered")
    assert "raw_snippet" in retry_dbg["data"]
    assert "AIzaSySecretKeyValue9876543210ABCDEFGHI" not in retry_dbg["data"]["raw_snippet"]
    think_dbg = next(r for r in dbg_recs if r.get("event") == "ollama_thinking_trace")
    assert think_dbg["data"]["thinking_length"] == len("secret reasoning step")
    assert "thinking_summary" in think_dbg["data"]


def test_env_resolved_dedup_and_dashboard_browser_connected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    import urllib.request

    from erboard.llm.settings import emit_env_resolved_log, load_layered_env
    from erboard.reporting.server import create_dashboard_server

    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "envdeduprepo"
    repo.mkdir()
    (repo / ".env").write_text("ERB_OLLAMA_MODEL=qwen3.5:9b\n", encoding="utf-8")

    load_layered_env(repo, trust_repo_env=True)
    with logging_session("review", repo_path=repo, debug=True) as session:
        emit_env_resolved_log(repo)
        # Repeat calls in the same run must not emit duplicate INFO env_resolved records
        load_layered_env(repo, trust_repo_env=True)
        load_layered_env(str(repo.resolve()), trust_repo_env=True)

        report_dir = tmp_path / "reports"
        report_dir.mkdir()
        (report_dir / "report.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
        server, port = create_dashboard_server(report_dir, preferred_port=0, host="127.0.0.1")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/report.html", timeout=5) as resp:
                assert resp.status == 200
            # Second GET should not emit a duplicate initial connect event
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/report.html", timeout=5) as resp2:
                assert resp2.status == 200
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)

    assert session.log_path is not None
    records = _read_jsonl(session.log_path)
    env_events = [r for r in records if r.get("event") == "env_resolved"]
    info_env = [r for r in env_events if r.get("level") == "INFO"]
    debug_env = [r for r in env_events if r.get("level") == "DEBUG"]
    assert len(info_env) == 1
    assert len(debug_env) == 2

    conn_events = [r for r in records if r.get("event") == "dashboard_browser_connected"]
    assert len(conn_events) == 1
    assert conn_events[0]["level"] == "INFO"
    assert conn_events[0]["data"]["page"] == "report.html"


def test_threading_excepthook_captured_and_restored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading

    home_dir, _ = _sandbox_env(tmp_path, monkeypatch)
    repo = home_dir / "thread_repo"
    repo.mkdir(parents=True)

    prev_hook = MagicMock()
    monkeypatch.setattr(threading, "excepthook", prev_hook)

    gemini_key = "AIzaSySecretKeyValue9876543210ABCDEFGHI"

    with logging_session("review", repo_path=repo) as session:
        assert threading.excepthook is not prev_hook
        try:
            raise RuntimeError(f"Reader failed at {home_dir}/secret.py using {gemini_key}")
        except RuntimeError as exc:
            args = threading.ExceptHookArgs(
                (
                    RuntimeError,
                    exc,
                    exc.__traceback__,
                    threading.Thread(name="ReaderThread-1"),
                )
            )
            threading.excepthook(args)

    assert threading.excepthook is prev_hook
    prev_hook.assert_called_once()

    assert session.log_path is not None
    raw_disk = session.log_path.read_text(encoding="utf-8")
    assert gemini_key not in raw_disk
    assert str(home_dir) not in raw_disk

    records = _read_jsonl(session.log_path)
    thread_events = [r for r in records if r.get("event") == "thread_exception"]
    assert len(thread_events) == 1
    ev = thread_events[0]
    assert ev["level"] == "ERROR"
    assert ev["logger"] == "erboard.session"
    assert ev["run_id"] == session.run_id
    assert ev["data"]["thread_name"] == "ReaderThread-1"
    assert "~/secret.py" in ev["msg"]
    assert ev["exc"]["type"] == "RuntimeError"
    assert "~/secret.py" in ev["exc"]["message"]
    assert "~/secret.py" in ev["exc"]["traceback"]


def test_agent_resumed_logs_tokens_and_review_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from erboard.agents.runner import AgentRunner
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.core.findings import Finding, FindingCategory, FindingSeverity
    from erboard.llm.mock import MockLLMProvider
    from erboard.llm.models import LLMUsage
    from erboard.review.checkpoint import get_checkpoint_path, load_checkpoint, save_checkpoint

    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "resume_repo"
    repo.mkdir()
    (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
    chk_dir = tmp_path / "chk_reports"

    class _TokenAgent(Agent):
        def __init__(self, name: str, usage: LLMUsage | None, *, interrupt: bool = False) -> None:
            self.name = name
            self.description = f"Agent {name}"
            self._usage = usage
            self._interrupt = interrupt

        @property
        def dependencies(self) -> list[str]:
            return []

        @property
        def allowed_finding_categories(self) -> frozenset[FindingCategory]:
            return frozenset({FindingCategory.ARCHITECTURE, FindingCategory.GENERAL})

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            if self._interrupt:
                raise KeyboardInterrupt()
            ev_id = f"ev-{self.name}"
            if context.review_state:
                context.review_state.register_evidence(self.name, {ev_id})
            return AgentResult(
                agent_name=self.name,
                summary=f"Summary for {self.name}",
                findings=[
                    Finding(
                        category=FindingCategory.ARCHITECTURE,
                        severity=FindingSeverity.LOW,
                        title=f"Finding {self.name}",
                        description="Desc",
                        impact="Impact",
                        recommendation="Rec",
                        confidence=0.9,
                        evidence_ids=[ev_id],
                    )
                ],
                usage=self._usage,
            )

    u_agent1 = LLMUsage(input_tokens=110, output_tokens=40, total_tokens=150)
    u_agent2 = LLMUsage(input_tokens=200, output_tokens=50, total_tokens=250)
    u_synth = LLMUsage(input_tokens=300, output_tokens=60, total_tokens=360)

    # Run 1: agent-1 and agent-legacy complete, agent-2 interrupts to persist checkpoint
    r1 = AgentRunner(
        agents=[
            _TokenAgent("agent-1", u_agent1),
            _TokenAgent("agent-legacy", None),
            _TokenAgent("agent-2", None, interrupt=True),
        ],
        llm=MockLLMProvider(usage=u_synth),
    )
    with pytest.raises(KeyboardInterrupt):
        r1.run_review(repo, checkpoint_dir=chk_dir, resume=True)

    # Simulate legacy checkpoint entry lacking usage on agent-legacy
    chk = load_checkpoint(repo.name, repo, base_dir=chk_dir)
    assert chk is not None
    chk.completed_agents["agent-legacy"].usage = None
    save_checkpoint(chk, base_dir=chk_dir)
    assert get_checkpoint_path(repo.name, base_dir=chk_dir).is_file()

    # Run 2: resume from checkpoint inside logging_session
    synth_llm = MockLLMProvider(
        '{"summary": "Consolidated", "themes": [], "findings": []}',
        usage=u_synth,
    )
    r2 = AgentRunner(
        agents=[
            _TokenAgent("agent-1", u_agent1),
            _TokenAgent("agent-legacy", None),
            _TokenAgent("agent-2", u_agent2),
        ],
        llm=synth_llm,
    )
    with logging_session("review", repo_path=repo) as session:
        r2.run_review(repo, checkpoint_dir=chk_dir, resume=True)

    assert session.log_path is not None
    records = _read_jsonl(session.log_path)

    resumed_by_agent = {r["agent"]: r for r in records if r.get("event") == "agent_resumed"}
    assert set(resumed_by_agent.keys()) == {"agent-1", "agent-legacy"}

    assert resumed_by_agent["agent-1"]["data"]["input_tokens"] == 110
    assert resumed_by_agent["agent-1"]["data"]["output_tokens"] == 40
    assert resumed_by_agent["agent-1"]["data"]["total_tokens"] == 150

    assert resumed_by_agent["agent-legacy"]["data"]["input_tokens"] == 0
    assert resumed_by_agent["agent-legacy"]["data"]["output_tokens"] == 0
    assert resumed_by_agent["agent-legacy"]["data"]["total_tokens"] == 0

    summary_events = [r for r in records if r.get("event") == "review_summary"]
    assert len(summary_events) == 1
    summary_data = summary_events[0]["data"]
    assert summary_data["findings_count"] >= 0
    assert summary_data["duration_seconds"] >= 0.0
    assert summary_data["input_tokens"] == 110 + 200 + 300
    assert summary_data["output_tokens"] == 40 + 50 + 60
    assert summary_data["total_tokens"] == 150 + 250 + 360
    assert summary_data["agents_completed"] == 3
    assert summary_data["agents_failed"] == 0
    assert summary_data["agents_skipped"] == 0


def test_re_raised_exception_does_not_duplicate_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sandbox_env(tmp_path, monkeypatch)
    repo = tmp_path / "reraised_repo"
    repo.mkdir()

    with pytest.raises(RuntimeError, match="disk full"):
        with logging_session("review", repo_path=repo) as session:
            logger = get_logger("erboard.cli")
            try:
                raise RuntimeError("disk full")
            except RuntimeError:
                log_event(
                    logger,
                    logging.ERROR,
                    "report_output_failed",
                    "Failed while generating or writing report: disk full",
                    exc_info=True,
                )
                raise

    assert session.log_path is not None
    records = _read_jsonl(session.log_path)
    exc_records = [r for r in records if "exc" in r]
    assert len(exc_records) == 1
    assert exc_records[0]["event"] == "report_output_failed"
    assert not any(r.get("event") == "unhandled_exception" for r in records)
    assert records[-1]["event"] == "run_end"
    assert records[-1]["data"]["status"] == "failed"
    assert records[-1]["data"]["exit_code"] == 1
