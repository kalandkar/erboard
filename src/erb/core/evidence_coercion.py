from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from erb.core.findings import Finding
from erb.evidence.models import EvidenceItem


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
        if not finding.evidence_ids:
            continue

        resolved_ids: list[str] = []

        for raw_id in finding.evidence_ids:
            # 1. Already a valid allowed evidence ID
            if raw_id in allowed_evidence_ids:
                resolved_ids.append(raw_id)
                continue

            # 2. Check exact / normalized path match
            norm_id = normalize_evidence_candidate(raw_id)
            if raw_id in exact_map:
                resolved_ids.append(exact_map[raw_id])
                continue
            if norm_id in exact_map:
                resolved_ids.append(exact_map[norm_id])
                continue

            # 3. Check suffix match (e.g. "app/main.py" matching "backend/app/main.py")
            suffix_matches = [
                eid
                for path, eid in exact_map.items()
                if path.endswith("/" + norm_id) or norm_id.endswith("/" + path)
            ]
            unique_suffix_matches = list(dict.fromkeys(suffix_matches))
            if len(unique_suffix_matches) == 1:
                resolved_ids.append(unique_suffix_matches[0])
                continue

            # 4. Check unambiguous basename match (e.g. "main.py")
            bname = Path(norm_id).name
            if bname in basename_map:
                unique_base_matches = list(dict.fromkeys(basename_map[bname]))
                if len(unique_base_matches) == 1:
                    resolved_ids.append(unique_base_matches[0])
                    continue

            # 5. Could not resolve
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
