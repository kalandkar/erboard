from __future__ import annotations

import json

from erboard.report.models import ReviewReport


class JsonReportRenderer:
    """Render a review report as deterministic JSON."""

    def render(self, report: ReviewReport) -> str:
        payload = report.model_dump(
            mode="json",
        )

        return json.dumps(
            payload,
            indent=2,
            sort_keys=True,
        )
