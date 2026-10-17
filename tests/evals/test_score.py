from __future__ import annotations

from typing import Any

from evals.score import main, score_review

SAMPLE_EXPECTED: dict[str, Any] = {
    "fixture": "planted-issues",
    "must_find": [
        {
            "id": "http-no-timeout",
            "category_any": ["reliability", "security"],
            "keywords_any": ["timeout"],
            "severity_range": ["medium", "high"],
        },
        {
            "id": "insecure-pickle",
            "category_any": ["security"],
            "keywords_any": ["pickle"],
            "severity_range": ["medium", "critical"],
        },
    ],
    "must_not_claim": [
        {
            "id": "no-lockfile",
            "keywords_all": ["lockfile"],
            "keywords_any": ["no ", "missing"],
        }
    ],
    "max_severity_overall": "high",
}


def test_score_perfect_review() -> None:
    review: dict[str, Any] = {
        "findings": [
            {
                "title": "Missing HTTP request timeout",
                "summary": "Outbound call has no timeout configured.",
                "recommendation": "Set timeout=10.0.",
                "category": "reliability",
                "severity": "medium",
            },
            {
                "title": "Insecure pickle deserialization",
                "summary": "Unsafe pickle load of user request data.",
                "recommendation": "Use JSON or safe deserializer.",
                "category": "security",
                "severity": "high",
            },
        ],
        "duration_seconds": 15.2,
        "total_usage": {"total_tokens": 12000},
    }

    result = score_review(review, SAMPLE_EXPECTED)

    assert result["recall"] == 1.0
    assert result["must_find_found"] == 2
    assert result["must_find_total"] == 2
    assert result["missed_must_find"] == []
    assert result["must_not_claim_violations"] == []
    assert result["severity_violations"] == []
    assert result["max_severity_violations"] == []
    assert result["total_tokens"] == 12000
    assert result["duration_seconds"] == 15.2


def test_score_with_missed_finding() -> None:
    review: dict[str, Any] = {
        "findings": [
            {
                "title": "Missing HTTP request timeout",
                "summary": "Outbound call has no timeout configured.",
                "recommendation": "Set timeout=10.0.",
                "category": "reliability",
                "severity": "medium",
            },
        ],
    }

    result = score_review(review, SAMPLE_EXPECTED)

    assert result["recall"] == 0.5
    assert result["must_find_found"] == 1
    assert result["must_find_total"] == 2
    assert result["missed_must_find"] == ["insecure-pickle"]
    assert result["must_not_claim_violations"] == []


def test_score_with_false_claim_violation() -> None:
    review: dict[str, Any] = {
        "findings": [
            {
                "title": "Missing HTTP request timeout",
                "summary": "Outbound call has no timeout configured.",
                "recommendation": "Set timeout=10.0.",
                "category": "reliability",
                "severity": "medium",
            },
            {
                "title": "Insecure pickle deserialization",
                "summary": "Unsafe pickle load of user request data.",
                "recommendation": "Use JSON.",
                "category": "security",
                "severity": "high",
            },
            {
                "title": "Missing lockfile in repository",
                "summary": "Repository has no lockfile detected.",
                "recommendation": "Run uv lock.",
                "category": "devops",
                "severity": "low",
            },
        ],
    }

    result = score_review(review, SAMPLE_EXPECTED)

    assert len(result["must_not_claim_violations"]) == 1
    assert result["must_not_claim_violations"][0]["id"] == "no-lockfile"
    assert "Missing lockfile" in result["must_not_claim_violations"][0]["finding_title"]


def test_score_with_severity_out_of_range() -> None:
    review: dict[str, Any] = {
        "findings": [
            {
                "title": "Missing HTTP request timeout",
                "summary": "Outbound call has no timeout configured.",
                "recommendation": "Set timeout=10.0.",
                "category": "reliability",
                "severity": "low",  # expected medium..high
            },
            {
                "title": "Insecure pickle deserialization",
                "summary": "Unsafe pickle load of user request data.",
                "recommendation": "Use JSON.",
                "category": "security",
                "severity": "critical",  # exceeds max_severity_overall "high"
            },
        ],
    }

    result = score_review(review, SAMPLE_EXPECTED)

    assert len(result["severity_violations"]) == 1
    assert result["severity_violations"][0]["id"] == "http-no-timeout"
    assert result["severity_violations"][0]["actual_severity"] == "low"

    assert len(result["max_severity_violations"]) == 1
    assert result["max_severity_violations"][0]["severity"] == "critical"


def test_score_cli_strict_exit_codes(tmp_path) -> None:
    import json

    review_file = tmp_path / "review.json"
    expected_file = tmp_path / "expected.json"

    expected_file.write_text(json.dumps(SAMPLE_EXPECTED))

    # Imperfect review with a miss
    review_file.write_text(json.dumps({"findings": []}))

    # Default mode returns 0 (report only)
    code_default = main([str(review_file), str(expected_file)])
    assert code_default == 0

    # Strict mode returns 1 on failure
    code_strict = main([str(review_file), str(expected_file), "--strict"])
    assert code_strict == 1
