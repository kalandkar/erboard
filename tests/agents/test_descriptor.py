from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from erboard.agents.descriptor import AgentDescriptor
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup


class SampleAgent(Agent):
    name = "sample-agent"
    description = "Sample agent for descriptor tests."

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.SECURITY

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("base-agent",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset({"security", "secrets"})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="Sample result.")


def test_descriptor_from_agent() -> None:
    agent = SampleAgent()
    descriptor = AgentDescriptor.from_agent(agent)

    assert descriptor.name == "sample-agent"
    assert descriptor.description == "Sample agent for descriptor tests."
    assert descriptor.group == AgentGroup.SECURITY
    assert descriptor.dependencies == ("base-agent",)
    assert descriptor.tags == frozenset({"security", "secrets"})


def test_descriptor_is_immutable() -> None:
    agent = SampleAgent()
    descriptor = AgentDescriptor.from_agent(agent)

    with pytest.raises(FrozenInstanceError):
        descriptor.name = "new-name"  # type: ignore[misc]
