import pytest

from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.review.dependencies import (
    AgentDependencyError,
    AgentDependencyResolver,
)


class FakeAgent(Agent):
    description = "Dependency resolver test agent."

    def __init__(
        self,
        name: str,
        dependencies: tuple[str, ...] = (),
    ) -> None:
        self.name = name
        self._dependencies = dependencies

    @property
    def dependencies(self) -> tuple[str, ...]:
        return self._dependencies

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
            summary=f"{self.name} completed.",
        )


def test_resolves_agents_in_dependency_order() -> None:
    repository = FakeAgent("repository-analyst")
    architecture = FakeAgent(
        "architecture",
        dependencies=("repository-analyst",),
    )
    security = FakeAgent(
        "security",
        dependencies=("architecture",),
    )

    result = AgentDependencyResolver(
        [security, architecture, repository],
    ).resolve()

    assert [agent.name for agent in result] == [
        "repository-analyst",
        "architecture",
        "security",
    ]


def test_includes_transitive_dependencies() -> None:
    repository = FakeAgent("repository-analyst")
    architecture = FakeAgent(
        "architecture",
        dependencies=("repository-analyst",),
    )
    security = FakeAgent(
        "security",
        dependencies=("architecture",),
    )

    result = AgentDependencyResolver(
        [repository, architecture, security],
    ).resolve(["security"])

    assert [agent.name for agent in result] == [
        "repository-analyst",
        "architecture",
        "security",
    ]


def test_rejects_unknown_dependency() -> None:
    architecture = FakeAgent(
        "architecture",
        dependencies=("missing-agent",),
    )

    with pytest.raises(
        AgentDependencyError,
        match="depends on unknown agent",
    ):
        AgentDependencyResolver([architecture]).resolve()


def test_rejects_dependency_cycle() -> None:
    first = FakeAgent(
        "first",
        dependencies=("second",),
    )
    second = FakeAgent(
        "second",
        dependencies=("first",),
    )

    with pytest.raises(
        AgentDependencyError,
        match="dependency cycle detected",
    ):
        AgentDependencyResolver([first, second]).resolve()


def test_rejects_duplicate_agent_names() -> None:
    first = FakeAgent("duplicate")
    second = FakeAgent("duplicate")

    with pytest.raises(
        AgentDependencyError,
        match="Duplicate agent name",
    ):
        AgentDependencyResolver([first, second])
