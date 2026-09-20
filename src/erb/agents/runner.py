from pathlib import Path

from erb.agents.registry import AgentRegistry
from erb.context.agent_context import build_agent_context
from erb.core.agent import (
    AgentResult,
)
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.state import ReviewState


class AgentRunner:
    """Execute registered engineering review agents."""

    def __init__(
        self,
        registry: AgentRegistry,
    ) -> None:
        self.registry = registry

    def _create_review_state(
        self,
        repository_path: str | Path,
    ) -> ReviewState:
        intelligence = RepositoryAnalyzer(
            Path(repository_path),
        ).analyze()

        return ReviewState(
            repository=intelligence,
        )

    def run(
        self,
        repository_path: str | Path,
    ) -> list[AgentResult]:
        """Run all applicable agents with shared review state."""

        state = self._create_review_state(
            repository_path,
        )
        results: list[AgentResult] = []

        for agent in self.registry.all():
            context = build_agent_context(
                repository_path,
                review_state=state,
            )

            if not agent.should_run(context):
                continue

            result = agent.run(context)
            state.add_result(result)
            results.append(result)

        return results
