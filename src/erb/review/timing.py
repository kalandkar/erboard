from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter


class ReviewClock:
    """Provide wall-clock timestamps and monotonic durations."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return perf_counter()
