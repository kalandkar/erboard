from __future__ import annotations

from dataclasses import dataclass

from erboard.core.agent import Agent
from erboard.core.agent_group import AgentGroup


@dataclass(frozen=True)
class AgentDescriptor:
    """Static metadata describing a registered agent."""

    name: str
    description: str
    group: AgentGroup
    dependencies: tuple[str, ...]
    tags: frozenset[str]

    @classmethod
    def from_agent(cls, agent: Agent) -> AgentDescriptor:
        return cls(
            name=agent.name,
            description=agent.description,
            group=agent.group,
            dependencies=agent.dependencies,
            tags=agent.tags,
        )
