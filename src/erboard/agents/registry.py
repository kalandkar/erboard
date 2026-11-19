from __future__ import annotations

from erboard.agents.descriptor import AgentDescriptor
from erboard.core.agent import Agent
from erboard.core.agent_group import AgentGroup


class AgentRegistry:
    """Registry of available engineering review agents."""

    def __init__(
        self,
        agents: list[Agent] | None = None,
    ) -> None:
        self._agents: dict[str, Agent] = {}

        for agent in agents or []:
            self.register(agent)

    @property
    def agents(self) -> list[Agent]:
        return list(self._agents.values())

    def __iter__(self):
        return iter(self._agents.values())

    def register(
        self,
        agent: Agent,
    ) -> None:
        if agent.name in self._agents:
            raise ValueError(f"Agent already registered: {agent.name}")

        self._agents[agent.name] = agent

    def get(
        self,
        name: str,
    ) -> Agent:
        try:
            return self._agents[name]
        except KeyError as exc:
            raise KeyError(f"Unknown agent: {name}") from exc

    def all(self) -> list[Agent]:
        return list(self._agents.values())

    def names(self) -> list[str]:
        return sorted(self._agents.keys())

    def descriptors(self) -> list[AgentDescriptor]:
        return [AgentDescriptor.from_agent(agent) for agent in self._agents.values()]

    def by_group(self, group: AgentGroup) -> list[Agent]:
        return [agent for agent in self._agents.values() if agent.group == group]

    def by_tag(self, tag: str) -> list[Agent]:
        return [agent for agent in self._agents.values() if tag in agent.tags]
