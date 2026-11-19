import pytest

from erboard.agents.registry import AgentRegistry
from erboard.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erboard.core.agent_group import AgentGroup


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
        match="Unknown agent: missing",
    ):
        registry.get("missing")


class ArchAgent(Agent):
    name = "arch-agent"
    description = "Architecture agent."

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.ARCHITECTURE

    @property
    def tags(self) -> frozenset[str]:
        return frozenset({"design", "boundaries"})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="Arch result.")


class SecurityAgent(Agent):
    name = "sec-agent"
    description = "Security agent."

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.SECURITY

    @property
    def tags(self) -> frozenset[str]:
        return frozenset({"security", "audit"})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="Sec result.")


def test_registry_descriptors() -> None:
    arch = ArchAgent()
    sec = SecurityAgent()
    registry = AgentRegistry([arch, sec])

    descriptors = registry.descriptors()
    assert len(descriptors) == 2
    assert descriptors[0].name == "arch-agent"
    assert descriptors[0].group == AgentGroup.ARCHITECTURE
    assert descriptors[1].name == "sec-agent"
    assert descriptors[1].group == AgentGroup.SECURITY


def test_registry_by_group() -> None:
    arch = ArchAgent()
    sec = SecurityAgent()
    registry = AgentRegistry([arch, sec])

    arch_agents = registry.by_group(AgentGroup.ARCHITECTURE)
    assert len(arch_agents) == 1
    assert arch_agents[0].name == "arch-agent"

    sec_agents = registry.by_group(AgentGroup.SECURITY)
    assert len(sec_agents) == 1
    assert sec_agents[0].name == "sec-agent"

    perf_agents = registry.by_group(AgentGroup.PERFORMANCE)
    assert perf_agents == []


def test_registry_by_tag() -> None:
    arch = ArchAgent()
    sec = SecurityAgent()
    registry = AgentRegistry([arch, sec])

    design_agents = registry.by_tag("design")
    assert len(design_agents) == 1
    assert design_agents[0].name == "arch-agent"

    audit_agents = registry.by_tag("audit")
    assert len(audit_agents) == 1
    assert audit_agents[0].name == "sec-agent"

    unknown_tag_agents = registry.by_tag("nonexistent")
    assert unknown_tag_agents == []


def test_registry_agents_property() -> None:
    arch = ArchAgent()
    registry = AgentRegistry([arch])

    assert registry.agents == [arch]
