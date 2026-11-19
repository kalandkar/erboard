from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SEVERITY_ORDER = {
    "info": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}


def _finding_text(finding: dict[str, Any]) -> str:
    title = finding.get("title", "")
    summary = finding.get("summary", "")
    recommendation = finding.get("recommendation", "")
    return f"{title} {summary} {recommendation}".lower()


def _is_severity_in_range(severity: str, expected_range: list[str]) -> bool:
    sev_val = SEVERITY_ORDER.get(severity.lower(), 0)
    min_val = SEVERITY_ORDER.get(expected_range[0].lower(), 0)
    max_val = SEVERITY_ORDER.get(expected_range[1].lower(), 4)
    return min_val <= sev_val <= max_val


def score_review(
    review_data: dict[str, Any],
    expected_data: dict[str, Any],
) -> dict[str, Any]:
    """Pure evaluation function assessing review findings against expected criteria."""
    findings: list[dict[str, Any]] = review_data.get("findings", [])
    must_find: list[dict[str, Any]] = expected_data.get("must_find", [])
    must_not_claim: list[dict[str, Any]] = expected_data.get("must_not_claim", [])
    max_severity_overall: str | None = expected_data.get("max_severity_overall")

    missed_must_find: list[str] = []
    severity_violations: list[dict[str, Any]] = []

    for item in must_find:
        item_id = item.get("id", "unknown")
        category_any = [c.lower() for c in item.get("category_any", [])]
        keywords_any = [k.lower() for k in item.get("keywords_any", [])]
        keywords_all = [k.lower() for k in item.get("keywords_all", [])]
        severity_range = item.get("severity_range")

        matched_findings: list[dict[str, Any]] = []
        for finding in findings:
            if category_any:
                cat = str(finding.get("category", "")).lower()
                if cat not in category_any:
                    continue

            text = _finding_text(finding)
            if keywords_all and not all(k in text for k in keywords_all):
                continue
            if keywords_any and not any(k in text for k in keywords_any):
                continue

            matched_findings.append(finding)

        if not matched_findings:
            missed_must_find.append(item_id)
        elif severity_range:
            for mf in matched_findings:
                actual_sev = str(mf.get("severity", "medium")).lower()
                if not _is_severity_in_range(actual_sev, severity_range):
                    severity_violations.append(
                        {
                            "id": item_id,
                            "finding_title": mf.get("title", ""),
                            "actual_severity": actual_sev,
                            "expected_range": severity_range,
                        }
                    )

    must_not_claim_violations: list[dict[str, Any]] = []
    for item in must_not_claim:
        item_id = item.get("id", "unknown")
        keywords_all = [k.lower() for k in item.get("keywords_all", [])]
        keywords_any = [k.lower() for k in item.get("keywords_any", [])]

        for finding in findings:
            text = _finding_text(finding)
            if keywords_all and not all(k in text for k in keywords_all):
                continue
            if keywords_any and not any(k in text for k in keywords_any):
                continue

            must_not_claim_violations.append(
                {
                    "id": item_id,
                    "finding_title": finding.get("title", ""),
                }
            )

    max_severity_violations: list[dict[str, Any]] = []
    if max_severity_overall:
        max_allowed_val = SEVERITY_ORDER.get(max_severity_overall.lower(), 4)
        for finding in findings:
            sev = str(finding.get("severity", "medium")).lower()
            if SEVERITY_ORDER.get(sev, 0) > max_allowed_val:
                max_severity_violations.append(
                    {
                        "finding_title": finding.get("title", ""),
                        "severity": sev,
                        "max_allowed": max_severity_overall,
                    }
                )

    must_find_total = len(must_find)
    must_find_found = must_find_total - len(missed_must_find)
    recall = (must_find_found / must_find_total) if must_find_total > 0 else 1.0

    total_tokens: int | None = None
    if "total_usage" in review_data and review_data["total_usage"]:
        total_tokens = review_data["total_usage"].get("total_tokens")
    elif "statistics" in review_data and review_data["statistics"]:
        total_tokens = review_data["statistics"].get("total_tokens")

    duration = review_data.get("duration_seconds")

    return {
        "fixture": expected_data.get("fixture", "unknown"),
        "total_findings": len(findings),
        "recall": round(recall, 4),
        "must_find_found": must_find_found,
        "must_find_total": must_find_total,
        "missed_must_find": missed_must_find,
        "must_not_claim_violations": must_not_claim_violations,
        "severity_violations": severity_violations,
        "max_severity_violations": max_severity_violations,
        "duration_seconds": duration,
        "total_tokens": total_tokens,
    }


def format_human_summary(score: dict[str, Any]) -> str:
    lines = [
        f"Fixture: {score.get('fixture')}",
        f"Findings count: {score.get('total_findings')}",
        (
            f"Recall: {score.get('recall')} "
            f"({score.get('must_find_found')}/{score.get('must_find_total')})"
        ),
    ]
    if score.get("missed_must_find"):
        lines.append(f"Missed: {', '.join(score['missed_must_find'])}")
    if score.get("must_not_claim_violations"):
        lines.append(
            f"False claims ({len(score['must_not_claim_violations'])}): "
            + ", ".join(v["id"] for v in score["must_not_claim_violations"])
        )
    if score.get("severity_violations"):
        lines.append(f"Severity range violations: {len(score['severity_violations'])}")
    if score.get("max_severity_violations"):
        lines.append(f"Max severity violations: {len(score['max_severity_violations'])}")
    if score.get("duration_seconds") is not None:
        lines.append(f"Duration: {score['duration_seconds']:.2f}s")
    if score.get("total_tokens") is not None:
        lines.append(f"Total tokens: {score['total_tokens']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score ERBoard review output against expected results.",
    )
    parser.add_argument("review", type=Path, help="Path to review.json")
    parser.add_argument("expected", type=Path, help="Path to expected.json")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on any violation or recall < 1.0",
    )

    args = parser.parse_args(argv)

    with open(args.review, encoding="utf-8") as f:
        review_data = json.load(f)

    with open(args.expected, encoding="utf-8") as f:
        expected_data = json.load(f)

    result = score_review(review_data, expected_data)
    print(format_human_summary(result))
    print("\n--- JSON Result ---")
    print(json.dumps(result, indent=2))

    if args.strict:
        has_failure = (
            result["recall"] < 1.0
            or len(result["must_not_claim_violations"]) > 0
            or len(result["severity_violations"]) > 0
            or len(result["max_severity_violations"]) > 0
        )
        if has_failure:
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
