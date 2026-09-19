from pathlib import Path

from erb.agents.registry import AgentRegistry
from erb.core.agent import (
    AgentContext,
    AgentResult,
)
from erb.repository.analyzer import RepositoryAnalyzer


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


def build_agent_context(
    repository_path: Path,
) -> AgentContext:
    intelligence = RepositoryAnalyzer(
        repository_path,
    ).analyze()

    return AgentContext(
        repository_path=intelligence.repository_path,
        repository_name=intelligence.repository_name,
        languages=intelligence.languages,
        frameworks=intelligence.frameworks,
        files=intelligence.files,
        metadata={
            "package_managers": (intelligence.package_managers),
            "dependency_manifests": (intelligence.dependency_manifests),
            "infrastructure_files": (intelligence.infrastructure_files),
            "ci_files": intelligence.ci_files,
            "documentation_files": (intelligence.documentation_files),
            "test_files": intelligence.test_files,
            "characteristics": (intelligence.characteristics),
        },
    )
