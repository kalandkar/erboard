from collections.abc import Sequence

from erboard.core.agent import Agent


class AgentDependencyError(RuntimeError):
    """Raised when the agent dependency graph is invalid."""


class AgentDependencyResolver:
    """Resolve agents into a deterministic dependency-first execution order."""

    def __init__(self, agents: Sequence[Agent]) -> None:
        self._agents = list(agents)
        self._agents_by_name: dict[str, Agent] = {}

        for agent in self._agents:
            if agent.name in self._agents_by_name:
                raise AgentDependencyError(
                    f"Duplicate agent name registered: {agent.name}",
                )

            self._agents_by_name[agent.name] = agent

    def resolve(
        self,
        requested_agents: Sequence[str] | None = None,
    ) -> list[Agent]:
        """Return requested agents in dependency-first topological order."""

        requested = (
            [agent.name for agent in self._agents]
            if requested_agents is None
            else list(requested_agents)
        )

        for name in requested:
            if name not in self._agents_by_name:
                raise AgentDependencyError(
                    f"Unknown requested agent: {name}",
                )

        ordered: list[Agent] = []
        visiting: list[str] = []
        visited: set[str] = set()

        def visit(name: str) -> None:
            if name in visited:
                return

            if name in visiting:
                cycle_start = visiting.index(name)
                cycle = [*visiting[cycle_start:], name]
                raise AgentDependencyError(
                    "Agent dependency cycle detected: " + " -> ".join(cycle),
                )

            visiting.append(name)
            agent = self._agents_by_name[name]

            for dependency in agent.dependencies:
                if dependency not in self._agents_by_name:
                    raise AgentDependencyError(
                        f"Agent '{name}' depends on unknown agent '{dependency}'.",
                    )

                visit(dependency)

            visiting.pop()
            visited.add(name)
            ordered.append(agent)

        for name in requested:
            visit(name)

        return ordered
