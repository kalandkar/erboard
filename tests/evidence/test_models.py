from __future__ import annotations

import pytest
from pydantic import ValidationError

from erboard.evidence.models import EvidenceCitation


def test_evidence_citation_swaps_inverted_line_bounds_and_remains_frozen() -> None:
    """Verify inverted line bounds normalize cleanly while keeping the model frozen."""
    citation = EvidenceCitation(evidence_id="ev-abc", line_start=30, line_end=10)

    assert citation.line_start == 10
    assert citation.line_end == 30

    with pytest.raises(ValidationError):
        citation.line_start = 99  # type: ignore[misc]


@pytest.mark.parametrize(
    ("line_start", "line_end"),
    [
        (10, 30),
        (15, 15),
        (10, None),
        (None, 30),
        (None, None),
    ],
)
def test_evidence_citation_preserves_non_inverted_and_partial_bounds(
    line_start: int | None,
    line_end: int | None,
) -> None:
    """Verify normal, equal, and partial None bounds remain unchanged."""
    citation = EvidenceCitation(
        evidence_id="ev-abc",
        line_start=line_start,
        line_end=line_end,
    )

    assert citation.line_start == line_start
    assert citation.line_end == line_end
