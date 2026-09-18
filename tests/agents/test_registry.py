import pytest

from erb.agents.registry import AgentRegistry
from erb.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)


class FakeAgent(Agent):
    name = "fake-agent"
    description = "Fake agent for testing."

    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        return True

    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        return AgentResult(
            agent_name=self.name,
            summary="Fake result.",
        )


def test_registry_registers_agent() -> None:
    registry = AgentRegistry()

    agent = FakeAgent()

    registry.register(agent)

    assert registry.get("fake-agent") is agent
    assert registry.names() == ["fake-agent"]


def test_registry_rejects_duplicate_agent() -> None:
    registry = AgentRegistry()

    registry.register(
        FakeAgent(),
    )

    with pytest.raises(
        ValueError,
        match="already registered",
    ):
        registry.register(
            FakeAgent(),
        )


def test_registry_returns_all_agents() -> None:
    registry = AgentRegistry(
        [
            FakeAgent(),
        ]
    )

    agents = registry.all()

    assert len(agents) == 1
    assert agents[0].name == "fake-agent"


def test_registry_rejects_unknown_agent() -> None:
    registry = AgentRegistry()

    with pytest.raises(
        KeyError,
        match="Unknown agent",
    ):
        registry.get("missing")
