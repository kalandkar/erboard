from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from evals.score import format_human_summary, score_review


def run_eval(
    *,
    fixture: str,
    provider: str = "gemini",
    model: str | None = None,
    runs: int = 3,
    output_dir: Path | None = None,
    expected_path: Path | None = None,
) -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parent.parent
    fixture_path = repo_root / "evals" / "fixtures" / fixture
    if not fixture_path.exists():
        raise FileNotFoundError(f"Fixture directory not found: {fixture_path}")

    if expected_path is None:
        expected_path = repo_root / "evals" / "expected" / f"{fixture}.json"
    if not expected_path.exists():
        raise FileNotFoundError(f"Expected file not found: {expected_path}")

    with open(expected_path, encoding="utf-8") as f:
        expected_data = json.load(f)

    if output_dir is None:
        output_dir = repo_root / "evals" / "results" / fixture / provider
    output_dir.mkdir(parents=True, exist_ok=True)

    provider_flag = f"--{provider.lower()}"
    base_cmd = ["uv", "run", "erboard", provider_flag]
    if model:
        base_cmd.extend(["--model", model])
    base_cmd.extend(["--format", "json", "review", str(fixture_path)])

    run_scores: list[dict[str, Any]] = []

    print("\n========================================================")
    print(f"Running Eval: {fixture}")
    print(f"Provider:     {provider}")
    print(f"Model:        {model or 'default'}")
    print(f"Runs:         {runs}")
    print(f"Command:      {' '.join(base_cmd)}")
    print("========================================================\n")

    for i in range(1, runs + 1):
        print(f"--- Run {i}/{runs} ---")
        proc = subprocess.run(
            base_cmd,
            capture_output=True,
            text=True,
            cwd=str(repo_root),
        )

        if proc.returncode not in (0, 1):
            print(f"Run {i} failed with exit code {proc.returncode}")
            print(f"Stderr:\n{proc.stderr}")
            print(f"Stdout:\n{proc.stdout}")
            raise RuntimeError(f"Run {i} failed: exit code {proc.returncode}")

        try:
            review_data = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            print(f"Run {i} failed to produce valid JSON:\n{proc.stdout}")
            raise RuntimeError(f"Invalid JSON from review in run {i}") from exc

        run_output_file = output_dir / f"review_run_{i}.json"
        with open(run_output_file, "w", encoding="utf-8") as f:
            json.dump(review_data, f, indent=2)

        score = score_review(review_data, expected_data)
        run_scores.append(score)
        print(format_human_summary(score))
        print()

    # Aggregate metrics across runs
    recalls = [s["recall"] for s in run_scores]
    false_claim_counts = [len(s["must_not_claim_violations"]) for s in run_scores]
    sev_violation_counts = [len(s["severity_violations"]) for s in run_scores]
    max_sev_counts = [len(s["max_severity_violations"]) for s in run_scores]
    durations = [s["duration_seconds"] for s in run_scores if s["duration_seconds"] is not None]
    tokens = [s["total_tokens"] for s in run_scores if s["total_tokens"] is not None]

    summary: dict[str, Any] = {
        "fixture": fixture,
        "provider": provider,
        "model": model,
        "runs": runs,
        "recall_range": [min(recalls), max(recalls)],
        "false_claim_count_range": [min(false_claim_counts), max(false_claim_counts)],
        "severity_violations_range": [min(sev_violation_counts), max(sev_violation_counts)],
        "max_severity_violations_range": [min(max_sev_counts), max(max_sev_counts)],
        "duration_range_seconds": [min(durations), max(durations)] if durations else [],
        "tokens_range": [min(tokens), max(tokens)] if tokens else [],
        "run_scores": run_scores,
    }

    print("\n========================================================")
    print("Aggregate Evaluation Summary:")
    print(f"  Recall range:                 {summary['recall_range']}")
    print(f"  False claim counts:           {summary['false_claim_count_range']}")
    print(f"  Severity violations range:    {summary['severity_violations_range']}")
    print(f"  Max severity violations:      {summary['max_severity_violations_range']}")
    if durations:
        d_min = summary["duration_range_seconds"][0]
        d_max = summary["duration_range_seconds"][1]
        print(f"  Duration range (s):           {d_min:.1f}s - {d_max:.1f}s")
    if tokens:
        print(f"  Total tokens range:           {summary['tokens_range']}")
    print("========================================================\n")

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run ERBoard evaluation suite against fixtures.",
    )
    parser.add_argument(
        "--fixture",
        required=True,
        help="Fixture name (e.g., planted-issues, clean-controls)",
    )
    parser.add_argument(
        "--provider",
        default="gemini",
        choices=["gemini", "openrouter", "ollama"],
        help="LLM provider",
    )
    parser.add_argument("--model", default=None, help="LLM model override")
    parser.add_argument("--runs", type=int, default=3, help="Number of runs to execute")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory for run results",
    )
    parser.add_argument(
        "--expected",
        type=Path,
        default=None,
        help="Custom expected JSON path",
    )

    args = parser.parse_args(argv)

    try:
        run_eval(
            fixture=args.fixture,
            provider=args.provider,
            model=args.model,
            runs=args.runs,
            output_dir=args.output_dir,
            expected_path=args.expected,
        )
        return 0
    except Exception as exc:
        print(f"Evaluation error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
