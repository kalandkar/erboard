from pathlib import Path

from erb.agents.registry import AgentRegistry
from erb.context.agent_context import build_agent_context
from erb.core.agent import (
    AgentResult,
)
from erb.core.finding_validator import FindingValidator
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.dependencies import AgentDependencyResolver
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
        resolver = AgentDependencyResolver(
            self.registry.all(),
        )
        ordered_agents = resolver.resolve()
        validator = FindingValidator()
        results: list[AgentResult] = []

        for agent in ordered_agents:
            if any(state.was_skipped(dependency) for dependency in agent.dependencies):
                state.mark_skipped(agent.name)
                continue

            context = build_agent_context(
                repository_path,
                review_state=state,
            )

            if not agent.should_run(context):
                state.mark_skipped(agent.name)
                continue

            result = agent.run(context)
            validator.validate(
                result,
                allowed_categories=agent.allowed_finding_categories,
                allowed_evidence_ids=state.evidence_ids_for(agent.name),
            )
            state.add_result(result)
            results.append(result)

        return results
