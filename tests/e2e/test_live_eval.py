from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from evals.score import format_human_summary, score_review
from tests.support.cli import run_erb_cli

pytestmark = [pytest.mark.live_llm, pytest.mark.e2e]


def _has_live_credentials() -> tuple[bool, str, dict[str, str]]:
    """Check if any live LLM API keys or local running Ollama instance are accessible."""
    creds: dict[str, str] = {}
    if os.getenv("ERB_OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY"):
        key = os.getenv("ERB_OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY")
        if key:
            creds["ERB_OPENROUTER_API_KEY"] = key
            return True, "openrouter", creds

    if os.getenv("ERB_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY"):
        key = os.getenv("ERB_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")
        if key:
            creds["ERB_GEMINI_API_KEY"] = key
            return True, "gemini", creds

    if os.getenv("ERB_VERTEX_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT"):
        proj = os.getenv("ERB_VERTEX_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
        if proj:
            creds["ERB_VERTEX_PROJECT"] = proj
            return True, "vertex-ai", creds

    ollama_url = os.getenv("ERB_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    try:
        req = urllib.request.Request(f"{ollama_url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            if resp.status == 200:
                creds["ERB_OLLAMA_BASE_URL"] = ollama_url
                return True, "ollama", creds
    except (urllib.error.URLError, TimeoutError, OSError):
        pass

    return False, "none", creds


@pytest.fixture
def require_live_llm() -> tuple[str, dict[str, str]]:
    """Fixture ensuring live LLM provider is present, or skipping cleanly."""
    available, provider, creds = _has_live_credentials()
    if not available:
        pytest.skip(
            "Skipping live LLM test: no live API keys (Gemini, OpenRouter, Vertex) "
            "or running Ollama instance configured."
        )
    return provider, creds


def test_eval_scoring_logic_offline_contract() -> None:
    """Verify evaluation score_review logic across must_find, ranges, and must_not_claim."""
    expected_criteria = {
        "fixture": "test-eval",
        "must_find": [
            {
                "id": "sql-injection",
                "category_any": ["security"],
                "keywords_any": ["sql", "injection"],
                "severity_range": ["high", "critical"],
            },
            {
                "id": "missing-timeout",
                "category_any": ["reliability"],
                "keywords_any": ["timeout"],
                "severity_range": ["low", "high"],
            },
        ],
        "must_not_claim": [
            {
                "id": "hardcoded-secret",
                "keywords_any": ["api_key", "secret"],
            }
        ],
        "max_severity_overall": "critical",
    }

    # Case 1: Perfect review meeting all expected criteria
    valid_review = {
        "findings": [
            {
                "category": "security",
                "severity": "critical",
                "title": "SQL Injection in User Lookup",
                "summary": "Untrusted sql string concatenation allows injection.",
                "recommendation": "Use parameterized queries.",
            },
            {
                "category": "reliability",
                "severity": "medium",
                "title": "Missing HTTP Request Timeout",
                "summary": "Requests call lacks explicit timeout parameter.",
                "recommendation": "Pass timeout=10.0.",
            },
        ]
    }
    score1 = score_review(valid_review, expected_criteria)
    assert score1["recall"] == 1.0
    assert score1["missed_must_find"] == []
    assert score1["severity_violations"] == []
    assert score1["must_not_claim_violations"] == []

    # Case 2: Missed must-find item
    missing_review = {
        "findings": [valid_review["findings"][0]]  # Only SQL injection, missing timeout
    }
    score2 = score_review(missing_review, expected_criteria)
    assert score2["recall"] < 1.0
    assert "missing-timeout" in score2["missed_must_find"]

    # Case 3: Out of range severity violation
    out_of_range_review = {
        "findings": [
            {
                "category": "security",
                "severity": "low",  # Expected range: high to critical
                "title": "SQL Injection in User Lookup",
                "summary": "Untrusted sql string concatenation allows injection.",
                "recommendation": "Use parameterized queries.",
            },
            valid_review["findings"][1],
        ]
    }
    score3 = score_review(out_of_range_review, expected_criteria)
    assert len(score3["severity_violations"]) >= 1

    # Case 4: False positive (violating must_not_claim)
    fp_review = {
        "findings": [
            *valid_review["findings"],
            {
                "category": "security",
                "severity": "high",
                "title": "Hardcoded Secret Token",
                "summary": "Found secret api_key token in source code.",
                "recommendation": "Move to env vars.",
            },
        ]
    }
    score4 = score_review(fp_review, expected_criteria)
    assert len(score4["must_not_claim_violations"]) >= 1


def test_live_llm_planted_issues_evaluation(
    require_live_llm: tuple[str, dict[str, str]],
    tmp_path: Path,
) -> None:
    """Execute end-to-end review against planted-issues and score with live LLM when available."""
    provider, creds = require_live_llm
    target_repo = Path("evals/fixtures/planted-issues").resolve()
    assert target_repo.is_dir()

    provider_flag = f"--{provider}"
    res = run_erb_cli(
        [provider_flag, "review", str(target_repo), "-y", "--no-serve", "--profile", "quality"],
        base_dir=tmp_path,
        extra_env=creds,
        timeout=180.0,
    )
    assert res.returncode in (0, 1)

    # Locate generated report JSON
    erb_home = tmp_path / "erb_home"
    report_files = list(erb_home.glob(".erboard/reports/planted-issues/*_report_*.json"))
    assert report_files, f"No report files found in {erb_home}"

    report_data = json.loads(report_files[0].read_text(encoding="utf-8"))
    expected_path = Path("evals/expected/planted-issues.json")
    expected_data = json.loads(expected_path.read_text(encoding="utf-8"))

    score_result = score_review(report_data, expected_data)
    assert isinstance(score_result, dict)
    summary = format_human_summary(score_result)

    assert score_result["total_findings"] > 0, (
        f"Expected at least one finding from live LLM evaluation.\n{summary}"
    )
    assert score_result["must_find_total"] == len(expected_data.get("must_find", [])), (
        f"Unexpected must_find_total mismatch.\n{summary}"
    )
    assert score_result["recall"] > 0.0, (
        f"Live LLM missed all expected planted issues (recall={score_result['recall']}).\n{summary}"
    )
    assert score_result["must_not_claim_violations"] == [], (
        f"False-claim violations detected: {score_result['must_not_claim_violations']}\n{summary}"
    )
    assert score_result["severity_violations"] == [], (
        f"Severity range violations detected: {score_result['severity_violations']}\n{summary}"
    )
    assert score_result["max_severity_violations"] == [], (
        f"Max severity violations detected: {score_result['max_severity_violations']}\n{summary}"
    )
