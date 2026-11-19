from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from erboard.agents.registry import AgentRegistry


def parse_skip_agents(skip_args: Sequence[str] | None) -> list[str]:
    """Parse comma-separated and repeatable --skip arguments into a deduplicated list."""
    if not skip_args:
        return []

    result: list[str] = []
    for item in skip_args:
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned and cleaned not in result:
                result.append(cleaned)
    return result


def validate_skip_agents(
    skip_agents: Sequence[str],
    registry: AgentRegistry,
) -> None:
    """Validate that requested skip agents exist and do not include protected agents."""
    if not skip_agents:
        return

    if "repository-analyst" in skip_agents:
        raise ValueError(
            "'repository-analyst' is a required foundation agent and cannot be skipped."
        )

    valid_names = {agent.name for agent in registry.all()}
    unknown = [name for name in skip_agents if name not in valid_names]
    if unknown:
        unknown_str = ", ".join(repr(u) for u in unknown)
        valid_str = ", ".join(sorted(valid_names))
        raise ValueError(f"Unknown agent(s) to skip: {unknown_str}. Valid agents are: {valid_str}")
