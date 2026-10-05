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
from erb.review.execution import (
    AgentExecution,
    AgentExecutionStatus,
    ReviewExecution,
)
from erb.review.results import results_from_state
from erb.review.state import ReviewState
from erb.review.timing import ReviewClock
from erb.synthesis.agent import ReviewSynthesisAgent
from erb.synthesis.validator import SynthesisValidator


class AgentRunner:
    """Execute registered engineering review agents."""

    def __init__(
        self,
        registry: AgentRegistry | Sequence[Agent] | None = None,
        *,
        agents: Sequence[Agent] | AgentRegistry | None = None,
        llm: LLMProvider | None = None,
        provider: str = "gemini",
        model: str = "gemini-3.1-flash-lite",
        clock: ReviewClock | None = None,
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
        self.provider = provider
        self.model = model
        self.clock = clock or ReviewClock()
        self.state: ReviewState | None = None
        self.last_state: ReviewState | None = None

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

    def run_review(
        self,
        repository_path: str | Path,
    ) -> ReviewState:
        """Run all applicable agents and return the resulting ReviewState."""

        review_started_at = self.clock.now()
        review_started_monotonic = self.clock.monotonic()

        state = self._create_review_state(
            repository_path,
        )
        self.state = state
        self.last_state = state

        state.execution = ReviewExecution(
            repository_name=state.repository.repository_name,
            repository_path=str(repository_path),
            provider=self.provider,
            model=self.model,
            started_at=review_started_at,
        )

        resolver = AgentDependencyResolver(
            self.registry.all(),
        )
        ordered_agents = resolver.resolve()
        validator = FindingValidator()

        for agent in ordered_agents:
            execution = AgentExecution(
                agent_name=agent.name,
            )
            state.execution.agents.append(execution)

            if any(state.was_skipped(dependency) for dependency in agent.dependencies):
                state.mark_skipped(agent.name)
                execution.status = AgentExecutionStatus.SKIPPED
                execution.completed_at = self.clock.now()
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
                execution.status = AgentExecutionStatus.SKIPPED
                execution.completed_at = self.clock.now()
                continue

            execution.status = AgentExecutionStatus.RUNNING
            execution.started_at = self.clock.now()
            agent_started = self.clock.monotonic()

            try:
                result = agent.run(context)
                validator.validate(
                    result,
                    allowed_categories=agent.allowed_finding_categories,
                    allowed_evidence_ids=state.evidence_ids_for(agent.name),
                )
            except Exception as exc:
                execution.status = AgentExecutionStatus.FAILED
                execution.error = str(exc)
                execution.completed_at = self.clock.now()
                execution.duration_ms = (self.clock.monotonic() - agent_started) * 1000

                review_completed_at = self.clock.now()
                review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000
                state.execution.fail(
                    review_completed_at,
                    review_duration,
                )
                raise

            state.add_result(result)
            execution.result = result
            execution.finding_count = len(result.findings)
            execution.completed_at = self.clock.now()
            execution.duration_ms = (self.clock.monotonic() - agent_started) * 1000
            execution.status = AgentExecutionStatus.COMPLETED

        try:
            source_findings = state.collect_source_findings()
            state.source_findings = source_findings

            synthesis_agent = ReviewSynthesisAgent(llm=self.llm)
            synthesis = synthesis_agent.synthesize(source_findings)

            synthesis_validator = SynthesisValidator()
            synthesis_validator.validate(synthesis, source_findings)
            state.synthesis = synthesis
        except Exception:
            review_completed_at = self.clock.now()
            review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000
            state.execution.fail(
                review_completed_at,
                review_duration,
            )
            raise

        review_completed_at = self.clock.now()
        review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000

        state.execution.complete(
            review_completed_at,
            review_duration,
        )

        return state

    def run(
        self,
        repository_path: str | Path,
    ) -> list[AgentResult]:
        """Run all applicable agents and return ordered results."""

        state = self.run_review(repository_path)
        return results_from_state(state)
