from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from erb.agents.registry import AgentRegistry
from erb.context.agent_context import build_agent_context
from erb.core.agent import (
    Agent,
    AgentResult,
)
from erb.core.finding_validator import FindingValidator
from erb.llm.provider import LLMProvider
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.dependencies import AgentDependencyResolver
from erb.review.state import ReviewState


class AgentRunner:
    """Execute registered engineering review agents."""

    def __init__(
        self,
        registry: AgentRegistry | None = None,
        *,
        agents: Sequence[Agent] | AgentRegistry | None = None,
        llm: LLMProvider | None = None,
    ) -> None:
        if registry is not None:
            if isinstance(registry, AgentRegistry):
                self.registry = registry
            else:
                self.registry = AgentRegistry(list(registry))
        elif agents is not None:
            if isinstance(agents, AgentRegistry):
                self.registry = agents
            else:
                self.registry = AgentRegistry(list(agents))
        else:
            self.registry = AgentRegistry([])

        self.llm = llm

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

            if self.llm is not None:
                if not hasattr(agent, "llm") or agent.llm is None:
                    agent.llm = self.llm
                if hasattr(agent, "llm_service") and agent.llm_service is None:
                    agent.llm_service = self.llm

            context = build_agent_context(
                repository_path,
                review_state=state,
                llm=self.llm,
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
