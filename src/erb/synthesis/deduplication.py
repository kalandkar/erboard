from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence

from erb.core.findings import FindingCategory, FindingSeverity
from erb.synthesis.models import ReviewSynthesis, ReviewTheme, SourceFinding, SynthesizedFinding

SEVERITY_ORDER: dict[FindingSeverity, int] = {
    FindingSeverity.CRITICAL: 5,
    FindingSeverity.HIGH: 4,
    FindingSeverity.MEDIUM: 3,
    FindingSeverity.LOW: 2,
    FindingSeverity.INFO: 1,
}


def normalize_title(title: str) -> str:
    """Normalize a finding title for deterministic duplicate detection."""
    cleaned = re.sub(r"[^\w\s]", "", title.casefold())
    return " ".join(cleaned.split())


def finding_key(finding: SourceFinding) -> tuple[FindingCategory, str, tuple[str, ...]]:
    """Return a deterministic composite identity key for a finding."""
    evidence_ids = tuple(sorted(finding.evidence_ids))
    return (
        finding.category,
        normalize_title(finding.title),
        evidence_ids,
    )


def deduplicate_findings(
    findings: Sequence[SourceFinding],
) -> tuple[list[list[SourceFinding]], dict[str, list[str]]]:
    """Group duplicate findings deterministically.

    Returns:
        A tuple of:
        - groups: list of SourceFinding lists (each list contains identical findings).
        - alias_map: dict mapping each source finding ID to all IDs in its duplicate group.
    """
    groups_by_key: dict[
        tuple[FindingCategory, str, tuple[str, ...]],
        list[SourceFinding],
    ] = defaultdict(list)

    for finding in findings:
        key = finding_key(finding)
        groups_by_key[key].append(finding)

    groups = list(groups_by_key.values())
    alias_map: dict[str, list[str]] = {}

    for group in groups:
        all_ids = [f.id for f in group]
        for f in group:
            alias_map[f.id] = all_ids

    return groups, alias_map


def synthesize_deterministically(
    findings: Sequence[SourceFinding],
) -> ReviewSynthesis:
    """Produce a deterministic review synthesis without calling an LLM."""
    if not findings:
        return ReviewSynthesis(
            findings=[],
            themes=[],
            executive_summary="No actionable findings were produced by the review specialists.",
        )

    groups, _ = deduplicate_findings(findings)
    synthesized_findings: list[SynthesizedFinding] = []

    for group in groups:
        primary = group[0]
        finding_ids = [f.id for f in group]
        highest_severity = max(
            (f.severity for f in group),
            key=lambda s: SEVERITY_ORDER.get(s, 0),
        )
        combined_evidence = sorted(
            list(
                {ev for f in group for ev in f.evidence_ids},
            ),
        )

        synthesized_findings.append(
            SynthesizedFinding(
                finding_ids=finding_ids,
                title=primary.title,
                summary=primary.description,
                impact=primary.impact,
                recommendation=primary.recommendation,
                category=primary.category,
                severity=highest_severity,
                evidence_ids=combined_evidence,
            ),
        )

    # Cross-cutting themes grouped by category
    findings_by_category: dict[FindingCategory, list[str]] = defaultdict(list)
    for finding in synthesized_findings:
        findings_by_category[finding.category].extend(finding.finding_ids)

    themes: list[ReviewTheme] = []
    for category, fids in findings_by_category.items():
        cat_title = category.value.replace("_", " ").replace("-", " ").title()
        themes.append(
            ReviewTheme(
                title=f"{cat_title} Consistency",
                summary=f"Findings related to {cat_title.lower()} patterns across the codebase.",
                finding_ids=fids,
            ),
        )

    total_findings = len(findings)
    consolidated_count = len(synthesized_findings)
    exec_summary = (
        f"Consolidated {total_findings} specialist findings into "
        f"{consolidated_count} validated findings across {len(themes)} engineering themes."
    )

    return ReviewSynthesis(
        findings=synthesized_findings,
        themes=themes,
        executive_summary=exec_summary,
    )
