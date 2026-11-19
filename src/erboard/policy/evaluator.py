from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from erboard.policy.models import FailureThreshold, PolicyResult, ReviewPolicy

SEVERITY_LEVELS: dict[str, int] = {
    "info": 1,
    "low": 2,
    "medium": 3,
    "high": 4,
    "critical": 5,
}

THRESHOLD_LEVELS: dict[FailureThreshold, int] = {
    FailureThreshold.INFO: 1,
    FailureThreshold.LOW: 2,
    FailureThreshold.MEDIUM: 3,
    FailureThreshold.HIGH: 4,
    FailureThreshold.CRITICAL: 5,
}


def _get_severity_level(finding: Any) -> int:
    """Extract numeric severity rank for a finding."""
    severity = getattr(finding, "severity", None)
    if severity is None:
        return 0
    if hasattr(severity, "value"):
        sev_str = str(severity.value).lower()
    else:
        sev_str = str(severity).lower()
    return SEVERITY_LEVELS.get(sev_str, 0)


def _extract_finding_id(finding: Any) -> str:
    """Extract a stable identifier string from a finding."""
    if getattr(finding, "id", None):
        return str(finding.id)
    if getattr(finding, "finding_ids", None):
        ids = finding.finding_ids
        if isinstance(ids, list) and ids:
            return str(ids[0])
    if getattr(finding, "title", None):
        return str(finding.title)
    return str(finding)


class ReviewPolicyEvaluator:
    """Deterministic, non-AI evaluator for review findings against policy thresholds."""

    def evaluate(
        self,
        findings: Sequence[Any],
        policy: ReviewPolicy,
    ) -> PolicyResult:
        """Evaluate findings against configured policy threshold."""
        if policy.fail_on == FailureThreshold.NONE:
            return PolicyResult(
                passed=True,
                threshold=policy.fail_on,
                fail_on=policy.fail_on,
                matching_finding_ids=[],
                message="Policy passed: no failure threshold configured.",
            )

        threshold_level = THRESHOLD_LEVELS.get(policy.fail_on, 999)

        matching_findings = [f for f in findings if _get_severity_level(f) >= threshold_level]

        matching_ids: list[str] = []
        for f in matching_findings:
            fid = _extract_finding_id(f)
            if fid not in matching_ids:
                matching_ids.append(fid)

        passed = len(matching_findings) == 0

        if passed:
            message = (
                f"Policy passed: 0 findings meet or exceed the "
                f"{policy.fail_on.value.upper()} threshold."
            )
        else:
            count = len(matching_findings)
            word = "finding" if count == 1 else "findings"
            message = (
                f"Policy failed: {count} {word} meet or exceed the "
                f"{policy.fail_on.value.upper()} threshold."
            )

        return PolicyResult(
            passed=passed,
            threshold=policy.fail_on,
            fail_on=policy.fail_on,
            matching_finding_ids=matching_ids,
            message=message,
        )
