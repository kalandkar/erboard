from erb.core.agent import Agent


class AgentRegistry:
    """Registry of available engineering review agents."""

    def __init__(
        self,
        agents: list[Agent] | None = None,
    ) -> None:
        self._agents: dict[str, Agent] = {}

        for agent in agents or []:
            self.register(agent)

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
