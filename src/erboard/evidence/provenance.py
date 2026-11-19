from __future__ import annotations

import hashlib


def build_evidence_id(
    *,
    source: str,
    line_start: int | None,
    line_end: int | None,
    content: str,
) -> str:
    """Build a deterministic identifier for a specific evidence excerpt."""

    canonical = "\n".join(
        [
            source,
            str(line_start) if line_start is not None else "",
            str(line_end) if line_end is not None else "",
            content,
        ],
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    return f"ev-{digest[:16]}"
