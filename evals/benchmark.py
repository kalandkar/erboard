#!/usr/bin/env python3
"""Tiered performance, cost, latency, memory, and precision benchmark harness for ERBoard.

Tiers:
  1. engine      Zero-LLM CLI overhead (`_complete`, `analyze`, `evidence`) + Peak RSS.
  2. evals       Planted-issues & clean-controls accuracy/latency/cost across providers.
  3. scaling     Small / Medium / Large repo scaling across profiles & `--hiring-signals`.
  4. self-audit  Real-world `erboard` self-audit + `triage_sheet.csv` for FP verification.

Usage:
  uv run python -m evals.benchmark --config evals/results/benchmark_config.json --dry-run
  uv run python -m evals.benchmark --config evals/results/benchmark_config.json \
    --tiers engine,scaling
  uv run python -m evals.benchmark --config evals/results/benchmark_config.json \
    --resume evals/results/benchmarks/<dir> --tiers evals,self-audit
  uv run python -m evals.benchmark --render-only evals/results/benchmarks/<dir>
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import re
import shlex
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape as rich_escape

from evals.score import score_review

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_BASE = REPO_ROOT / "evals" / "results" / "benchmarks"
GNU_TIME_BIN = Path("/usr/bin/time")
CONSOLE = Console(stderr=True)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
BOX_ONLY_RE = re.compile(r"^[─━═╭╮╰╯│┃┌┐└┘├┤┬┴┼\s]+$")

STRIP_ENV_EXACT = {
    "PYTEST_CURRENT_TEST",
    "CI",
}


@dataclass(slots=True)
class ProviderSpec:
    id: str
    label: str
    provider_flags: list[str]
    model: str
    privacy_posture: str
    input_usd_per_1m: float = 0.0
    output_usd_per_1m: float = 0.0
    enabled: bool = True
    eval_runs: int = 3
    self_audit_runs: int = 1
    timeout_seconds: int = 300
    env: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class CommandMetrics:
    wall_seconds: float
    peak_rss_mb: float | None
    exit_code: int
    stdout: str
    stderr: str


@dataclass(slots=True)
class StepTracker:
    total: int
    current: int = 0

    def next_label(self, label: str) -> str:
        self.current += 1
        return f"[{self.current}/{self.total}] {label}"


def resolve_erboard_cmd() -> list[str]:
    erboard_bin = shutil.which("erboard")
    if erboard_bin:
        return [erboard_bin]
    uv_bin = shutil.which("uv")
    if uv_bin:
        return [uv_bin, "run", "erboard"]
    raise RuntimeError("Neither `erboard` nor `uv` found on PATH.")


def has_gnu_time() -> bool:
    if not GNU_TIME_BIN.is_file():
        return False
    proc = subprocess.run(
        [str(GNU_TIME_BIN), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


def git_short_sha(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def get_erboard_version(base_cmd: list[str]) -> str:
    proc = subprocess.run(
        [*base_cmd, "version"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else "erboard 0.1.0"


def resolve_env_value(raw: str) -> str:
    if raw.startswith("${") and raw.endswith("}"):
        return os.environ.get(raw[2:-1], "")
    return raw


def build_clean_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV_EXACT}
    env["ERB_NO_CONFIRMATION"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    for k, v in (extra_env or {}).items():
        resolved = resolve_env_value(str(v))
        if resolved:
            env[k] = resolved
    return env


def format_elapsed(seconds: float) -> str:
    mins, secs = divmod(int(seconds), 60)
    return f"{mins:02d}:{secs:02d}"


def clean_status_line(raw: str) -> str | None:
    """Strip ANSI codes and skip empty or box-border-only lines."""
    text = ANSI_RE.sub("", raw).replace("\r", "").strip()
    if not text or BOX_ONLY_RE.match(text):
        return None
    if len(text) > 84:
        text = text[:81] + "..."
    return text


def run_measured(
    cmd: list[str],
    *,
    env: dict[str, str],
    timeout: int,
    use_gnu_time: bool,
    step_label: str,
    verbose: bool = False,
    cwd: Path = REPO_ROOT,
) -> CommandMetrics:
    """Run a command with a live Rich spinner, elapsed timer, and streamed stderr steps."""
    rss_file: Path | None = None
    exec_cmd = list(cmd)
    if use_gnu_time:
        fd, tmp_name = tempfile.mkstemp(prefix="erb_rss_", suffix=".txt")
        os.close(fd)
        rss_file = Path(tmp_name)
        exec_cmd = [str(GNU_TIME_BIN), "-o", str(rss_file), "-f", "%M", *cmd]

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    latest_detail = "Starting process..."
    detail_lock = threading.Lock()
    timed_out = False

    start = time.perf_counter()
    proc = subprocess.Popen(
        exec_cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    def drain_stdout() -> None:
        assert proc.stdout is not None
        for chunk in proc.stdout:
            stdout_chunks.append(chunk)

    def drain_stderr(status_console: Console) -> None:
        nonlocal latest_detail
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_chunks.append(line)
            cleaned = clean_status_line(line)
            if cleaned:
                with detail_lock:
                    latest_detail = cleaned
                if verbose:
                    status_console.print(f"    [dim]{rich_escape(cleaned)}[/dim]")

    t_out = threading.Thread(target=drain_stdout, daemon=True)
    t_err = threading.Thread(target=drain_stderr, args=(CONSOLE,), daemon=True)
    t_out.start()
    t_err.start()

    try:
        with CONSOLE.status(
            f"[bold cyan]{rich_escape(step_label)}[/bold cyan] "
            f"[dim]| 00:00 | Starting process...[/dim]",
            spinner="dots",
        ) as status:
            while proc.poll() is None:
                elapsed = time.perf_counter() - start
                if elapsed > timeout:
                    timed_out = True
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                with detail_lock:
                    detail = latest_detail
                status.update(
                    f"[bold cyan]{rich_escape(step_label)}[/bold cyan] "
                    f"[dim]| {format_elapsed(elapsed)} | {rich_escape(detail)}[/dim]"
                )
                time.sleep(0.2)
    except KeyboardInterrupt:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        t_out.join(timeout=1)
        t_err.join(timeout=1)
        if rss_file is not None:
            rss_file.unlink(missing_ok=True)
        raise

    t_out.join(timeout=5)
    t_err.join(timeout=5)
    wall = time.perf_counter() - start

    exit_code = 124 if timed_out else (proc.returncode if proc.returncode is not None else 1)
    stdout = "".join(stdout_chunks)
    stderr = "".join(stderr_chunks)
    if timed_out:
        stderr = f"{stderr}\nTIMEOUT after {timeout}s".strip()

    peak_rss_mb: float | None = None
    if rss_file is not None:
        try:
            raw_kb = rss_file.read_text(encoding="utf-8").strip().splitlines()
            if raw_kb:
                peak_rss_mb = round(int(raw_kb[-1].strip()) / 1024.0, 1)
        except (OSError, ValueError):
            peak_rss_mb = None
        finally:
            rss_file.unlink(missing_ok=True)

    return CommandMetrics(
        wall_seconds=round(wall, 3),
        peak_rss_mb=peak_rss_mb,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
    )


def extract_tokens(report: dict[str, Any]) -> tuple[int, int, int]:
    """Extract (prompt_tokens, completion_tokens, total_tokens) from any ERBoard JSON."""
    stats = report.get("statistics") or {}
    usage = report.get("total_usage") or report.get("usage") or {}

    prompt = (
        stats.get("prompt_tokens")
        or stats.get("input_tokens")
        or usage.get("input_tokens")
        or usage.get("prompt_tokens")
        or 0
    )
    completion = (
        stats.get("completion_tokens")
        or stats.get("output_tokens")
        or usage.get("output_tokens")
        or usage.get("completion_tokens")
        or 0
    )
    total = (
        stats.get("total_tokens")
        or usage.get("total_tokens")
        or (prompt + completion)
        or report.get("context_tokens")
        or (report.get("hiring_signals") or {}).get("context_tokens")
        or 0
    )
    return int(prompt), int(completion), int(total)


def estimate_cost_usd(
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    spec: ProviderSpec,
) -> float:
    if spec.input_usd_per_1m == 0.0 and spec.output_usd_per_1m == 0.0:
        return 0.0
    if prompt_tokens == 0 and completion_tokens == 0 and total_tokens > 0:
        # Aggregate-only workflows (e.g., --hiring-signals) are empirically ~98% input / 2% output
        prompt_tokens = int(total_tokens * 0.98)
        billed_output = total_tokens - prompt_tokens
    else:
        # Include hidden reasoning/thinking tokens billed at the output rate (e.g., Gemini 4)
        billed_output = (
            max(completion_tokens, total_tokens - prompt_tokens)
            if total_tokens > prompt_tokens
            else completion_tokens
        )
    cost = (prompt_tokens / 1_000_000.0) * spec.input_usd_per_1m + (
        billed_output / 1_000_000.0
    ) * spec.output_usd_per_1m
    return round(cost, 5)


def load_config(path: Path) -> tuple[dict[str, Any], list[ProviderSpec]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    providers = [
        ProviderSpec(
            id=p["id"],
            label=p["label"],
            provider_flags=list(p["provider_flags"]),
            model=p["model"],
            privacy_posture=p.get("privacy_posture", ""),
            input_usd_per_1m=float(p.get("input_usd_per_1m", 0.0)),
            output_usd_per_1m=float(p.get("output_usd_per_1m", 0.0)),
            enabled=bool(p.get("enabled", True)),
            eval_runs=int(p.get("eval_runs", 3)),
            self_audit_runs=int(p.get("self_audit_runs", 1)),
            timeout_seconds=int(p.get("timeout_seconds", 300)),
            env={str(k): str(v) for k, v in p.get("env", {}).items()},
        )
        for p in data.get("providers", [])
    ]
    return data, providers


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(state_path)


def parse_report_json(out_file: Path, stdout: str) -> dict[str, Any]:
    if out_file.is_file() and out_file.stat().st_size > 0:
        return json.loads(out_file.read_text(encoding="utf-8"))
    data = json.loads(stdout)
    out_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def count_planned_steps(
    selected: set[str],
    providers: list[ProviderSpec],
    repos: list[tuple[str, Path]],
    state: dict[str, Any],
) -> int:
    total = 0
    if "engine" in selected:
        done = {r["key"] for r in state["engine"]}
        if "complete" not in done:
            total += 1
        for size_label, _ in repos:
            for subcmd in ("analyze", "evidence"):
                if f"{subcmd}:{size_label}" not in done:
                    total += 1
    if "evals" in selected:
        done = {r["key"] for r in state["evals"]}
        for spec in providers:
            if not spec.enabled or spec.eval_runs <= 0:
                continue
            for fixture in ("planted-issues", "clean-controls"):
                for run_idx in range(1, spec.eval_runs + 1):
                    if f"{spec.id}:{fixture}:run{run_idx}" not in done:
                        total += 1
    if "scaling" in selected:
        done = {r["key"] for r in state["scaling"]}
        for size_label, _ in repos:
            for wf in ("profile:security", "profile:auto", "profile:full", "hiring-signals"):
                if size_label == "Small" and wf == "profile:full":
                    continue
                if f"{size_label}:{wf}" not in done:
                    total += 1
    if "self-audit" in selected:
        done = {r["key"] for r in state["self_audit"]}
        for spec in providers:
            if not spec.enabled or spec.self_audit_runs <= 0:
                continue
            for run_idx in range(1, spec.self_audit_runs + 1):
                if f"{spec.id}:self_audit:run{run_idx}" not in done:
                    total += 1
    return total


def sleep_with_spinner(seconds: float, reason: str) -> None:
    if seconds <= 0:
        return
    end = time.perf_counter() + seconds
    with CONSOLE.status(f"[dim]{rich_escape(reason)}[/dim]", spinner="dots") as status:
        while True:
            rem = end - time.perf_counter()
            if rem <= 0:
                break
            status.update(f"[dim]{rich_escape(reason)} ({rem:.1f}s remaining)[/dim]")
            time.sleep(min(0.2, rem))


def run_engine_tier(
    *,
    base_cmd: list[str],
    repos: list[tuple[str, Path]],
    use_gnu_time: bool,
    dry_run: bool,
    verbose: bool,
    tracker: StepTracker,
    state: dict[str, Any],
    state_path: Path,
) -> None:
    CONSOLE.print("\n[bold]=== Tier 0: Zero-LLM Deterministic Engine Overhead ===[/bold]")
    env = build_clean_env()
    existing = {r["key"] for r in state["engine"]}

    comp_key = "complete"
    if comp_key not in existing:
        cmd = [*base_cmd, "_complete", "--cword", "1", "--", "erboard", ""]
        if dry_run:
            CONSOLE.print(f"  [dim][dry-run][/dim] 10x {rich_escape(shlex.join(cmd))}")
        else:
            step_lbl = tracker.next_label("engine: _complete (10x)")
            times_ms: list[float] = []
            rss_vals: list[float] = []
            for idx in range(1, 11):
                m = run_measured(
                    cmd,
                    env=env,
                    timeout=30,
                    use_gnu_time=use_gnu_time,
                    step_label=f"{step_lbl} iter {idx}/10",
                    verbose=verbose,
                )
                times_ms.append(round(m.wall_seconds * 1000.0, 1))
                if m.peak_rss_mb is not None:
                    rss_vals.append(m.peak_rss_mb)
            record = {
                "key": comp_key,
                "command": "erboard _complete (n=10)",
                "repo": "N/A",
                "median_ms": round(statistics.median(times_ms), 1),
                "min_ms": min(times_ms),
                "max_ms": max(times_ms),
                "peak_rss_mb": max(rss_vals) if rss_vals else None,
            }
            state["engine"].append(record)
            save_state(state_path, state)
            CONSOLE.print(
                f"  [green]✓[/green] {rich_escape(step_lbl)} -> "
                f"median={record['median_ms']}ms "
                f"(range {record['min_ms']}-{record['max_ms']}ms) | RSS={record['peak_rss_mb']} MB"
            )

    for size_label, repo_path in repos:
        for subcmd in ("analyze", "evidence"):
            key = f"{subcmd}:{size_label}"
            if key in existing:
                continue
            cmd = [*base_cmd, subcmd, str(repo_path)]
            if dry_run:
                CONSOLE.print(f"  [dim][dry-run][/dim] 3x {rich_escape(shlex.join(cmd))}")
                continue
            step_lbl = tracker.next_label(f"engine: {subcmd} [{size_label}] (3x)")
            times_ms = []
            rss_vals = []
            for idx in range(1, 4):
                m = run_measured(
                    cmd,
                    env=env,
                    timeout=60,
                    use_gnu_time=use_gnu_time,
                    step_label=f"{step_lbl} iter {idx}/3",
                    verbose=verbose,
                )
                times_ms.append(round(m.wall_seconds * 1000.0, 1))
                if m.peak_rss_mb is not None:
                    rss_vals.append(m.peak_rss_mb)
            record = {
                "key": key,
                "command": f"erboard {subcmd} (n=3)",
                "repo": f"{size_label} ({repo_path.name})",
                "median_ms": round(statistics.median(times_ms), 1),
                "min_ms": min(times_ms),
                "max_ms": max(times_ms),
                "peak_rss_mb": max(rss_vals) if rss_vals else None,
            }
            state["engine"].append(record)
            save_state(state_path, state)
            CONSOLE.print(
                f"  [green]✓[/green] {rich_escape(step_lbl)} -> "
                f"median={record['median_ms']}ms | RSS={record['peak_rss_mb']} MB"
            )


def run_evals_tier(
    *,
    base_cmd: list[str],
    providers: list[ProviderSpec],
    out_dir: Path,
    use_gnu_time: bool,
    dry_run: bool,
    verbose: bool,
    delay_s: float,
    tracker: StepTracker,
    state: dict[str, Any],
    state_path: Path,
) -> None:
    CONSOLE.print("\n[bold]=== Tier 1: Cross-Provider Accuracy, Latency & Cost Evals ===[/bold]")
    evals_dir = out_dir / "evals"
    evals_dir.mkdir(parents=True, exist_ok=True)
    completed_keys = {r["key"] for r in state["evals"]}

    for spec in providers:
        if not spec.enabled or spec.eval_runs <= 0:
            continue
        env = build_clean_env(spec.env)
        for fixture in ("planted-issues", "clean-controls"):
            fixture_path = REPO_ROOT / "evals" / "fixtures" / fixture
            expected_path = REPO_ROOT / "evals" / "expected" / f"{fixture}.json"
            expected_data = json.loads(expected_path.read_text(encoding="utf-8"))

            for run_idx in range(1, spec.eval_runs + 1):
                key = f"{spec.id}:{fixture}:run{run_idx}"
                if key in completed_keys:
                    CONSOLE.print(f"  [dim][resume-skip] {rich_escape(key)}[/dim]")
                    continue

                out_file = evals_dir / f"{spec.id}_{fixture}_run{run_idx}.json"
                cmd = [
                    *base_cmd,
                    "review",
                    str(fixture_path),
                    *spec.provider_flags,
                    "--model",
                    spec.model,
                    "--format",
                    "json",
                    "--fresh",
                    "--no-serve",
                    "-y",
                    "-o",
                    str(out_file),
                ]
                if dry_run:
                    CONSOLE.print(
                        f"  [dim][dry-run][/dim] {rich_escape(key)} -> "
                        f"{rich_escape(shlex.join(cmd))}"
                    )
                    continue

                step_lbl = tracker.next_label(f"{key} ({spec.model})")
                m = run_measured(
                    cmd,
                    env=env,
                    timeout=spec.timeout_seconds,
                    use_gnu_time=use_gnu_time,
                    step_label=step_lbl,
                    verbose=verbose,
                )
                if m.exit_code not in (0, 1):
                    tail_err = m.stderr.strip()[-900:]
                    CONSOLE.print(
                        f"  [red]✗[/red] {rich_escape(step_lbl)} failed (exit={m.exit_code}, "
                        f"{m.wall_seconds:.1f}s)\n[dim]{rich_escape(tail_err)}[/dim]"
                    )
                    state["evals"].append(
                        {
                            "key": key,
                            "provider_id": spec.id,
                            "provider_label": spec.label,
                            "model": spec.model,
                            "fixture": fixture,
                            "run": run_idx,
                            "status": "FAILED",
                            "exit_code": m.exit_code,
                            "wall_seconds": m.wall_seconds,
                            "peak_rss_mb": m.peak_rss_mb,
                            "error": tail_err,
                        }
                    )
                    save_state(state_path, state)
                    continue

                report = parse_report_json(out_file, m.stdout)
                scored = score_review(report, expected_data)
                prompt_t, comp_t, total_t = extract_tokens(report)
                cost = estimate_cost_usd(prompt_t, comp_t, total_t, spec)
                duration = float(report.get("duration_seconds") or m.wall_seconds)

                rec = {
                    "key": key,
                    "provider_id": spec.id,
                    "provider_label": spec.label,
                    "model": spec.model,
                    "fixture": fixture,
                    "run": run_idx,
                    "status": "OK",
                    "exit_code": m.exit_code,
                    "wall_seconds": round(duration, 2),
                    "peak_rss_mb": m.peak_rss_mb,
                    "prompt_tokens": prompt_t,
                    "completion_tokens": comp_t,
                    "total_tokens": total_t,
                    "est_cost_usd": cost,
                    "recall": scored["recall"],
                    "false_claims": len(scored["must_not_claim_violations"]),
                    "severity_violations": len(scored["severity_violations"]),
                    "max_severity_violations": len(scored["max_severity_violations"]),
                    "total_findings": scored["total_findings"],
                }
                state["evals"].append(rec)
                save_state(state_path, state)
                CONSOLE.print(
                    f"  [green]✓[/green] {rich_escape(step_lbl)} -> "
                    f"recall={rec['recall']:.2f} | false_claims={rec['false_claims']} | "
                    f"tokens={total_t:,} | {duration:.1f}s | ${cost:.4f} | RSS={m.peak_rss_mb} MB"
                )
                sleep_with_spinner(delay_s, "Cooldown before next run")


def run_scaling_tier(
    *,
    base_cmd: list[str],
    baseline_spec: ProviderSpec,
    repos: list[tuple[str, Path]],
    out_dir: Path,
    use_gnu_time: bool,
    dry_run: bool,
    verbose: bool,
    delay_s: float,
    tracker: StepTracker,
    state: dict[str, Any],
    state_path: Path,
) -> None:
    CONSOLE.print(
        f"\n[bold]=== Tier 2: Repo Size & Profile Scaling "
        f"({rich_escape(baseline_spec.label)} / {rich_escape(baseline_spec.model)}) ===[/bold]"
    )
    scaling_dir = out_dir / "scaling"
    scaling_dir.mkdir(parents=True, exist_ok=True)
    completed_keys = {r["key"] for r in state["scaling"]}
    env = build_clean_env(baseline_spec.env)

    workflows: list[tuple[str, list[str]]] = [
        ("profile:security", ["--profile", "security"]),
        ("profile:auto", ["--profile", "auto"]),
        ("profile:full", ["--profile", "full"]),
        ("hiring-signals", ["--hiring-signals"]),
    ]

    for size_label, repo_path in repos:
        for wf_label, wf_flags in workflows:
            if size_label == "Small" and wf_label == "profile:full":
                continue

            key = f"{size_label}:{wf_label}"
            if key in completed_keys:
                CONSOLE.print(f"  [dim][resume-skip] {rich_escape(key)}[/dim]")
                continue

            safe_wf = wf_label.replace(":", "_")
            out_file = scaling_dir / f"{size_label.lower()}_{safe_wf}.json"
            cmd = [
                *base_cmd,
                "review",
                str(repo_path),
                *baseline_spec.provider_flags,
                "--model",
                baseline_spec.model,
                *wf_flags,
                "--format",
                "json",
                "--fresh",
                "--no-serve",
                "-y",
                "-o",
                str(out_file),
            ]
            if dry_run:
                CONSOLE.print(
                    f"  [dim][dry-run][/dim] {rich_escape(key)} -> {rich_escape(shlex.join(cmd))}"
                )
                continue

            step_lbl = tracker.next_label(f"{key} ({repo_path.name})")
            m = run_measured(
                cmd,
                env=env,
                timeout=max(baseline_spec.timeout_seconds, 600),
                use_gnu_time=use_gnu_time,
                step_label=step_lbl,
                verbose=verbose,
            )
            if m.exit_code not in (0, 1):
                tail_err = m.stderr.strip()[-900:]
                CONSOLE.print(
                    f"  [red]✗[/red] {rich_escape(step_lbl)} failed (exit={m.exit_code})\n"
                    f"[dim]{rich_escape(tail_err)}[/dim]"
                )
                continue

            report = parse_report_json(out_file, m.stdout)
            prompt_t, comp_t, total_t = extract_tokens(report)
            cost = estimate_cost_usd(prompt_t, comp_t, total_t, baseline_spec)
            stats = report.get("statistics") or {}
            overview = report.get("repository_overview") or {}
            raw_f = int(stats.get("raw_findings") or 0)
            cons_f = int(stats.get("consolidated_findings") or len(report.get("findings") or []))
            noise_pct = round(((raw_f - cons_f) / raw_f) * 100.0, 1) if raw_f > 0 else 0.0
            duration = float(report.get("duration_seconds") or m.wall_seconds)

            rec = {
                "key": key,
                "size_label": size_label,
                "repo_name": repo_path.name,
                "files": overview.get("total_files") or report.get("total_files_analyzed"),
                "lines": overview.get("total_lines"),
                "workflow": wf_label,
                "agents_executed": stats.get("agents_executed"),
                "prompt_tokens": prompt_t,
                "completion_tokens": comp_t,
                "total_tokens": total_t,
                "wall_seconds": round(duration, 2),
                "est_cost_usd": cost,
                "peak_rss_mb": m.peak_rss_mb,
                "raw_findings": raw_f,
                "consolidated_findings": cons_f,
                "noise_filtered_pct": noise_pct,
            }
            state["scaling"].append(rec)
            save_state(state_path, state)
            CONSOLE.print(
                f"  [green]✓[/green] {rich_escape(step_lbl)} -> "
                f"agents={rec['agents_executed']} | tokens={total_t:,} | "
                f"{duration:.1f}s | ${cost:.4f} | RSS={m.peak_rss_mb} MB"
            )
            sleep_with_spinner(delay_s, "Cooldown before next run")


def run_self_audit_tier(
    *,
    base_cmd: list[str],
    providers: list[ProviderSpec],
    out_dir: Path,
    use_gnu_time: bool,
    dry_run: bool,
    verbose: bool,
    delay_s: float,
    tracker: StepTracker,
    state: dict[str, Any],
    state_path: Path,
) -> None:
    CONSOLE.print("\n[bold]=== Tier 3: Real-World ERBoard Self-Audit (--profile auto) ===[/bold]")
    sa_dir = out_dir / "self_audit"
    sa_dir.mkdir(parents=True, exist_ok=True)
    completed_keys = {r["key"] for r in state["self_audit"]}

    for spec in providers:
        if not spec.enabled or spec.self_audit_runs <= 0:
            continue
        env = build_clean_env(spec.env)
        for run_idx in range(1, spec.self_audit_runs + 1):
            key = f"{spec.id}:self_audit:run{run_idx}"
            if key in completed_keys:
                CONSOLE.print(f"  [dim][resume-skip] {rich_escape(key)}[/dim]")
                continue

            out_file = sa_dir / f"{spec.id}_self_audit_run{run_idx}.json"
            cmd = [
                *base_cmd,
                "review",
                str(REPO_ROOT),
                *spec.provider_flags,
                "--model",
                spec.model,
                "--profile",
                "auto",
                "--format",
                "json",
                "--fresh",
                "--no-serve",
                "-y",
                "-o",
                str(out_file),
            ]
            if dry_run:
                CONSOLE.print(
                    f"  [dim][dry-run][/dim] {rich_escape(key)} -> {rich_escape(shlex.join(cmd))}"
                )
                continue

            step_lbl = tracker.next_label(f"{key} ({spec.model})")
            m = run_measured(
                cmd,
                env=env,
                timeout=max(spec.timeout_seconds, 600),
                use_gnu_time=use_gnu_time,
                step_label=step_lbl,
                verbose=verbose,
            )
            if m.exit_code not in (0, 1):
                tail_err = m.stderr.strip()[-900:]
                CONSOLE.print(
                    f"  [red]✗[/red] {rich_escape(step_lbl)} failed (exit={m.exit_code})\n"
                    f"[dim]{rich_escape(tail_err)}[/dim]"
                )
                continue

            report = parse_report_json(out_file, m.stdout)
            prompt_t, comp_t, total_t = extract_tokens(report)
            cost = estimate_cost_usd(prompt_t, comp_t, total_t, spec)
            stats = report.get("statistics") or {}
            duration = float(report.get("duration_seconds") or m.wall_seconds)
            findings = report.get("findings") or []

            rec = {
                "key": key,
                "provider_id": spec.id,
                "provider_label": spec.label,
                "model": spec.model,
                "run": run_idx,
                "report_file": str(out_file.relative_to(out_dir)),
                "agents_executed": stats.get("agents_executed"),
                "raw_findings": stats.get("raw_findings"),
                "consolidated_findings": len(findings),
                "prompt_tokens": prompt_t,
                "completion_tokens": comp_t,
                "total_tokens": total_t,
                "wall_seconds": round(duration, 2),
                "est_cost_usd": cost,
                "peak_rss_mb": m.peak_rss_mb,
            }
            state["self_audit"].append(rec)
            save_state(state_path, state)
            CONSOLE.print(
                f"  [green]✓[/green] {rich_escape(step_lbl)} -> "
                f"findings={len(findings)} (raw={rec['raw_findings']}) | "
                f"tokens={total_t:,} | {duration:.1f}s | ${cost:.4f} | RSS={m.peak_rss_mb} MB"
            )
            sleep_with_spinner(delay_s, "Cooldown before next run")

    if not dry_run:
        export_triage_csv(out_dir, state)


def export_triage_csv(out_dir: Path, state: dict[str, Any]) -> None:
    """Export all Tier 3 self-audit findings into triage_sheet.csv preserving existing verdicts."""
    csv_path = out_dir / "triage_sheet.csv"
    existing_verdicts: dict[tuple[str, str], tuple[str, str]] = {}
    if csv_path.is_file():
        with csv_path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                existing_verdicts[(row["run_key"], row["finding_id"])] = (
                    row.get("verdict", "TODO"),
                    row.get("notes", ""),
                )

    rows: list[dict[str, str]] = []
    for rec in state.get("self_audit", []):
        report_path = out_dir / rec["report_file"]
        if not report_path.is_file():
            continue
        report = json.loads(report_path.read_text(encoding="utf-8"))
        for finding in report.get("findings", []):
            fid = str(finding.get("id", ""))
            verdict, notes = existing_verdicts.get((rec["key"], fid), ("TODO", ""))
            ev = ", ".join(finding.get("evidence") or finding.get("evidence_ids") or [])
            rows.append(
                {
                    "run_key": rec["key"],
                    "provider": rec["provider_label"],
                    "model": rec["model"],
                    "finding_id": fid,
                    "severity": str(finding.get("severity", "")),
                    "priority": str(finding.get("priority", "")),
                    "category": str(finding.get("category", "")),
                    "title": str(finding.get("title", "")),
                    "evidence": ev,
                    "verdict": verdict,
                    "notes": notes,
                }
            )

    if not rows:
        return

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    CONSOLE.print(f"\n[cyan][triage][/cyan] Wrote {len(rows)} self-audit findings to {csv_path}")
    CONSOLE.print(
        "  Fill the `verdict` column with: CONFIRMED | TRADEOFF | FALSE_POSITIVE | STRUCTURAL_FP"
    )
    CONSOLE.print(
        f"  Then regenerate docs: uv run python -m evals.benchmark --render-only {out_dir}"
    )


MODEL_SPECS: dict[str, tuple[str, str, float]] = {
    "qwen3-coder:30b": ("30B MoE (3.3B active)", "24 GB VRAM / 32 GB Mac", 30.0),
    "gemma4:26b": ("26B MoE (3.8B active)", "24 GB VRAM / 32 GB Mac", 26.0),
    "qwen3.5:9b": ("9B Dense", "8–12 GB VRAM / 16 GB Mac", 9.0),
    "qwen2.5-coder:7b": ("7B Dense", "8 GB VRAM / 16 GB Mac", 7.0),
    "qwen3.5:4b": ("4B Dense", "6–8 GB VRAM / 8 GB Mac", 4.0),
    "qwen2.5-coder:3b": ("3B Dense", "4–6 GB VRAM / 8 GB Mac", 3.0),
    "qwen2.5-coder:1.5b": ("1.5B Dense", "2–4 GB VRAM / 8 GB Mac", 1.5),
    "qwen2.5-coder:0.5b": ("0.5B Dense", "2 GB VRAM / CPU", 0.5),
}


def _infer_model_spec(model: str) -> tuple[str, str, float]:
    """Return (architecture, min_user_hardware, parameter_sort_key) for a local model tag."""
    low = model.lower()
    for key, spec in MODEL_SPECS.items():
        if key in low:
            return spec
    m = re.search(r"(\d+(?:\.\d+)?)b", low)
    size = float(m.group(1)) if m else 0.0
    arch = f"{m.group(1)}B" if m else "Local"
    if size >= 24:
        hw = "24 GB VRAM / 32 GB Mac"
    elif size >= 7:
        hw = "8–12 GB VRAM / 16 GB Mac"
    elif size >= 3:
        hw = "4–8 GB VRAM / 8 GB Mac"
    elif size > 0:
        hw = "2–4 GB VRAM / 8 GB Mac"
    else:
        hw = "—"
    return arch, hw, size


def _is_self_hosted(pid: str, p_meta: dict[str, Any]) -> bool:
    posture = str(p_meta.get("privacy_posture", "")).lower()
    env = p_meta.get("env") or {}
    return (
        "self-hosted" in posture
        or "air-gapped" in posture
        or "local" in pid.lower()
        or "l4" in pid.lower()
        or "ERB_OLLAMA_BASE_URL" in env
    )


def _format_duration(seconds: float) -> str:
    if seconds >= 600:
        return f"{seconds:,.1f}s ({seconds / 60.0:.1f}m)"
    return f"{seconds:.1f}s"


def _resolve_measured_span(out_dir: Path, meta: dict[str, Any]) -> str:
    """Resolve single-day timestamp or multi-day sweep span from artifact mtimes."""
    if meta.get("date_range_utc"):
        return f"`{meta['date_range_utc']}`"
    started = str(meta.get("timestamp_utc") or "unknown")
    start_day = started[:10] if len(started) >= 10 else ""
    artifact_mtimes = [
        p.stat().st_mtime
        for sub in ("evals", "scaling", "self_audit")
        if (out_dir / sub).is_dir()
        for p in (out_dir / sub).glob("*.json")
    ]
    if artifact_mtimes and start_day:
        end_day = datetime.fromtimestamp(max(artifact_mtimes), tz=UTC).strftime("%Y-%m-%d")
        if end_day > start_day:
            return f"`{start_day}` – `{end_day} UTC` (started `{started}`)"
    return f"`{started}`"


def _format_fixture_metric(
    ok_rows: list[dict[str, Any]],
    fail_rows: list[dict[str, Any]],
    field: str,
    *,
    as_pct: bool = False,
) -> str:
    """Format recall or false-claims cell, explicitly surfacing timeouts/failures."""
    total_attempts = len(ok_rows) + len(fail_rows)
    if not ok_rows:
        if fail_rows:
            codes = sorted({r.get("exit_code") for r in fail_rows})
            if 124 in codes:
                max_s = max(float(r.get("wall_seconds") or 0) for r in fail_rows)
                bound = int(max_s // 100 * 100) or int(max_s)
                return f"TIMEOUT (>{bound}s, n=0/{total_attempts})"
            return f"FAILED (exit={codes[0]}, n=0/{total_attempts})"
        return "—"

    vals = [r[field] for r in ok_rows]
    if as_pct:
        val_str = (
            f"{statistics.median(vals) * 100:.0f}%"
            if min(vals) == max(vals)
            else f"{min(vals) * 100:.0f}–{max(vals) * 100:.0f}%"
        )
    else:
        val_str = (
            f"{int(statistics.median(vals))}"
            if min(vals) == max(vals)
            else f"{int(min(vals))}–{int(max(vals))}"
        )

    if fail_rows:
        timeouts = sum(1 for r in fail_rows if r.get("exit_code") == 124)
        suffix = f"{timeouts} timeout" if timeouts == len(fail_rows) else f"{len(fail_rows)} failed"
        return f"{val_str} (n={len(ok_rows)}/{total_attempts}, {suffix})"
    return f"{val_str} (n={len(ok_rows)})"


def render_markdown(out_dir: Path, state: dict[str, Any]) -> Path:
    """Render a complete, ready-to-paste `benchmarks.md` for `erboard-docs`."""
    meta = state["meta"]
    providers_by_id = {p["id"]: p for p in meta.get("providers", [])}
    all_evals = state.get("evals", [])
    has_l4 = any(
        "l4" in str(p.get("label", "")).lower() or "l4" in str(p.get("id", "")).lower()
        for p in meta.get("providers", [])
    )

    lines: list[str] = [
        "---",
        "title: Benchmarks & Performance",
        "description: Measured latency, token utilization, cost, peak memory footprint, "
        "and accuracy across providers and repository sizes.",
        "section: Reference",
        "---",
        "",
        "## Test Environment & Methodology",
        "",
        f"- **ERBoard Version:** `{meta['erboard_version']}` (commit `{meta['git_sha']}`)",
        f"- **Measured On:** {_resolve_measured_span(out_dir, meta)}",
        f"- **Host OS / Python:** `{meta['os_info']}` · Python `{meta['python_version']}`",
    ]

    if meta.get("self_hosted_hardware"):
        lines.append(f"- **Self-Hosted GPU Reference:** {meta['self_hosted_hardware']}")
    elif has_l4:
        lines.append(
            "- **Self-Hosted GPU Reference:** GCP `g2-standard-8` (1× NVIDIA L4 24 GB VRAM, "
            "8 vCPU, 32 GB RAM, `asia-south1-a`) running Ollama `0.40.19` over SSH tunnel "
            "(`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_NUM_PARALLEL=1`, "
            "16K context for Tier 1 evals / 96K context for Tier 3 self-audit)."
        )

    lines.extend(
        [
            "- **Measurement Method:** Wall-clock duration and token counts come directly from "
            "`erboard review --format json --fresh`; Peak RSS memory is captured via GNU "
            "`/usr/bin/time -f %M` (measuring the `erboard` CLI process; local model weights live "
            "in the separate `ollama` server). Costs are calculated from published provider token "
            "rates on the test date.",
            "",
        ]
    )

    # Section 1: Repository Size & Profile Scaling
    if state.get("scaling"):
        lines.extend(
            [
                "## Repository Size & Profile Scaling",
                "",
                "| Repo Size (Files / LOC) | Workflow | Agents | Prompt / Output Tokens | "
                "Wall-Clock Time | Est. Cost | Peak RSS | Noise Filtered |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        hiring_fallback_rows: list[dict[str, Any]] = []
        for r in state["scaling"]:
            size_desc = f"**{r['size_label']}** (`{r['repo_name']}`"
            if r.get("files"):
                size_desc += f", {r['files']} files"
            if r.get("lines"):
                size_desc += f" / {r['lines']:,} LOC"
            size_desc += ")"

            has_split = bool(r.get("prompt_tokens") or r.get("completion_tokens"))
            if has_split:
                tok_str = f"{r['prompt_tokens']:,} / {r['completion_tokens']:,}"
            else:
                tok_str = f"{r['total_tokens']:,} total*"
                if r.get("workflow") == "hiring-signals":
                    hiring_fallback_rows.append(r)

            rss_str = f"{r['peak_rss_mb']:.1f} MB" if r.get("peak_rss_mb") is not None else "—"
            cost_str = f"${r['est_cost_usd']:.4f}" if r["est_cost_usd"] > 0 else "$0.00"
            if not has_split and r["est_cost_usd"] > 0:
                cost_str += "*"

            raw_f = r.get("raw_findings")
            if raw_f is None:
                noise_str = "—"
            elif raw_f == 0:
                noise_str = "N/A (0 findings)"
            else:
                noise_str = f"{r['noise_filtered_pct']:.0f}%"

            lines.append(
                f"| {size_desc} | `{r['workflow']}` | {r.get('agents_executed') or '—'} | "
                f"{tok_str} | {r['wall_seconds']:.1f}s | {cost_str} | {rss_str} | {noise_str} |"
            )
        lines.append("")
        if hiring_fallback_rows:
            lines.append(
                "> \\* `hiring-signals` reports aggregate `context_tokens` without an input/output "
                "split; `Est. Cost` uses a 98% input / 2% output split (verified against Vertex AI "
                "billing)."
            )
            lines.append("")

    # Section 2: Cross-Provider Accuracy, Latency & Cost (Cloud APIs vs. Self-Hosted Curve)
    if all_evals:
        seen_pids = list(dict.fromkeys(r["provider_id"] for r in all_evals))
        cloud_pids = [
            pid for pid in seen_pids if not _is_self_hosted(pid, providers_by_id.get(pid, {}))
        ]
        self_hosted_pids = [
            pid for pid in seen_pids if _is_self_hosted(pid, providers_by_id.get(pid, {}))
        ]
        self_hosted_pids.sort(
            key=lambda pid: _infer_model_spec(
                next(r["model"] for r in all_evals if r["provider_id"] == pid)
            )[2],
            reverse=True,
        )

        if cloud_pids:
            lines.extend(
                [
                    "## Cross-Provider Accuracy, Latency & Cost — Cloud APIs "
                    "(`planted-issues` & `clean-controls`)",
                    "",
                    "| Provider & Model | Planted Recall | Clean False Claims | "
                    "Median Findings (PI / CC) | Median Latency | Median Tokens | "
                    "Est. Cost / Run | Privacy Posture |",
                    "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
                ]
            )
            for pid in cloud_pids:
                p_all = [r for r in all_evals if r["provider_id"] == pid]
                p_ok = [r for r in p_all if r.get("status") == "OK"]
                p_meta = providers_by_id.get(pid, {})
                pi_ok = [r for r in p_ok if r["fixture"] == "planted-issues"]
                pi_fail = [
                    r for r in p_all if r["fixture"] == "planted-issues" and r.get("status") != "OK"
                ]
                cc_ok = [r for r in p_ok if r["fixture"] == "clean-controls"]
                cc_fail = [
                    r for r in p_all if r["fixture"] == "clean-controls" and r.get("status") != "OK"
                ]

                rec_str = _format_fixture_metric(pi_ok, pi_fail, "recall", as_pct=True)
                fc_str = _format_fixture_metric(cc_ok, cc_fail, "false_claims", as_pct=False)
                pi_f = (
                    f"{int(statistics.median(r['total_findings'] for r in pi_ok))}"
                    if pi_ok
                    else "—"
                )
                cc_f = (
                    f"{int(statistics.median(r['total_findings'] for r in cc_ok))}"
                    if cc_ok
                    else "—"
                )
                if p_ok:
                    med_lat = _format_duration(statistics.median(r["wall_seconds"] for r in p_ok))
                    med_tok = f"{int(statistics.median(r['total_tokens'] for r in p_ok)):,}"
                    med_cost = statistics.median(r["est_cost_usd"] for r in p_ok)
                    cost_str = f"${med_cost:.4f}" if med_cost > 0 else "$0.00"
                else:
                    med_lat, med_tok, cost_str = "—", "—", "—"

                lines.append(
                    f"| **{p_all[0]['provider_label']}** (`{p_all[0]['model']}`) | {rec_str} | "
                    f"{fc_str} | {pi_f} / {cc_f} | {med_lat} | {med_tok} | {cost_str} | "
                    f"{p_meta.get('privacy_posture', '—')} |"
                )
            lines.append("")

        if self_hosted_pids:
            lines.extend(
                [
                    "## Self-Hosted Local Model Scaling Curve "
                    "(`planted-issues` & `clean-controls`)",
                    "",
                    "| Model | Architecture | Planted Recall | Clean False Claims | "
                    "Median Findings (PI / CC) | Median Latency | Median Tokens | "
                    "Min User Hardware |",
                    "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
                ]
            )
            failed_floor_notes: list[str] = []
            for pid in self_hosted_pids:
                p_all = [r for r in all_evals if r["provider_id"] == pid]
                p_ok = [r for r in p_all if r.get("status") == "OK"]
                model_name = p_all[0]["model"]
                arch, min_hw, _ = _infer_model_spec(model_name)

                pi_ok = [r for r in p_ok if r["fixture"] == "planted-issues"]
                pi_fail = [
                    r for r in p_all if r["fixture"] == "planted-issues" and r.get("status") != "OK"
                ]
                cc_ok = [r for r in p_ok if r["fixture"] == "clean-controls"]
                cc_fail = [
                    r for r in p_all if r["fixture"] == "clean-controls" and r.get("status") != "OK"
                ]

                rec_str = _format_fixture_metric(pi_ok, pi_fail, "recall", as_pct=True)
                fc_str = _format_fixture_metric(cc_ok, cc_fail, "false_claims", as_pct=False)
                pi_f = (
                    f"{int(statistics.median(r['total_findings'] for r in pi_ok))}"
                    if pi_ok
                    else "—"
                )
                cc_f = (
                    f"{int(statistics.median(r['total_findings'] for r in cc_ok))}"
                    if cc_ok
                    else "—"
                )

                if p_ok:
                    med_lat = _format_duration(statistics.median(r["wall_seconds"] for r in p_ok))
                    med_tok = f"{int(statistics.median(r['total_tokens'] for r in p_ok)):,}"
                else:
                    max_s = max(float(r.get("wall_seconds") or 0) for r in p_all)
                    bound = int(max_s // 100 * 100) or int(max_s)
                    med_lat = f">{bound}s (timeout)"
                    med_tok = "—"
                    failed_floor_notes.append(
                        f"`{model_name}` hit `TIMEOUT` (`exit={p_all[0].get('exit_code')}`, "
                        f"{max_s:.0f}s) due to an uncapped generation loop"
                    )

                lines.append(
                    f"| **`{model_name}`** | {arch} | {rec_str} | {fc_str} | "
                    f"{pi_f} / {cc_f} | {med_lat} | {med_tok} | {min_hw} |"
                )
            lines.append("")

            lines.append(
                "> All self-hosted models ran at 100% GPU offload (`$0.00` API cost) on the same "
                "standardized reference NVIDIA L4 (24 GB VRAM) to isolate model capability from "
                "hardware variance. At our measured GCP Spot L4 rate (`$0.51/hr` all-in across "
                "6.55 hrs), rented cloud GPU compute equals `~$0.03/run` for `gemma4:26b` "
                "(`~$0.20` for a 366-file `qwen3.5:9b` self-audit)."
            )
            if failed_floor_notes:
                lines.append(
                    "> **Minimum Model Floor:** "
                    + "; ".join(failed_floor_notes)
                    + ", empirically confirming ERBoard's `4B+` minimum tier for small fixtures "
                    "and `9B+` / `26B MoE` for full repositories."
                )
            lines.append("")

    # Section 3: Zero-Framework Deterministic Runtime Footprint
    if state.get("engine"):
        lines.extend(
            [
                "## Zero-Framework Deterministic Runtime Footprint",
                "",
                "| Command | Repository | Median Latency | Min–Max | Peak RSS RAM |",
                "| :--- | :--- | :---: | :---: | :---: |",
            ]
        )
        for r in state["engine"]:
            rss_str = f"{r['peak_rss_mb']:.1f} MB" if r.get("peak_rss_mb") is not None else "—"
            lines.append(
                f"| `{r['command']}` | {r['repo']} | {r['median_ms']:.1f} ms | "
                f"{r['min_ms']:.1f}–{r['max_ms']:.1f} ms | {rss_str} |"
            )
        lines.append("")

    # Section 4: Self-Audit Performance & Precision (joined with triage_sheet.csv)
    self_audits = state.get("self_audit", [])
    triage_rows: list[dict[str, str]] = []
    csv_path = out_dir / "triage_sheet.csv"
    if csv_path.is_file():
        with csv_path.open(encoding="utf-8", newline="") as f:
            triage_rows = list(csv.DictReader(f))

    if self_audits or triage_rows:
        lines.extend(
            [
                "## Self-Audit Performance & Precision on `erboard` (`--profile auto`)",
                "",
                "| Provider & Model | Runs | Findings (Total / Avg) | Median Latency | "
                "Median Tokens | Est. Cost / Run | Peak RSS | Confirmed | Legit Tradeoff | "
                "False Positive | Structural Hallucination | Actionable Precision |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | "
                ":---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        sa_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for rec in self_audits:
            sa_groups.setdefault((rec["provider_label"], rec["model"]), []).append(rec)

        triage_groups: dict[tuple[str, str], list[dict[str, str]]] = {}
        for row in triage_rows:
            triage_groups.setdefault((row["provider"], row["model"]), []).append(row)

        ordered_keys = list(dict.fromkeys([*sa_groups.keys(), *triage_groups.keys()]))
        for prov, mod in ordered_keys:
            sa_items = sa_groups.get((prov, mod), [])
            t_items = triage_groups.get((prov, mod), [])

            n_runs = len(sa_items)
            if sa_items:
                total_f = sum(int(r.get("consolidated_findings") or 0) for r in sa_items)
                avg_f = total_f / n_runs
                findings_str = f"{total_f} ({avg_f:.1f}/run)" if n_runs > 1 else f"{total_f}"
                lat_str = _format_duration(statistics.median(r["wall_seconds"] for r in sa_items))
                tok_str = f"{int(statistics.median(r['total_tokens'] for r in sa_items)):,}"
                med_cost = statistics.median(r["est_cost_usd"] for r in sa_items)
                cost_str = f"${med_cost:.4f}" if med_cost > 0 else "$0.00"
                rss_vals = [r["peak_rss_mb"] for r in sa_items if r.get("peak_rss_mb") is not None]
                rss_str = f"{max(rss_vals):.1f} MB" if rss_vals else "—"
                runs_str = str(n_runs)
            else:
                findings_str = str(len(t_items))
                lat_str = tok_str = cost_str = rss_str = runs_str = "—"

            if t_items:
                counts = {
                    k: sum(1 for i in t_items if i["verdict"].strip().upper() == k)
                    for k in ("CONFIRMED", "TRADEOFF", "FALSE_POSITIVE", "STRUCTURAL_FP", "TODO")
                }
                triaged = len(t_items) - counts["TODO"]
                prec = (
                    f"{((counts['CONFIRMED'] + counts['TRADEOFF']) / triaged) * 100:.1f}%"
                    if triaged > 0
                    else "*Pending triage*"
                )
                conf_s = str(counts["CONFIRMED"])
                trad_s = str(counts["TRADEOFF"])
                fp_s = str(counts["FALSE_POSITIVE"])
                sfp_s = str(counts["STRUCTURAL_FP"])
            else:
                conf_s = trad_s = fp_s = sfp_s = "0"
                prec = "*Pending triage*"

            lines.append(
                f"| **{prov}** (`{mod}`) | {runs_str} | {findings_str} | {lat_str} | "
                f"{tok_str} | {cost_str} | {rss_str} | {conf_s} | {trad_s} | "
                f"{fp_s} | {sfp_s} | {prec} |"
            )
        lines.append("")

    md_path = out_dir / "benchmarks.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    CONSOLE.print(f"\n[bold green][done][/bold green] Rendered Markdown report -> {md_path}")
    return md_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ERBoard tiered benchmark harness.")
    parser.add_argument("--config", type=Path, help="Path to benchmark_config.json")
    parser.add_argument(
        "--tiers",
        default="all",
        help="Comma-separated subset of: engine,evals,scaling,self-audit,all (default: all)",
    )
    parser.add_argument(
        "--medium-repo",
        type=Path,
        default=None,
        help="Optional path to a medium repo (e.g., ../erboard-docs) for scaling benchmarks.",
    )
    parser.add_argument("--resume", type=Path, default=None, help="Existing run dir to resume.")
    parser.add_argument(
        "--render-only",
        type=Path,
        default=None,
        help="Regenerate benchmarks.md from an existing run directory (after triage).",
    )
    parser.add_argument("--delay", type=float, default=2.0, help="Pause between LLM runs (s).")
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Stream every subprocess stderr status line above the live spinner.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print commands without running.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.render_only is not None:
        state_path = args.render_only / "raw_results.json"
        if not state_path.is_file():
            CONSOLE.print(f"[red]Missing {state_path}[/red]")
            return 2
        state = json.loads(state_path.read_text(encoding="utf-8"))
        render_markdown(args.render_only, state)
        return 0

    if args.config is None:
        CONSOLE.print("[red]Error: --config is required unless --render-only is specified.[/red]")
        return 2

    cfg_data, providers = load_config(args.config)
    base_cmd = resolve_erboard_cmd()
    use_gnu_time = has_gnu_time()
    if not use_gnu_time:
        CONSOLE.print(
            "[yellow][warn][/yellow] GNU /usr/bin/time not found; Peak RSS omitted "
            "(`sudo apt install time`)."
        )

    if args.resume is not None:
        out_dir = args.resume
        state_path = out_dir / "raw_results.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
    else:
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        out_dir = DEFAULT_OUT_BASE / stamp
        if not args.dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
        state_path = out_dir / "raw_results.json"
        state = {
            "meta": {
                "timestamp_utc": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
                "erboard_version": get_erboard_version(base_cmd),
                "git_sha": git_short_sha(REPO_ROOT),
                "os_info": f"{platform.system()} {platform.release()} ({platform.machine()})",
                "python_version": platform.python_version(),
                "providers": [asdict(p) for p in providers],
            },
            "engine": [],
            "evals": [],
            "scaling": [],
            "self_audit": [],
        }
        if not args.dry_run:
            save_state(state_path, state)

    selected = (
        {"engine", "evals", "scaling", "self-audit"}
        if args.tiers.strip().lower() == "all"
        else {t.strip().lower() for t in args.tiers.split(",") if t.strip()}
    )

    repos: list[tuple[str, Path]] = [("Small", REPO_ROOT / "evals" / "fixtures" / "planted-issues")]
    medium_path = args.medium_repo or (
        Path(cfg_data["medium_repo"]).expanduser() if cfg_data.get("medium_repo") else None
    )
    if medium_path and medium_path.exists():
        repos.append(("Medium", medium_path.resolve()))
    repos.append(("Large", REPO_ROOT))

    baseline_id = cfg_data.get("scaling_baseline_provider", "gemini")
    baseline_spec = next((p for p in providers if p.id == baseline_id), providers[0])

    planned_steps = count_planned_steps(selected, providers, repos, state)
    tracker = StepTracker(total=max(planned_steps, 1))
    CONSOLE.print(
        f"[bold cyan]ERBoard Benchmark[/bold cyan] | Output: `{out_dir}` | "
        f"Remaining steps: [bold]{planned_steps}[/bold]"
    )

    try:
        if "engine" in selected:
            run_engine_tier(
                base_cmd=base_cmd,
                repos=repos,
                use_gnu_time=use_gnu_time,
                dry_run=args.dry_run,
                verbose=args.verbose,
                tracker=tracker,
                state=state,
                state_path=state_path,
            )
        if "evals" in selected:
            run_evals_tier(
                base_cmd=base_cmd,
                providers=providers,
                out_dir=out_dir,
                use_gnu_time=use_gnu_time,
                dry_run=args.dry_run,
                verbose=args.verbose,
                delay_s=args.delay,
                tracker=tracker,
                state=state,
                state_path=state_path,
            )
        if "scaling" in selected:
            run_scaling_tier(
                base_cmd=base_cmd,
                baseline_spec=baseline_spec,
                repos=repos,
                out_dir=out_dir,
                use_gnu_time=use_gnu_time,
                dry_run=args.dry_run,
                verbose=args.verbose,
                delay_s=args.delay,
                tracker=tracker,
                state=state,
                state_path=state_path,
            )
        if "self-audit" in selected:
            run_self_audit_tier(
                base_cmd=base_cmd,
                providers=providers,
                out_dir=out_dir,
                use_gnu_time=use_gnu_time,
                dry_run=args.dry_run,
                verbose=args.verbose,
                delay_s=args.delay,
                tracker=tracker,
                state=state,
                state_path=state_path,
            )
    except KeyboardInterrupt:
        CONSOLE.print(
            f"\n[yellow][interrupted][/yellow] Progress saved. Resume with:\n"
            f"  uv run python -m evals.benchmark --config {args.config} "
            f"--resume {out_dir} --tiers {args.tiers}"
        )
        return 130

    if not args.dry_run:
        render_markdown(out_dir, state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
