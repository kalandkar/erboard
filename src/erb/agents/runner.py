from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from erb.agents.registry import AgentRegistry
from erb.context.agent_context import build_agent_context
from erb.core.agent import (
    Agent,
    AgentResult,
)
from erb.core.agent_group import AgentGroup
from erb.core.evidence_coercion import coerce_finding_evidence_ids
from erb.core.finding_validator import FindingValidator
from erb.core.findings import Finding, FindingCategory
from erb.core.validation import FindingValidationError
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
from erb.reporting.html_dashboard import sanitize_project_name
from erb.repository.analyzer import RepositoryAnalyzer
from erb.repository.intelligence import RepositoryIntelligence
from erb.review.checkpoint import (
    ReviewCheckpoint,
    delete_checkpoint,
    hydrate_state_from_checkpoint,
    load_checkpoint,
    record_agent_in_checkpoint,
    save_checkpoint,
)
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


def _validate_findings_with_rescue(
    validator: FindingValidator,
    result: AgentResult,
    *,
    allowed_categories: frozenset[FindingCategory],
    allowed_evidence_ids: set[str],
) -> None:
    """Validate findings in an agent result, rescuing valid findings when only a subset fail."""
    if not result.findings:
        validator.validate(
            result,
            allowed_categories=allowed_categories,
            allowed_evidence_ids=allowed_evidence_ids,
        )
        return

    valid_findings: list[Finding] = []
    first_error: FindingValidationError | None = None
    seen_titles: set[str] = set()

    for idx, finding in enumerate(result.findings):
        try:
            validator._validate_finding(
                finding,
                index=idx,
                allowed_categories=allowed_categories,
                allowed_evidence_ids=allowed_evidence_ids,
                seen_titles=seen_titles,
            )
            valid_findings.append(finding)
        except FindingValidationError as exc:
            if first_error is None:
                first_error = exc

    if valid_findings:
        result.findings = valid_findings
    else:
        # All findings in non-empty result were invalid; raise the first validation error
        if first_error is not None:
            raise first_error
        validator.validate(
            result,
            allowed_categories=allowed_categories,
            allowed_evidence_ids=allowed_evidence_ids,
        )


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
        fail_fast: bool = True,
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
        self.fail_fast = fail_fast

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
        checkpoint_dir: Path | None = None,
        resume: bool = True,
        cleanup_checkpoint: bool = True,
    ) -> ReviewState:
        """Run all applicable agents and return the resulting ReviewState."""

        review_started_at = self.clock.now()
        review_started_monotonic = self.clock.monotonic()

        repo_name = Path(repository_path).resolve().name
        project_name = sanitize_project_name(
            intelligence.repository_name if intelligence else repo_name
        )

        resolver = AgentDependencyResolver(
            self.registry.all(),
        )
        ordered_agents = resolver.resolve()
        total_agents = len(ordered_agents)

        active_checkpoint: ReviewCheckpoint | None = None
        if resume:
            active_checkpoint = load_checkpoint(
                project_name,
                repository_path,
                base_dir=checkpoint_dir,
            )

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
            from erb.llm.vertex_diagnostics import format_auth_line

            auth_line = format_auth_line(
                self.provider,
                vertex_project=getattr(self.llm, "project", None),
                vertex_location=getattr(self.llm, "location", None),
                api_key=getattr(self.llm, "api_key", None),
            )
            self.progress.on_event(
                ReviewStarted(
                    repository_name=repo_name,
                    profile=self.profile,
                    provider=self.provider,
                    model=self.model,
                    total_agents=total_agents,
                    project_types=project_types,
                    auth_line=auth_line,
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

            if active_checkpoint is not None:
                hydrate_state_from_checkpoint(state, active_checkpoint)

            validator = FindingValidator()
            specialist_started_monotonic = self.clock.monotonic()
            failed_agents = 0
            total_usage: LLMUsage | None = None

            for idx, agent in enumerate(ordered_agents, 1):
                execution = AgentExecution(
                    agent_name=agent.name,
                )
                state.execution.agents.append(execution)

                if agent.name in state.agent_results:
                    restored_res = state.agent_results[agent.name]
                    chk_entry = (
                        active_checkpoint.completed_agents.get(agent.name)
                        if active_checkpoint
                        else None
                    )
                    agent_duration = chk_entry.duration_seconds if chk_entry else 0.0
                    agent_usage = (
                        restored_res.usage
                        if getattr(restored_res, "usage", None)
                        else (
                            LLMUsage.model_validate(chk_entry.usage)
                            if chk_entry and chk_entry.usage
                            else None
                        )
                    )
                    execution.status = AgentExecutionStatus.COMPLETED
                    execution.result = restored_res
                    execution.finding_count = len(restored_res.findings)
                    execution.duration_ms = agent_duration * 1000
                    execution.usage = agent_usage
                    execution.completed_at = self.clock.now()
                    successful_agents += 1

                    if agent_usage is not None:
                        total_usage = (
                            (total_usage + agent_usage)
                            if total_usage is not None
                            else agent_usage.model_copy()
                        )

                    if self.progress is not None:
                        self.progress.on_event(
                            AgentCompleted(
                                agent_name=agent.name,
                                index=idx,
                                total=total_agents,
                                duration=agent_duration,
                                finding_count=len(restored_res.findings),
                                usage=agent_usage,
                            )
                        )
                    continue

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
                    allowed_evidence_ids = state.evidence_ids_for(agent.name)
                    supplied_items = [
                        state.get_evidence_item(eid)
                        for eid in allowed_evidence_ids
                        if state.get_evidence_item(eid) is not None
                    ]
                    coerce_finding_evidence_ids(
                        result.findings,
                        supplied_items=supplied_items,
                        allowed_evidence_ids=allowed_evidence_ids,
                    )
                    _validate_findings_with_rescue(
                        validator,
                        result,
                        allowed_categories=agent.allowed_finding_categories,
                        allowed_evidence_ids=allowed_evidence_ids,
                    )
                except Exception as exc:
                    from erb.llm.errors import AuthCircuitBreakerError
                    from erb.llm.vertex_diagnostics import (
                        explain_vertex_error,
                        is_non_retryable_auth_error,
                        resolve_vertex_auth,
                    )

                    if is_non_retryable_auth_error(exc):
                        if self.progress is not None and hasattr(self.progress, "_stop_status"):
                            self.progress._stop_status()

                        agent_duration = self.clock.monotonic() - agent_started
                        execution.status = AgentExecutionStatus.FAILED
                        execution.error = str(exc)
                        execution.completed_at = self.clock.now()
                        execution.duration_ms = agent_duration * 1000

                        for pending_idx in range(idx, len(ordered_agents)):
                            pending_agent = ordered_agents[pending_idx]
                            state.mark_skipped(pending_agent.name)
                            pending_exec = AgentExecution(
                                agent_name=pending_agent.name,
                                status=AgentExecutionStatus.SKIPPED,
                                completed_at=self.clock.now(),
                                error="Cancelled due to authentication failure",
                            )
                            state.execution.agents.append(pending_exec)

                        v_state = resolve_vertex_auth(
                            vertex_project=getattr(self.llm, "project", None),
                            vertex_location=getattr(self.llm, "location", None),
                            api_key=getattr(self.llm, "api_key", None),
                        )
                        explanation = explain_vertex_error(exc, v_state)
                        is_debug = bool(
                            getattr(self.progress, "debug", False)
                            or getattr(self.llm, "debug", False)
                        )
                        if explanation is not None:
                            error_panel_text = explanation.render(
                                state=v_state,
                                debug=is_debug,
                            )
                        else:
                            error_panel_text = (
                                f"✗ Request failed with auth/configuration error: {exc}"
                            )

                        from rich.console import Console
                        from rich.panel import Panel

                        err_console = Console(stderr=True)
                        err_console.print(
                            Panel(
                                error_panel_text,
                                title="[bold red]Vertex AI Request Error[/bold red]",
                                border_style="red",
                            )
                        )

                        review_completed_at = self.clock.now()
                        review_duration = (
                            self.clock.monotonic() - review_started_monotonic
                        ) * 1000
                        state.execution.fail(review_completed_at, review_duration)

                        raise AuthCircuitBreakerError(
                            error_panel_text, explanation=explanation
                        ) from exc

                    agent_duration = self.clock.monotonic() - agent_started
                    execution.status = AgentExecutionStatus.FAILED
                    execution.error = str(exc)
                    execution.completed_at = self.clock.now()
                    execution.duration_ms = agent_duration * 1000
                    failed_agents += 1

                    debug_details = (
                        exc.format_debug_details()
                        if hasattr(exc, "format_debug_details")
                        else None
                    )
                    if self.progress is not None:
                        self.progress.on_event(
                            AgentFailed(
                                agent_name=agent.name,
                                index=idx,
                                total=total_agents,
                                duration=agent_duration,
                                error=str(exc),
                                debug_details=debug_details,
                            )
                        )

                    is_foundation = (
                        getattr(agent, "group", None) == AgentGroup.FOUNDATION
                        or agent.name == "repository-analyst"
                    )
                    if not self.fail_fast and not is_foundation:
                        current_agent_execution = None
                        agent_started = None
                        continue

                    review_completed_at = self.clock.now()
                    review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000
                    state.execution.fail(
                        review_completed_at,
                        review_duration,
                    )
                    if active_checkpoint and active_checkpoint.completed_agents:
                        completed_count = len(active_checkpoint.completed_agents)
                        sys.stderr.write(
                            f"\nProgress saved ({completed_count}/{total_agents} agents "
                            f"completed). Re-run 'erb review {repository_path}' "
                            f"to resume from {agent.name}.\n\n"
                        )
                        sys.stderr.flush()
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

                if active_checkpoint is None:
                    active_checkpoint = ReviewCheckpoint(
                        project_name=project_name,
                        repository_path=str(repository_path),
                        agent_plan=[a.name for a in ordered_agents],
                        provider=self.provider,
                        model=self.model,
                    )
                record_agent_in_checkpoint(
                    active_checkpoint,
                    agent_name=agent.name,
                    result=result,
                    duration_seconds=agent_duration,
                    usage=agent_usage,
                    supplied_evidence_ids=allowed_evidence_ids,
                    evidence_items=supplied_items,
                    base_dir=checkpoint_dir,
                )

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

            if active_checkpoint is not None:
                save_checkpoint(active_checkpoint, base_dir=checkpoint_dir)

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

                try:
                    synthesis_validator = SynthesisValidator()
                    synthesis_validator.validate(synthesis, source_findings)
                    state.synthesis = synthesis
                except Exception as val_exc:
                    sys.stderr.write(
                        f"⚠ [synthesis] Synthesis validation failed ({val_exc}); "
                        "falling back to deterministic synthesis.\n"
                    )
                    sys.stderr.flush()
                    from erb.synthesis.deduplication import synthesize_deterministically

                    synthesis = synthesize_deterministically(source_findings)
                    synthesis.usage = synthesis_usage
                    state.synthesis = synthesis
            except Exception:
                review_completed_at = self.clock.now()
                review_duration = (self.clock.monotonic() - review_started_monotonic) * 1000
                state.execution.fail(
                    review_completed_at,
                    review_duration,
                )
                if active_checkpoint and active_checkpoint.completed_agents:
                    completed_count = len(active_checkpoint.completed_agents)
                    sys.stderr.write(
                        f"\nProgress saved ({completed_count}/{total_agents} agents "
                        f"completed). Re-run 'erb review {repository_path}' "
                        f"to resume.\n\n"
                    )
                    sys.stderr.flush()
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

            # Review completed successfully - cleanup checkpoint if requested
            if cleanup_checkpoint:
                delete_checkpoint(project_name, base_dir=checkpoint_dir)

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

            if active_checkpoint and active_checkpoint.completed_agents:
                completed_count = len(active_checkpoint.completed_agents)
                current_name = (
                    current_agent_execution.agent_name if current_agent_execution else "next agent"
                )
                sys.stderr.write(
                    f"\nProgress saved ({completed_count}/{total_agents} agents "
                    f"completed). Re-run 'erb review {repository_path}' "
                    f"to resume from {current_name}.\n\n"
                )
                sys.stderr.flush()

            raise

    def run(
        self,
        repository_path: str | Path,
    ) -> list[AgentResult]:
        """Run all applicable agents and return ordered results."""

        state = self.run_review(repository_path)
        return results_from_state(state)
