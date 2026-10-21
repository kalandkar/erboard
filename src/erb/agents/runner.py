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
from erb.llm.models import LLMUsage
from erb.llm.provider import LLMProvider
from erb.progress import (
    AgentCompleted,
    AgentFailed,
    AgentSkipped,
    AgentStarted,
    ProgressReporter,
    RepositoryAnalysisCompleted,
    RepositoryAnalysisStarted,
    ReviewCancelled,
    ReviewCompleted,
    ReviewPlanResolved,
    ReviewStarted,
    SpecialistReviewCompleted,
    SynthesisCompleted,
    SynthesisStarted,
)
from erb.repository.analyzer import RepositoryAnalyzer
from erb.repository.intelligence import RepositoryIntelligence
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
        profile: str = "full",
        clock: ReviewClock | None = None,
        progress: ProgressReporter | None = None,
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
        self.profile = profile
        self.clock = clock or ReviewClock()
        self.progress = progress
        self.state: ReviewState | None = None
        self.last_state: ReviewState | None = None

    def _create_review_state(
        self,
        repository_path: str | Path,
        intelligence: RepositoryIntelligence | None = None,
    ) -> ReviewState:
        if intelligence is None:
            intelligence = RepositoryAnalyzer(
                Path(repository_path),
            ).analyze()

        return ReviewState(
            repository=intelligence,
        )

    def run_review(
        self,
        repository_path: str | Path,
        intelligence: RepositoryIntelligence | None = None,
    ) -> ReviewState:
        """Run all applicable agents and return the resulting ReviewState."""

        review_started_at = self.clock.now()
        review_started_monotonic = self.clock.monotonic()

        repo_name = Path(repository_path).resolve().name

        resolver = AgentDependencyResolver(
            self.registry.all(),
        )
        ordered_agents = resolver.resolve()
        total_agents = len(ordered_agents)

        project_types: list[str] | None = None
        if intelligence is not None and getattr(intelligence, "application_context", None):
            types = getattr(intelligence.application_context, "types", None) or getattr(
                intelligence.application_context, "application_types", None
            )
            if types:
                project_types = list(types)
            else:
                project_types = ["unknown"]
        elif intelligence is None and self.progress is not None:
            try:
                repo_p = Path(repository_path)
                if repo_p.is_dir():
                    intelligence = RepositoryAnalyzer(repo_p).analyze()
                    if getattr(intelligence, "application_context", None):
                        types = getattr(intelligence.application_context, "types", None) or getattr(
                            intelligence.application_context, "application_types", None
                        )
                        if types:
                            project_types = list(types)
                        else:
                            project_types = ["unknown"]
            except Exception:
                pass

        if self.progress is not None:
            self.progress.on_event(
                ReviewStarted(
                    repository_name=repo_name,
                    profile=self.profile,
                    provider=self.provider,
                    model=self.model,
                    total_agents=total_agents,
                    project_types=project_types,
                )
            )
            self.progress.on_event(RepositoryAnalysisStarted())

        state: ReviewState | None = None
        current_agent_execution: AgentExecution | None = None
        agent_started: float | None = None
        successful_agents = 0

        try:
            analysis_started_monotonic = self.clock.monotonic()
            state = self._create_review_state(
                repository_path,
                intelligence=intelligence,
            )
            analysis_duration = self.clock.monotonic() - analysis_started_monotonic

            if self.progress is not None:
                self.progress.on_event(RepositoryAnalysisCompleted(duration=analysis_duration))
                self.progress.on_event(ReviewPlanResolved(total_agents=total_agents))

            self.state = state
            self.last_state = state

            state.execution = ReviewExecution(
                repository_name=state.repository.repository_name,
                repository_path=str(repository_path),
                provider=self.provider,
                model=self.model,
                started_at=review_started_at,
            )

            validator = FindingValidator()
            specialist_started_monotonic = self.clock.monotonic()
            failed_agents = 0
            total_usage: LLMUsage | None = None

            for idx, agent in enumerate(ordered_agents, 1):
                execution = AgentExecution(
                    agent_name=agent.name,
                )
                state.execution.agents.append(execution)

                if self.progress is not None:
                    self.progress.on_event(
                        AgentStarted(
                            agent_name=agent.name,
                            index=idx,
                            total=total_agents,
                        )
                    )

                if any(state.was_skipped(dependency) for dependency in agent.dependencies):
                    state.mark_skipped(agent.name)
                    execution.status = AgentExecutionStatus.SKIPPED
                    execution.completed_at = self.clock.now()
                    if self.progress is not None:
                        self.progress.on_event(
                            AgentSkipped(
                                agent_name=agent.name,
                                index=idx,
                                total=total_agents,
                            )
                        )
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
                    if self.progress is not None:
                        self.progress.on_event(
                            AgentSkipped(
                                agent_name=agent.name,
                                index=idx,
                                total=total_agents,
                            )
                        )
                    continue

                execution.status = AgentExecutionStatus.RUNNING
                execution.started_at = self.clock.now()
                current_agent_execution = execution
                agent_started = self.clock.monotonic()

                if self.llm is not None:
                    if hasattr(self.llm, "reset_usage"):
                        self.llm.reset_usage()
                    if hasattr(self.llm, "active_agent"):
                        self.llm.active_agent = agent.name

                try:
                    result = agent.run(context)
                    validator.validate(
                        result,
                        allowed_categories=agent.allowed_finding_categories,
                        allowed_evidence_ids=state.evidence_ids_for(agent.name),
                    )
                except Exception as exc:
                    agent_duration = self.clock.monotonic() - agent_started
                    execution.status = AgentExecutionStatus.FAILED
                    execution.error = str(exc)
                    execution.completed_at = self.clock.now()
                    execution.duration_ms = agent_duration * 1000
                    failed_agents += 1

                    if self.progress is not None:
                        self.progress.on_event(
                            AgentFailed(
                                agent_name=agent.name,
                                index=idx,
                                total=total_agents,
                                duration=agent_duration,
                                error=str(exc),
                            )
                        )

                    review_completed_at = self.clock.now()
                    review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000
                    state.execution.fail(
                        review_completed_at,
                        review_duration,
                    )
                    raise

                successful_agents += 1
                agent_duration = self.clock.monotonic() - agent_started
                current_agent_execution = None
                agent_started = None

                agent_usage: LLMUsage | None = getattr(result, "usage", None)
                if agent_usage is None and self.llm is not None:
                    if hasattr(self.llm, "get_last_usage"):
                        agent_usage = self.llm.get_last_usage()
                    else:
                        agent_usage = getattr(self.llm, "last_usage", None)

                if agent_usage is not None:
                    result.usage = agent_usage
                    execution.usage = agent_usage
                    total_usage = (
                        (total_usage + agent_usage)
                        if total_usage is not None
                        else agent_usage.model_copy()
                    )

                state.add_result(result)
                execution.result = result
                execution.finding_count = len(result.findings)
                execution.completed_at = self.clock.now()
                execution.duration_ms = agent_duration * 1000
                execution.status = AgentExecutionStatus.COMPLETED

                if self.progress is not None:
                    self.progress.on_event(
                        AgentCompleted(
                            agent_name=agent.name,
                            index=idx,
                            total=total_agents,
                            duration=agent_duration,
                            finding_count=len(result.findings),
                            usage=agent_usage,
                        )
                    )

            specialist_duration = self.clock.monotonic() - specialist_started_monotonic
            if self.progress is not None:
                self.progress.on_event(SpecialistReviewCompleted(duration=specialist_duration))

            if self.progress is not None:
                self.progress.on_event(SynthesisStarted())

            synthesis_started_monotonic = self.clock.monotonic()
            synthesis_usage: LLMUsage | None = None

            try:
                source_findings = state.collect_source_findings()
                state.source_findings = source_findings

                if self.llm is not None:
                    if hasattr(self.llm, "reset_usage"):
                        self.llm.reset_usage()
                    if hasattr(self.llm, "active_agent"):
                        self.llm.active_agent = "synthesis"

                synthesis_agent = ReviewSynthesisAgent(llm=self.llm)
                synthesis = synthesis_agent.synthesize(source_findings)

                synthesis_usage = getattr(synthesis, "usage", None)
                if synthesis_usage is None and self.llm is not None:
                    if hasattr(self.llm, "get_last_usage"):
                        synthesis_usage = self.llm.get_last_usage()
                    else:
                        synthesis_usage = getattr(self.llm, "last_usage", None)

                if synthesis_usage is not None:
                    synthesis.usage = synthesis_usage
                    state.execution.synthesis_usage = synthesis_usage
                    total_usage = (
                        (total_usage + synthesis_usage)
                        if total_usage is not None
                        else synthesis_usage.model_copy()
                    )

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

            synthesis_duration = self.clock.monotonic() - synthesis_started_monotonic
            if self.progress is not None:
                self.progress.on_event(
                    SynthesisCompleted(
                        duration=synthesis_duration,
                        finding_count=len(synthesis.findings),
                        usage=synthesis_usage,
                    )
                )

            review_completed_at = self.clock.now()
            review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000
            total_duration_s = self.clock.monotonic() - review_started_monotonic

            state.execution.total_usage = total_usage
            state.execution.complete(
                review_completed_at,
                review_duration,
            )

            if self.progress is not None:
                self.progress.on_event(
                    ReviewCompleted(
                        duration=total_duration_s,
                        finding_count=len(synthesis.findings),
                        successful_agents=successful_agents,
                        failed_agents=failed_agents,
                        total_usage=total_usage,
                    )
                )

            return state

        except KeyboardInterrupt:
            total_duration_s = self.clock.monotonic() - review_started_monotonic
            if self.progress is not None:
                self.progress.on_event(
                    ReviewCancelled(
                        duration=total_duration_s,
                        completed_agents=successful_agents,
                        total_agents=total_agents,
                    )
                )

            if state is not None and state.execution is not None:
                if (
                    current_agent_execution is not None
                    and current_agent_execution.status == AgentExecutionStatus.RUNNING
                ):
                    current_agent_execution.status = AgentExecutionStatus.FAILED
                    current_agent_execution.error = "Review cancelled by user"
                    current_agent_execution.completed_at = self.clock.now()
                    if agent_started is not None:
                        current_agent_execution.duration_ms = (
                            self.clock.monotonic() - agent_started
                        ) * 1000
                state.execution.fail(
                    self.clock.now(),
                    total_duration_s * 1000,
                )

            raise

    def run(
        self,
        repository_path: str | Path,
    ) -> list[AgentResult]:
        """Run all applicable agents and return ordered results."""

        state = self.run_review(repository_path)
        return results_from_state(state)
