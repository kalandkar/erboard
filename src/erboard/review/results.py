from __future__ import annotations

from erboard.core.agent import AgentResult
from erboard.review.state import ReviewState


def results_from_state(
    state: ReviewState,
) -> list[AgentResult]:
    """Extract agent results in deterministic execution order from review state."""

    if state.execution is None:
        return []

    return [
        execution.result for execution in state.execution.agents if execution.result is not None
    ]
