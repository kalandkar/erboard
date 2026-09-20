from erb.agents.registry import AgentRegistry
from erb.core.agent import (
    AgentContext,
    AgentResult,
)


class AgentRunner:
    """Execute registered engineering review agents."""

    def __init__(
        self,
        registry: AgentRegistry,
    ) -> None:
        self.registry = registry

    def run(
        self,
        agent_name: str,
        context: AgentContext,
    ) -> AgentResult:
        agent = self.registry.get(
            agent_name,
        )

        if not agent.should_run(context):
            raise ValueError(f"Agent cannot run for repository: {agent_name}")

        return agent.run(context)

    def run_all(
        self,
        context: AgentContext,
    ) -> list[AgentResult]:
        results: list[AgentResult] = []

        for agent in self.registry.all():
            if not agent.should_run(context):
                continue

            results.append(agent.run(context))

        return results
