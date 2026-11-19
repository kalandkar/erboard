from __future__ import annotations

from typing import Protocol

from erboard.report.models import ReviewReport


class ReportRenderer(Protocol):
    def render(self, report: ReviewReport) -> str:
        """Render a review report into a string."""
        ...
