from __future__ import annotations

import json
import shutil
import signal
import threading
from pathlib import Path

import pytest

from tests.support.cli import run_erb_cli, spawn_erb_cli
from tests.support.fake_llm import FakeLLMServer, RecordedRequest, Reply, plant_findings


def copy_fixture(fixture_name: str, target_dir: Path) -> Path:
    """Copy a test fixture directory into an isolated tmp path."""
    src = Path("evals/fixtures") / fixture_name
    dest = target_dir / fixture_name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    return dest


# ---------------------------------------------------------------------------
# 1. Stdout Purity with --format json and --debug
# ---------------------------------------------------------------------------


def test_stdout_purity_format_json_with_debug(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify that --format json with --debug outputs strictly parseable JSON on stdout."""
    repo = copy_fixture("clean-controls", tmp_path)

    res = run_erb_cli(
        ["--ollama", "--format", "json", "--debug", "review", str(repo), "-y", "--no-serve"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )

    assert res.returncode == 0, f"Process failed: {res.stderr}"

    # Verify stdout is 100% valid JSON with expected top-level schema keys
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        pytest.fail(f"Stdout was not pure JSON:\n{res.stdout[:500]}\nError: {exc}")

    assert isinstance(data, dict)
    assert "findings" in data
    assert "policy" in data
    assert "agent_executions" in data

    # Verify debug output appeared exclusively on stderr
    assert len(res.stderr) > 0

    # Verify JSONL diagnostic log was written with DEBUG level while stdout stayed pure JSON
    logs_root = tmp_path / "erb_home" / ".erboard" / "logs"
    jsonl_files = list(logs_root.rglob("erboard_*.jsonl"))
    assert len(jsonl_files) == 1
    log_records = [
        json.loads(line)
        for line in jsonl_files[0].read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert log_records[0]["event"] == "run_start"
    assert log_records[0]["data"]["log_level"] == "DEBUG"
    assert log_records[-1]["event"] == "run_end"
    assert log_records[-1]["data"]["exit_code"] == 0
    assert any(r["level"] == "DEBUG" or r.get("event") == "agent_complete" for r in log_records)
    assert not list((logs_root / "_live").iterdir())

    # Verify erboard logs --path resolves the written log file cleanly
    path_res = run_erb_cli(
        ["logs", str(repo), "--path"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert path_res.returncode == 0
    assert path_res.stdout.strip() == str(jsonl_files[0])


# ---------------------------------------------------------------------------
# 2. Exit Code Matrix & Report Persistence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fail_on_threshold", "expected_code"),
    [
        ("critical", 1),
        ("high", 1),
        ("none", 0),
    ],
)
def test_exit_code_matrix_gate_fail_vs_pass(
    tmp_path: Path,
    fake_llm_planted: FakeLLMServer,
    fail_on_threshold: str,
    expected_code: int,
) -> None:
    """Verify --fail-on produces 1 on gate breach and 0 on gate pass, while persisting reports."""
    repo = copy_fixture("planted-issues", tmp_path)
    output_json = tmp_path / f"report_{fail_on_threshold}.json"

    res = run_erb_cli(
        [
            "--ollama",
            "review",
            str(repo),
            "-y",
            "--no-serve",
            "--fail-on",
            fail_on_threshold,
            "-o",
            str(output_json),
        ],
        base_dir=tmp_path,
        fake_llm_url=fake_llm_planted.base_url,
    )

    assert res.returncode == expected_code, f"Unexpected return code: {res.returncode}"

    # The -o JSON file must still be persisted even when the gate fails
    assert output_json.is_file(), f"Output report file {output_json} was not written"
    assert output_json.stat().st_size > 0

    # The HTML dashboard files in ERB_HOME must also be persisted on failure
    erb_home = tmp_path / "erb_home"
    reports_dir = erb_home / ".erboard" / "reports" / "planted-issues"
    assert (reports_dir / "report.html").is_file()
    assert (reports_dir / "main.js").is_file()


@pytest.mark.parametrize(
    ("invalid_args", "error_desc"),
    [
        (["--fail-on", "catastrophic"], "invalid_severity"),
        (["--profile", "nonexistent_profile"], "invalid_profile"),
        (["--skip", "nonexistent_agent_xyz"], "unknown_skip"),
        (["--skip", "repository-analyst"], "skipping_analyst"),
        (["--zdr", "--ollama"], "zdr_with_ollama"),
    ],
)
def test_config_errors_exit_code_2_with_zero_wire_requests(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    invalid_args: list[str],
    error_desc: str,
) -> None:
    """Verify configuration and parameter validation errors exit with code 2 and 0 requests."""
    repo = copy_fixture("clean-controls", tmp_path)

    cmd = ["review", str(repo), "-y", "--no-serve", *invalid_args]
    res = run_erb_cli(
        cmd,
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )

    assert res.returncode == 2, f"Expected exit code 2 for {error_desc}, got {res.returncode}"
    # Assert zero requests reached the wire
    assert len(fake_llm.recorded_requests) == 0


def test_missing_repo_path_exits_nonzero_without_traceback(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify missing repository path exits non-zero with clean message and no traceback."""
    res = run_erb_cli(
        ["review", "/path/that/definitely/does/not/exist", "-y", "--no-serve"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )

    assert res.returncode != 0
    assert "Traceback (most recent call last)" not in res.stderr
    assert len(fake_llm.recorded_requests) == 0


def test_unreachable_llm_exits_nonzero_with_diagnostic_without_traceback(
    tmp_path: Path,
) -> None:
    """Verify unreachable LLM provider exits non-zero with clean diagnostic and no traceback."""
    repo = copy_fixture("clean-controls", tmp_path)

    res = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve"],
        base_dir=tmp_path,
        fake_llm_url="http://127.0.0.1:9",  # Closed / unreachable port
        timeout=15.0,
    )

    assert res.returncode != 0
    assert "Traceback (most recent call last)" not in res.stderr


# ---------------------------------------------------------------------------
# 3. Real SIGINT Handling
# ---------------------------------------------------------------------------


def test_real_sigint_handling_persists_checkpoint(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify real SIGINT interrupts cleanly with code 130 and retains checkpoint."""
    repo = copy_fixture("clean-controls", tmp_path)
    output_file = tmp_path / "partial_output.json"

    hold_event = threading.Event()
    req_arrived = threading.Event()

    def hold_security(req: RecordedRequest) -> Reply | None:
        if req.detected_role == "security":
            req_arrived.set()
            hold_event.wait(timeout=10.0)
        return None

    fake_llm.overrides.append(hold_security)
    proc = spawn_erb_cli(
        [
            "--ollama",
            "review",
            str(repo),
            "-y",
            "--no-serve",
            "-o",
            str(output_file),
        ],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )

    try:
        assert req_arrived.wait(timeout=20.0), "Security request never reached server"

        # Deliver real SIGINT
        proc.send_signal(signal.SIGINT)
        stdout, stderr = proc.communicate(timeout=5.0)

        assert proc.returncode == 130
        assert "Traceback (most recent call last)" not in stderr
        assert stdout.strip() == ""
        assert not output_file.exists()  # Partial output file should not exist

        # Verify checkpoint exists and recorded earlier agents
        chk_file = (
            tmp_path / "erb_home" / ".erboard" / "reports" / "clean-controls" / "checkpoint.json"
        )
        assert chk_file.is_file(), "checkpoint.json was not created on interrupt"
        chk_data = json.loads(chk_file.read_text(encoding="utf-8"))
        assert "repository-analyst" in chk_data.get("completed_agents", {})

        # Verify diagnostic JSONL recorded run_end (130 / cancelled) and removed _live/ marker
        logs_root = tmp_path / "erb_home" / ".erboard" / "logs"
        live_dir = logs_root / "_live"
        assert not live_dir.exists() or list(live_dir.iterdir()) == []
        jsonl_files = sorted(logs_root.rglob("erboard_*.jsonl"))
        assert len(jsonl_files) == 1
        sigint_records = [
            json.loads(line)
            for line in jsonl_files[0].read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert sigint_records[0]["event"] == "run_start"
        assert sigint_records[-1]["event"] == "run_end"
        assert sigint_records[-1]["data"]["exit_code"] == 130
        assert sigint_records[-1]["data"]["status"] == "cancelled"

        # Release hold event and clear overrides
        hold_event.set()
        fake_llm.clear()

        # Follow-up run resumes and does not re-request repository-analyst
        res2 = run_erb_cli(
            ["--ollama", "review", str(repo), "-y", "--no-serve"],
            base_dir=tmp_path,
            fake_llm_url=fake_llm.base_url,
            timeout=20.0,
        )
        assert res2.returncode == 0
        roles_run_2 = [r.detected_role for r in fake_llm.recorded_requests]
        assert "repository analyst" not in roles_run_2

    finally:
        hold_event.set()
        if proc.poll() is None:
            proc.kill()


# ---------------------------------------------------------------------------
# 4. Partial Failure and Resume Workflow
# ---------------------------------------------------------------------------


def test_partial_failure_and_resume_workflow(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify agent failure retains checkpoint, and rerun retries only failed steps."""
    repo = copy_fixture("planted-issues", tmp_path)
    plant_findings(fake_llm)

    # Run 1: Make reliability agent fail with 500 error
    def fail_reliability(req: RecordedRequest) -> Reply | None:
        if req.detected_role == "reliability":
            return Reply.error(500, "Reliability agent crashed")
        return None

    fake_llm.overrides.append(fail_reliability)

    _ = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    # Run 1 completed with partial report; checkpoint.json is retained for the failed agent
    chk_file = tmp_path / "erb_home" / ".erboard" / "reports" / "planted-issues" / "checkpoint.json"
    assert chk_file.is_file(), "checkpoint.json must be retained on partial agent failure"
    chk_data = json.loads(chk_file.read_text(encoding="utf-8"))
    assert "reliability" not in chk_data.get("completed_agents", {})
    assert "security" in chk_data.get("completed_agents", {})

    # Clear fault and run 2 (resuming)
    fake_llm.clear()
    plant_findings(fake_llm)

    res2 = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res2.returncode in (0, 1)

    # Exactly reliability and review synthesis should hit the LLM on resume
    roles_called = fake_llm.roles_called()
    assert "reliability" in roles_called
    assert "review synthesis" in roles_called
    assert "security" not in roles_called
    assert "repository analyst" not in roles_called

    # Checkpoint must be deleted upon clean completion
    assert not chk_file.exists()


def test_fresh_flag_discards_checkpoint(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify --fresh flag discards any existing checkpoint and executes all agents."""
    repo = copy_fixture("clean-controls", tmp_path)

    # Create dummy checkpoint.json
    rep_dir = tmp_path / "erb_home" / ".erboard" / "reports" / "clean-controls"
    rep_dir.mkdir(parents=True, exist_ok=True)
    chk_file = rep_dir / "checkpoint.json"
    chk_file.write_text(json.dumps({"project_name": "clean-controls", "completed_agents": {}}))

    res = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve", "--fresh"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res.returncode == 0
    assert "repository analyst" in fake_llm.roles_called()


# ---------------------------------------------------------------------------
# 5. Synthesis LLM Failure and Deterministic Fallback
# ---------------------------------------------------------------------------


def test_synthesis_llm_failure_falls_back_and_rerun_retries_synthesis_only(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify synthesis failure falls back deterministically, retaining checkpoint."""
    repo = copy_fixture("planted-issues", tmp_path)
    plant_findings(fake_llm)
    fake_llm.synthesis_fails = True

    # Run 1: synthesis fails
    res1 = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve", "--fail-on", "critical"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )

    # Review still succeeds via deterministic synthesis fallback and policy gate triggers (code 1)
    assert res1.returncode == 1

    chk_file = tmp_path / "erb_home" / ".erboard" / "reports" / "planted-issues" / "checkpoint.json"
    assert chk_file.is_file(), "Checkpoint retained because synthesis used fallback"

    # Run 2: synthesis succeeds
    fake_llm.clear()
    plant_findings(fake_llm)
    fake_llm.synthesis_fails = False

    res2 = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve", "--fail-on", "critical"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res2.returncode == 1

    # Only review synthesis should hit the LLM (0 specialist agents)
    roles = fake_llm.roles_called()
    assert roles == ["review synthesis"]
    assert not chk_file.exists(), "Checkpoint deleted after clean synthesis completion"


# ---------------------------------------------------------------------------
# 6. Hiring Signals Workflow Isolation & Chunked Resume
# ---------------------------------------------------------------------------


def test_hiring_signals_isolation_and_artifacts(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify --hiring-signals generates dedicated artifacts without polluting standard reports."""
    repo = copy_fixture("clean-controls", tmp_path)

    # Plant a secret file in repo that MUST be excluded from context.md and LLM prompts
    secret_file = repo / ".env"
    secret_canary = "SUPER_SECRET_CANARY_KEY_XYZ_987"
    secret_file.write_text(f"API_SECRET={secret_canary}\n")

    res = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve", "--hiring-signals"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res.returncode == 0, f"Hiring signals run failed: {res.stderr}"

    # Verify only hiring signals role was requested
    assert fake_llm.roles_called() == ["hiring signals"]

    # Verify secret canary was never sent in any wire request body
    for req in fake_llm.recorded_requests:
        assert secret_canary not in req.user_prompt
        assert secret_canary not in json.dumps(req.json_body)

    # Verify artifacts
    reports_dir = tmp_path / "erb_home" / ".erboard" / "reports" / "clean-controls"
    assert (reports_dir / "hiring-signals-report.html").is_file()
    assert (reports_dir / "hiring-signals_manifest.json").is_file()
    assert (reports_dir / "portfolio.js").is_file()

    # Must NOT create standard review report or manifest
    assert not (reports_dir / "report.html").exists()
    assert not (reports_dir / "manifest.json").exists()


def test_chunked_hiring_signals_resume(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify multi-chunk hiring signals resume skips finished chunks and forwards signals."""
    repo_dir = tmp_path / "chunked_repo"
    repo_dir.mkdir(parents=True)

    # Create 6 files of 15,000 lines (~165KB each, below 200KB limit) to yield 3 chunks
    for i in range(6):
        (repo_dir / f"module_{i}.py").write_text(f"# module {i}\n" * 15000)

    # Run 1: Fail on chunk 2
    def fail_chunk_2(req: RecordedRequest) -> Reply | None:
        if "Chunk 2 of" in req.user_prompt or "Chunk 2" in req.user_prompt:
            return Reply.error(500, "Chunk 2 network failure")
        return None

    fake_llm.overrides.append(fail_chunk_2)

    res1 = run_erb_cli(
        ["--ollama", "review", str(repo_dir), "-y", "--no-serve", "--hiring-signals"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res1.returncode != 0

    # Assert chunk 1 succeeded and was recorded
    reports_dir = tmp_path / "erb_home" / ".erboard" / "reports" / "chunked_repo"
    chk_file = reports_dir / "hiring_signals_checkpoint.json"
    assert chk_file.is_file(), "hiring_signals_checkpoint.json must exist"

    # Run 2: Resume
    fake_llm.clear()

    res2 = run_erb_cli(
        ["--ollama", "review", str(repo_dir), "-y", "--no-serve", "--hiring-signals"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res2.returncode == 0

    # In Run 2, exactly chunks 2 and 3 should be sent (2 requests total; chunk 1 skipped)
    assert len(fake_llm.recorded_requests) == 2

    # Verify chunk 1 signals were forwarded into chunk 2's prompt
    chunk_2_prompt = fake_llm.recorded_requests[0].user_prompt
    assert "PREVIOUSLY IDENTIFIED SIGNALS IN EARLIER CHUNKS" in chunk_2_prompt

    # Checkpoint must be deleted upon full completion
    assert not chk_file.exists()


# ---------------------------------------------------------------------------
# 7. Subprocess E2E for `erboard logs` (--list, --copy, -f --raw)
# ---------------------------------------------------------------------------


def test_logs_list_and_copy_subprocess(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> None:
    """Verify `erboard logs . --list` and `erboard logs . --copy` end-to-end."""
    repo = copy_fixture("clean-controls", tmp_path)

    res = run_erb_cli(
        ["--ollama", "review", str(repo), "-y", "--no-serve"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert res.returncode == 0

    list_res = run_erb_cli(
        ["logs", str(repo), "--list"],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert list_res.returncode == 0
    assert "clean-controls" in list_res.stdout
    assert "completed" in list_res.stdout

    copy_dest = tmp_path / "bug_report_logs"
    copy_res = run_erb_cli(
        ["logs", str(repo), "--copy", str(copy_dest)],
        base_dir=tmp_path,
        fake_llm_url=fake_llm.base_url,
    )
    assert copy_res.returncode == 0
    copied_path = Path(copy_res.stdout.strip())
    assert copied_path.is_file()
    assert copied_path.parent == copy_dest


def test_logs_live_follow_subprocess_streams_and_exits_on_run_end(
    tmp_path: Path,
) -> None:
    """Verify `erboard logs . -f --raw` streams a concurrent live session and exits 0."""
    import subprocess
    import sys

    from erboard.logging import resolve_project_log_dir_name

    repo = tmp_path / "live_e2e_repo"
    repo.mkdir(parents=True)
    erb_home = tmp_path / "erb_home"
    logs_root = erb_home / ".erboard" / "logs"
    proj_dir_name = resolve_project_log_dir_name(repo)
    proj_dir = logs_root / proj_dir_name
    live_dir = logs_root / "_live"
    proj_dir.mkdir(parents=True, exist_ok=True)
    live_dir.mkdir(parents=True, exist_ok=True)

    log_stem = "erboard_20261128_160000_review_e2e001"
    log_path = proj_dir / f"{log_stem}.jsonl"
    ready_flag = tmp_path / "writer_ready.flag"
    continue_flag = tmp_path / "writer_continue.flag"

    writer_script = f"""
import json, os, pathlib, time
log_path = pathlib.Path({str(log_path)!r})
live_dir = pathlib.Path({str(live_dir)!r})
continue_flag = pathlib.Path({str(continue_flag)!r})
marker = live_dir / f"{proj_dir_name}--{log_stem}.pid{{os.getpid()}}"
start_rec = {{
    "ts": "2026-11-28T16:00:00.000Z",
    "level": "INFO",
    "run_id": "e2e001",
    "command": "review",
    "event": "run_start",
    "msg": "start",
    "data": {{
        "pid": os.getpid(),
        "project": "live_e2e_repo",
        "project_dir": {proj_dir_name!r},
    }},
}}
agent_rec = {{
    "ts": "2026-11-28T16:00:01.000Z",
    "level": "INFO",
    "run_id": "e2e001",
    "command": "review",
    "agent": "security",
    "event": "agent_complete",
    "msg": "security done",
}}
end_rec = {{
    "ts": "2026-11-28T16:00:02.000Z",
    "level": "INFO",
    "run_id": "e2e001",
    "command": "review",
    "event": "run_end",
    "msg": "done",
    "data": {{"exit_code": 0, "duration_seconds": 2.0, "status": "completed"}},
}}
with log_path.open("w", encoding="utf-8") as fh:
    fh.write(json.dumps(start_rec) + "\\n")
    fh.flush()
    marker.write_bytes(b"")
    pathlib.Path({str(ready_flag)!r}).write_text("ready", encoding="utf-8")
    deadline = time.monotonic() + 15.0
    while not continue_flag.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    fh.write(json.dumps(agent_rec) + "\\n")
    fh.flush()
    time.sleep(0.1)
    fh.write(json.dumps(end_rec) + "\\n")
    fh.flush()
try:
    marker.unlink()
except OSError:
    pass
"""
    writer_proc = subprocess.Popen([sys.executable, "-c", writer_script])
    follow_proc: subprocess.Popen[str] | None = None
    try:
        deadline = threading.Event()
        waited = 0.0
        while not ready_flag.exists() and waited < 5.0:
            deadline.wait(0.05)
            waited += 0.05
        assert ready_flag.exists(), "Concurrent writer process failed to initialize"

        follow_proc = spawn_erb_cli(
            ["logs", str(repo), "-f", "--raw"],
            base_dir=tmp_path,
        )
        assert follow_proc.stderr is not None
        header_seen = False
        stderr_lines: list[str] = []
        for line in follow_proc.stderr:
            stderr_lines.append(line)
            if "Following live session:" in line:
                header_seen = True
                break
        assert header_seen, f"Did not observe follow header on stderr: {''.join(stderr_lines)}"

        continue_flag.write_text("go", encoding="utf-8")
        stdout, stderr_rest = follow_proc.communicate(timeout=15.0)
        assert follow_proc.returncode == 0, f"stderr={''.join(stderr_lines)}{stderr_rest}"
        streamed = [json.loads(line) for line in stdout.splitlines() if line.strip()]
        events = [r.get("event") for r in streamed]
        assert events == ["run_start", "agent_complete", "run_end"]
    finally:
        continue_flag.write_text("go", encoding="utf-8")
        if follow_proc is not None and follow_proc.poll() is None:
            follow_proc.kill()
        writer_proc.wait(timeout=5.0)


# ---------------------------------------------------------------------------
# 8. Black-box `doctor --json` & removed `hello` subprocess checks
# ---------------------------------------------------------------------------


def test_doctor_json_and_hello_removed_subprocess(tmp_path: Path) -> None:
    """Verify `python -m erboard.cli doctor --json` emits pure JSON and `hello` exits 2."""
    import subprocess
    import sys

    from tests.support.cli import build_isolated_env

    env = build_isolated_env(
        tmp_path,
        extra_env={"ERB_GEMINI_API_KEY": "subproc-secret-gemini-key-5678"},
    )

    doc_proc = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "doctor", "--json"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    assert doc_proc.returncode == 0, f"stderr={doc_proc.stderr}"
    assert "subproc-secret-gemini-key-5678" not in doc_proc.stdout
    assert "subproc-secret-gemini-key" not in doc_proc.stdout
    data = json.loads(doc_proc.stdout)
    assert data["ok"] is True
    assert data["active_provider"] == "gemini"
    assert isinstance(data["checks"], list)

    hello_proc = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "hello"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    assert hello_proc.returncode == 2
    assert "No such command" in (hello_proc.stdout + hello_proc.stderr)
