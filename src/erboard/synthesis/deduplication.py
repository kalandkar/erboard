from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence

from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.evidence.models import EvidenceCitation
from erboard.synthesis.models import ReviewSynthesis, ReviewTheme, SourceFinding, SynthesizedFinding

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


def merge_evidence_citations(
    citations: Sequence[EvidenceCitation],
) -> list[EvidenceCitation]:
    """Merge evidence citations per evidence_id.

    Prefers explicit line-bounded citations over unbounded (None) citations,
    and merges overlapping or adjacent line ranges cleanly.
    """
    if not citations:
        return []

    citations_by_id: dict[str, list[EvidenceCitation]] = defaultdict(list)
    for c in citations:
        if c.evidence_id:
            citations_by_id[c.evidence_id].append(c)

    merged: list[EvidenceCitation] = []
    for eid in sorted(citations_by_id.keys()):
        id_citations = citations_by_id[eid]
        bounded = [c for c in id_citations if c.line_start is not None or c.line_end is not None]

        if not bounded:
            merged.append(EvidenceCitation(evidence_id=eid))
            continue

        ranges: list[tuple[int, int]] = []
        for c in bounded:
            s = c.line_start or c.line_end or 1
            e = c.line_end or c.line_start or s
            if s > e:
                s, e = e, s
            ranges.append((s, e))

        ranges.sort(key=lambda r: (r[0], r[1]))

        merged_ranges: list[tuple[int, int]] = []
        for r in ranges:
            if not merged_ranges:
                merged_ranges.append(r)
            else:
                last_s, last_e = merged_ranges[-1]
                if r[0] <= last_e + 1:
                    merged_ranges[-1] = (last_s, max(last_e, r[1]))
                else:
                    merged_ranges.append(r)

        for s, e in merged_ranges:
            merged.append(
                EvidenceCitation(
                    evidence_id=eid,
                    line_start=s,
                    line_end=e,
                )
            )

    return merged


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
        all_citations = [c for f in group for c in getattr(f, "evidence_citations", [])]
        merged_citations = merge_evidence_citations(all_citations)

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
                evidence_citations=merged_citations,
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
