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


def finding_key(
    finding: SourceFinding,
) -> tuple[FindingCategory, str, tuple[str, ...]]:
    """Return a strong deterministic identity key for an exact duplicate."""
    return (
        finding.category,
        normalize_title(finding.title),
        tuple(sorted(finding.evidence_ids)),
    )


def deduplicate_findings(
    findings: Sequence[SourceFinding],
) -> tuple[list[list[SourceFinding]], dict[str, list[str]]]:
    """Group only strongly equivalent findings deterministically.

    Deterministic deduplication deliberately uses a conservative identity.

    Findings are considered deterministic duplicates only when all of these
    match:

    - category
    - normalized title
    - evidence ID set

    Semantic equivalence with different wording or different evidence is left
    for the synthesis model. This prevents the deterministic layer from
    incorrectly merging distinct engineering problems.
    """
    groups_by_key: dict[
        tuple[FindingCategory, str, tuple[str, ...]],
        list[SourceFinding],
    ] = defaultdict(list)

    for finding in findings:
        groups_by_key[finding_key(finding)].append(finding)

    groups = [sorted(group, key=lambda finding: finding.id) for group in groups_by_key.values()]

    groups.sort(
        key=lambda group: group[0].id,
    )

    alias_map: dict[str, list[str]] = {}

    for group in groups:
        all_ids = [finding.id for finding in group]

        for finding in group:
            alias_map[finding.id] = all_ids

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
        highest_confidence = max(f.confidence for f in group)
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
                confidence=highest_confidence,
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
