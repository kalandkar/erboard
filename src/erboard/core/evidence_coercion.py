from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from erboard.core.findings import Finding
from erboard.evidence.models import EvidenceCitation, EvidenceItem


def extract_evidence_line_bounds(candidate: str) -> tuple[int | None, int | None]:
    """Extract (line_start, line_end) from candidate string like ':12-30', ':42', ':L10-L20'."""
    raw = candidate.strip()
    match = re.search(r"[:#]L?(\d+)(?:[-.]{1,2}L?(\d+))?$", raw, re.IGNORECASE)
    if match:
        try:
            s = int(match.group(1))
            e = int(match.group(2)) if match.group(2) else s
            if s > e:
                s, e = e, s
            return s, e
        except ValueError:
            return None, None
    return None, None


def normalize_evidence_candidate(candidate: str) -> str:
    """Normalize a candidate evidence path or identifier string.

    Strips leading 'ev-' if followed by a path or file extension,
    strips leading './' or '/', and strips trailing line numbers like ':12-30' or ':12'.
    """
    cleaned = candidate.strip()

    # Strip leading "ev-" if the remainder looks like a path or has an extension
    if cleaned.startswith("ev-") and ("/" in cleaned or "." in cleaned):
        cleaned = cleaned[3:]

    # Strip leading "./" or "/"
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")

    # Strip trailing line numbers / ranges, e.g. ":12-30", ":12", ":L10-L20"
    if ":" in cleaned:
        parts = cleaned.rsplit(":", 1)
        suffix = parts[1].replace("-", "").replace("L", "").replace("l", "").strip()
        if suffix.isdigit():
            cleaned = parts[0].strip()

    return cleaned


def _resolve_candidate_to_evidence_id(
    raw_candidate: str,
    allowed_evidence_ids: set[str],
    exact_map: dict[str, str],
    basename_map: dict[str, list[str]],
) -> str | None:
    """Helper to resolve a single raw candidate string to an allowed evidence ID."""
    clean_candidate = raw_candidate.strip()
    if clean_candidate in allowed_evidence_ids:
        return clean_candidate

    norm_candidate = normalize_evidence_candidate(clean_candidate)
    if norm_candidate in allowed_evidence_ids:
        return norm_candidate

    if clean_candidate in exact_map:
        return exact_map[clean_candidate]
    if norm_candidate in exact_map:
        return exact_map[norm_candidate]

    suffix_matches = [
        eid
        for path, eid in exact_map.items()
        if path.endswith("/" + norm_candidate) or norm_candidate.endswith("/" + path)
    ]
    unique_suffix_matches = list(dict.fromkeys(suffix_matches))
    if len(unique_suffix_matches) == 1:
        return unique_suffix_matches[0]

    bname = Path(norm_candidate).name
    if bname in basename_map:
        unique_base_matches = list(dict.fromkeys(basename_map[bname]))
        if len(unique_base_matches) == 1:
            return unique_base_matches[0]

    return None


def coerce_finding_evidence_ids(
    findings: list[Finding],
    supplied_items: Iterable[EvidenceItem],
    allowed_evidence_ids: set[str],
) -> None:
    """Coerce path-based evidence IDs in findings to valid supplied 'ev-...' hash IDs.

    Only resolves against EvidenceItem objects that were actually supplied to the agent.
    If a finding contains both resolvable/valid IDs and unresolvable hallucinated paths,
    the unresolvable paths are dropped while valid IDs are preserved.
    If no IDs can be resolved, the original entries remain so FindingValidator catches them.
    Also extracts line bounds (e.g. from ':80-115' or ':42') into finding.evidence_citations.
    """
    items_list = list(supplied_items)
    if not items_list or not findings:
        return

    # Index supplied items by normalized paths and basenames
    exact_map: dict[str, str] = {}
    basename_map: dict[str, list[str]] = {}

    for item in items_list:
        eid = item.evidence_id
        raw_path = item.path.strip()
        norm_path = normalize_evidence_candidate(raw_path)
        exact_map[raw_path] = eid
        exact_map[norm_path] = eid

        bname = Path(norm_path).name
        if bname:
            basename_map.setdefault(bname, []).append(eid)

    for finding in findings:
        if not finding.evidence_ids and not getattr(finding, "evidence_citations", None):
            continue

        resolved_ids: list[str] = []
        parsed_citations: list[EvidenceCitation] = []

        # 1. Coerce any existing evidence_citations
        existing_citations = list(getattr(finding, "evidence_citations", []) or [])
        for cit in existing_citations:
            cid = cit.evidence_id
            resolved_cid = _resolve_candidate_to_evidence_id(
                cid, allowed_evidence_ids, exact_map, basename_map
            )
            cid_start, cid_end = extract_evidence_line_bounds(cid)
            l_start = cit.line_start or cid_start
            l_end = cit.line_end or cid_end

            if resolved_cid and resolved_cid in allowed_evidence_ids:
                parsed_citations.append(
                    EvidenceCitation(
                        evidence_id=resolved_cid,
                        line_start=l_start,
                        line_end=l_end,
                    )
                )
            elif cid in allowed_evidence_ids:
                parsed_citations.append(
                    EvidenceCitation(
                        evidence_id=cid,
                        line_start=l_start,
                        line_end=l_end,
                    )
                )

        # 2. Coerce evidence_ids, capturing line numbers if present
        for raw_id in finding.evidence_ids:
            l_start, l_end = extract_evidence_line_bounds(raw_id)
            resolved_eid = _resolve_candidate_to_evidence_id(
                raw_id, allowed_evidence_ids, exact_map, basename_map
            )

            if resolved_eid:
                resolved_ids.append(resolved_eid)
                if l_start is not None:
                    parsed_citations.append(
                        EvidenceCitation(
                            evidence_id=resolved_eid,
                            line_start=l_start,
                            line_end=l_end,
                        )
                    )
            else:
                resolved_ids.append(raw_id)

        # Partial rescue / clean up:
        # Check which IDs are valid supplied evidence IDs
        valid_ids = [eid for eid in resolved_ids if eid in allowed_evidence_ids]
        if valid_ids:
            # Drop unresolvable hallucinated IDs and keep valid ones (deduped preserving order)
            deduped: list[str] = []
            for eid in valid_ids:
                if eid not in deduped:
                    deduped.append(eid)
            finding.evidence_ids = deduped
        else:
            # None could be resolved; keep resolved_ids so FindingValidator reports failure
            deduped = []
            for eid in resolved_ids:
                if eid not in deduped:
                    deduped.append(eid)
            finding.evidence_ids = deduped

        # Merge citations cleanly
        new_citations: list[EvidenceCitation] = []
        covered_ids_set: set[str] = set()
        for c in parsed_citations:
            if c.evidence_id in finding.evidence_ids and c.evidence_id not in covered_ids_set:
                new_citations.append(c)
                covered_ids_set.add(c.evidence_id)
        for eid in finding.evidence_ids:
            if eid not in covered_ids_set:
                new_citations.append(EvidenceCitation(evidence_id=eid))
                covered_ids_set.add(eid)
        finding.evidence_citations = new_citations
