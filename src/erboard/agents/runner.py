from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from erboard.agents.registry import AgentRegistry
from erboard.context.agent_context import build_agent_context
from erboard.core.agent import (
    Agent,
    AgentResult,
)
from erboard.core.agent_group import AgentGroup
from erboard.core.evidence_coercion import coerce_finding_evidence_ids
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory
from erboard.core.validation import FindingValidationError
from erboard.llm.models import LLMUsage
from erboard.llm.provider import LLMProvider
from erboard.llm.service import resolve_llm_usage
from erboard.logging import get_logger, log_context, log_event, log_review_summary
from erboard.progress import (
    AgentCompleted,
    AgentFailed,
    AgentRecoveryStarted,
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
from erboard.reporting.html_dashboard import sanitize_project_name
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.checkpoint import (
    ReviewCheckpoint,
    delete_checkpoint,
    get_checkpoint_path,
    hydrate_state_from_checkpoint,
    load_checkpoint,
    record_agent_in_checkpoint,
    save_checkpoint,
)
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.execution import (
    AgentExecution,
    AgentExecutionStatus,
    ReviewExecution,
)
from erboard.review.results import results_from_state
from erboard.review.state import ReviewState
from erboard.review.timing import ReviewClock
from erboard.synthesis.agent import ReviewSynthesisAgent
from erboard.synthesis.validator import SynthesisValidator

_logger = get_logger(__name__)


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


@dataclass
class _FailedSpecialistEntry:
    """Tracks a non-foundation specialist that failed in the primary loop."""

    idx: int
    agent: Agent
    execution: AgentExecution
    error: Exception


def _is_recoverable_agent_failure(exc: Exception) -> bool:
    """Return True for transient LLM/provider failures eligible for end-of-loop recovery."""
    from erboard.llm.errors import (
        LLMProviderError,
        LLMResponseError,
        StructuredOutputError,
    )
    from erboard.llm.retry import is_overload_error, is_rate_limit_error

    if isinstance(
        exc,
        (LLMProviderError, LLMResponseError, StructuredOutputError, ConnectionError, TimeoutError),
    ):
        return True
    return is_overload_error(exc) or is_rate_limit_error(exc)


def _execute_and_validate_agent(
    agent: Agent,
    context: object,
    state: ReviewState,
    validator: FindingValidator,
    llm: LLMProvider | None,
) -> tuple[AgentResult, set[str], list[object]]:
    """Run an agent, coerce evidence IDs, and validate findings."""
    if llm is not None:
        if hasattr(llm, "reset_usage"):
            llm.reset_usage()
        if hasattr(llm, "active_agent"):
            llm.active_agent = agent.name

    result = agent.run(context)
    allowed_evidence_ids = state.evidence_ids_for(agent.name)
    supplied_items = [
        item for eid in allowed_evidence_ids if (item := state.get_evidence_item(eid)) is not None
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
    return result, allowed_evidence_ids, supplied_items


def _resolve_agent_usage(result: AgentResult, llm: LLMProvider | None) -> LLMUsage | None:
    """Resolve LLMUsage from an AgentResult or provider fallback."""
    return resolve_llm_usage(result, llm)


class AgentRunner:
    """Execute registered engineering review agents."""

    def __init__(
        self,
        registry: AgentRegistry | Sequence[Agent] | None = None,
        *,
        agents: Sequence[Agent] | AgentRegistry | None = None,
        llm: LLMProvider | None = None,
        provider: str = "gemini",
        model: str = "gemini-3.5-flash-lite",
        profile: str = "full",
        clock: ReviewClock | None = None,
        progress: ProgressReporter | None = None,
        fail_fast: bool = True,
        zdr: bool = False,
        thinking_level: str | None = None,
        vertex_project_from_cli: bool | None = None,
        vertex_location_from_cli: bool | None = None,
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
        self.zdr = bool(zdr)
        self.thinking_level = thinking_level
        self.vertex_project_from_cli = vertex_project_from_cli
        self.vertex_location_from_cli = vertex_location_from_cli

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
        analysis_duration_seconds: float | None = None,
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
            from erboard.llm.vertex_diagnostics import format_auth_line

            is_zdr = (
                self.zdr
                or (getattr(self.llm, "zdr", None) is True)
                or (getattr(self.llm, "_zdr", None) is True)
            )
            raw_thinking_level = self.thinking_level
            if raw_thinking_level is None:
                llm_thinking = getattr(self.llm, "thinking_level", None)
                if isinstance(llm_thinking, str) and llm_thinking.strip():
                    raw_thinking_level = llm_thinking.strip()
            auth_line = format_auth_line(
                self.provider,
                vertex_project=getattr(self.llm, "project", None),
                vertex_location=getattr(self.llm, "location", None),
                api_key=getattr(self.llm, "api_key", None),
                model=self.model,
                zdr=is_zdr,
                project_from_cli=self.vertex_project_from_cli,
                location_from_cli=self.vertex_location_from_cli,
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
                    zdr=is_zdr,
                    thinking_level=raw_thinking_level,
                )
            )
            self.progress.on_event(RepositoryAnalysisStarted())

        state: ReviewState | None = None
        current_agent_execution: AgentExecution | None = None
        agent_started: float | None = None
        successful_agents = 0
        restored_duration_s = 0.0

        try:
            analysis_started_monotonic = self.clock.monotonic()
            had_intelligence = intelligence is not None
            state = self._create_review_state(
                repository_path,
                intelligence=intelligence,
            )
            measured_analysis_duration = self.clock.monotonic() - analysis_started_monotonic
            analysis_duration = (
                analysis_duration_seconds
                if had_intelligence and analysis_duration_seconds is not None
                else measured_analysis_duration
            )
            if not had_intelligence:
                app_ctx = getattr(state.repository, "application_context", None)
                analyzed_types = list(
                    getattr(app_ctx, "types", None)
                    or getattr(app_ctx, "application_types", None)
                    or []
                )
                log_event(
                    _logger,
                    logging.INFO,
                    "repository_analysis_complete",
                    f"Static repository analysis completed in {analysis_duration:.2f}s",
                    data={
                        "project_types": analyzed_types,
                        "file_count": len(getattr(state.repository, "files", []) or []),
                        "languages": list(getattr(state.repository, "languages", {}) or {}),
                        "duration_seconds": round(analysis_duration, 3),
                    },
                    provider=self.provider,
                    model=self.model,
                )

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
                resumed_agents = hydrate_state_from_checkpoint(state, active_checkpoint)
                chk_path = get_checkpoint_path(project_name, base_dir=checkpoint_dir)
                log_event(
                    _logger,
                    logging.INFO,
                    "checkpoint_hydrated",
                    f"Hydrated {len(resumed_agents)} agent(s) from checkpoint",
                    data={
                        "resumed_agents": resumed_agents,
                        "checkpoint_path": str(chk_path),
                    },
                    provider=self.provider,
                    model=self.model,
                )

            validator = FindingValidator()
            specialist_started_monotonic = self.clock.monotonic()
            failed_agents = 0
            failed_specialists: list[_FailedSpecialistEntry] = []
            last_successful_specialist_idx = 0
            total_usage: LLMUsage | None = None

            for idx, agent in enumerate(ordered_agents, 1):
                with log_context(agent=agent.name, provider=self.provider, model=self.model):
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
                        restored_duration_s += agent_duration
                        restored_provider = (
                            chk_entry.provider
                            if chk_entry and chk_entry.provider
                            else (
                                active_checkpoint.provider
                                if active_checkpoint and active_checkpoint.provider
                                else None
                            )
                        )
                        restored_model = (
                            chk_entry.model
                            if chk_entry and chk_entry.model
                            else (
                                active_checkpoint.model
                                if active_checkpoint and active_checkpoint.model
                                else None
                            )
                        )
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
                        execution.provider = restored_provider
                        execution.model = restored_model
                        execution.completed_at = self.clock.now()
                        successful_agents += 1
                        is_foundation_agent = (
                            getattr(agent, "group", None) == AgentGroup.FOUNDATION
                            or agent.name == "repository-analyst"
                        )
                        if not is_foundation_agent:
                            last_successful_specialist_idx = idx

                        if agent_usage is not None:
                            total_usage = (
                                (total_usage + agent_usage)
                                if total_usage is not None
                                else agent_usage.model_copy()
                            )

                        resumed_in_tokens = (
                            agent_usage.input_tokens
                            if agent_usage is not None and agent_usage.input_tokens is not None
                            else 0
                        )
                        resumed_out_tokens = (
                            agent_usage.output_tokens
                            if agent_usage is not None and agent_usage.output_tokens is not None
                            else 0
                        )
                        resumed_total_tokens = (
                            agent_usage.total_tokens
                            if agent_usage is not None and agent_usage.total_tokens is not None
                            else (resumed_in_tokens + resumed_out_tokens)
                        )
                        log_event(
                            _logger,
                            logging.INFO,
                            "agent_resumed",
                            f"Restored {agent.name} from checkpoint "
                            f"({len(restored_res.findings)} findings)",
                            data={
                                "index": idx,
                                "total": total_agents,
                                "duration_seconds": round(float(agent_duration), 3),
                                "findings_count": len(restored_res.findings),
                                "input_tokens": resumed_in_tokens,
                                "output_tokens": resumed_out_tokens,
                                "total_tokens": resumed_total_tokens,
                            },
                            provider=restored_provider or self.provider,
                            model=restored_model or self.model,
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
                        log_event(
                            _logger,
                            logging.INFO,
                            "agent_skipped",
                            f"Skipped {agent.name} due to skipped dependencies",
                            data={
                                "index": idx,
                                "total": total_agents,
                                "reason": "unmet_dependencies",
                            },
                        )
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
                        log_event(
                            _logger,
                            logging.INFO,
                            "agent_skipped",
                            f"Skipped {agent.name} (should_run returned False)",
                            data={
                                "index": idx,
                                "total": total_agents,
                                "reason": "should_run_false",
                            },
                        )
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
                    execution.provider = self.provider
                    execution.model = self.model
                    current_agent_execution = execution
                    agent_started = self.clock.monotonic()

                    log_event(
                        _logger,
                        logging.INFO,
                        "agent_start",
                        f"Starting agent {agent.name} ({idx}/{total_agents})",
                        data={"index": idx, "total": total_agents},
                    )

                    try:
                        result, allowed_evidence_ids, supplied_items = _execute_and_validate_agent(
                            agent,
                            context,
                            state,
                            validator,
                            self.llm,
                        )
                    except Exception as exc:
                        from erboard.llm.errors import AuthCircuitBreakerError

                        prov_str = str(self.provider or "").strip().lower().replace("_", "-")
                        llm_cls = getattr(self.llm, "__class__", type(self.llm)).__name__
                        is_vertex = (
                            prov_str in {"vertex-ai", "vertex", "vertexai"}
                            or getattr(self.llm, "vertexai", False) is True
                        )
                        is_ollama = prov_str in {"ollama"} or llm_cls == "OllamaProvider"
                        is_openrouter = (
                            prov_str in {"openrouter"} or llm_cls == "OpenRouterProvider"
                        )
                        is_gemini = prov_str in {"gemini"} and not is_vertex

                        is_debug = bool(
                            getattr(self.progress, "debug", False)
                            or getattr(self.llm, "debug", False)
                        )

                        is_fatal = False
                        panel_title = ""
                        error_panel_text = ""
                        explanation = None

                        if is_vertex:
                            from erboard.llm.vertex_diagnostics import (
                                explain_vertex_error,
                                is_non_retryable_auth_error,
                                resolve_vertex_auth,
                            )

                            if is_non_retryable_auth_error(exc):
                                is_fatal = True
                                v_state = resolve_vertex_auth(
                                    vertex_project=getattr(self.llm, "project", None),
                                    vertex_location=getattr(self.llm, "location", None),
                                    api_key=getattr(self.llm, "api_key", None),
                                    project_from_cli=self.vertex_project_from_cli,
                                    location_from_cli=self.vertex_location_from_cli,
                                )
                                explanation = explain_vertex_error(exc, v_state)
                                if explanation is not None:
                                    error_panel_text = explanation.render(
                                        state=v_state,
                                        debug=is_debug,
                                    )
                                else:
                                    error_panel_text = (
                                        f"✗ Request failed with auth/configuration error: {exc}"
                                    )
                                panel_title = "[bold red]Vertex AI Request Error[/bold red]"

                        elif is_ollama:
                            from erboard.llm.vertex_diagnostics import check_ollama_fatal_error

                            is_fatal, panel_title, error_panel_text = check_ollama_fatal_error(
                                exc,
                                model=self.model,
                                base_url=getattr(self.llm, "base_url", None),
                                debug=is_debug,
                            )

                        elif is_openrouter:
                            from erboard.llm.vertex_diagnostics import check_openrouter_fatal_error

                            is_fatal, panel_title, error_panel_text = check_openrouter_fatal_error(
                                exc,
                                model=self.model,
                                api_key=getattr(self.llm, "api_key", None),
                                debug=is_debug,
                            )

                        elif is_gemini:
                            from erboard.llm.vertex_diagnostics import check_gemini_fatal_error

                            is_fatal, panel_title, error_panel_text = check_gemini_fatal_error(
                                exc,
                                model=self.model,
                                api_key=getattr(self.llm, "api_key", None),
                                debug=is_debug,
                            )

                        if is_fatal:
                            if self.progress is not None and hasattr(self.progress, "_stop_status"):
                                self.progress._stop_status()

                            agent_duration = self.clock.monotonic() - agent_started
                            log_event(
                                _logger,
                                logging.ERROR,
                                "agent_failed",
                                f"Agent {agent.name} failed fatally ({exc.__class__.__name__})",
                                data={
                                    "error_type": exc.__class__.__name__,
                                    "error_message": str(exc),
                                    "duration_seconds": round(float(agent_duration), 3),
                                    "is_fatal": True,
                                },
                                exc_info=True,
                            )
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

                            from rich.console import Console
                            from rich.panel import Panel

                            err_console = Console(stderr=True)
                            err_console.print(
                                Panel(
                                    error_panel_text,
                                    title=panel_title,
                                    border_style="red",
                                )
                            )

                            review_completed_at = self.clock.now()
                            review_duration = (
                                (self.clock.monotonic() - review_started_monotonic)
                                + restored_duration_s
                            ) * 1000
                            state.execution.fail(review_completed_at, review_duration)

                            raise AuthCircuitBreakerError(
                                error_panel_text, explanation=explanation
                            ) from exc

                        agent_duration = self.clock.monotonic() - agent_started
                        log_event(
                            _logger,
                            logging.ERROR,
                            "agent_failed",
                            f"Agent {agent.name} failed ({exc.__class__.__name__}): {exc}",
                            data={
                                "error_type": exc.__class__.__name__,
                                "error_message": str(exc),
                                "duration_seconds": round(float(agent_duration), 3),
                                "is_fatal": False,
                            },
                            exc_info=True,
                        )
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
                            failed_specialists.append(
                                _FailedSpecialistEntry(
                                    idx=idx,
                                    agent=agent,
                                    execution=execution,
                                    error=exc,
                                )
                            )
                            current_agent_execution = None
                            agent_started = None
                            continue

                        review_completed_at = self.clock.now()
                        review_duration = (
                            (self.clock.monotonic() - review_started_monotonic)
                            + restored_duration_s
                        ) * 1000
                        state.execution.fail(
                            review_completed_at,
                            review_duration,
                        )
                        if active_checkpoint and active_checkpoint.completed_agents:
                            completed_count = len(active_checkpoint.completed_agents)
                            sys.stderr.write(
                                f"\nProgress saved ({completed_count}/{total_agents} agents "
                                f"completed). Re-run 'erboard review {repository_path}' "
                                f"to resume from {agent.name}.\n\n"
                            )
                            sys.stderr.flush()
                        raise

                    successful_agents += 1
                    is_foundation_agent = (
                        getattr(agent, "group", None) == AgentGroup.FOUNDATION
                        or agent.name == "repository-analyst"
                    )
                    if not is_foundation_agent:
                        last_successful_specialist_idx = idx
                    agent_duration = self.clock.monotonic() - agent_started
                    current_agent_execution = None
                    agent_started = None

                    agent_usage = _resolve_agent_usage(result, self.llm)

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
                        provider=self.provider,
                        model=self.model,
                    )
                    log_event(
                        _logger,
                        logging.INFO,
                        "checkpoint_saved",
                        f"Saved checkpoint after {agent.name}",
                        data={
                            "checkpoint_path": str(
                                get_checkpoint_path(project_name, base_dir=checkpoint_dir)
                            ),
                            "completed_count": len(active_checkpoint.completed_agents),
                        },
                    )
                    log_event(
                        _logger,
                        logging.INFO,
                        "agent_complete",
                        f"Agent {agent.name} completed with {len(result.findings)} finding(s) in "
                        f"{agent_duration:.2f}s",
                        data={
                            "duration_seconds": round(float(agent_duration), 3),
                            "findings_count": len(result.findings),
                            "input_tokens": agent_usage.input_tokens if agent_usage else None,
                            "output_tokens": agent_usage.output_tokens if agent_usage else None,
                            "total_tokens": agent_usage.total_tokens if agent_usage else None,
                        },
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

            recoverable_entries = [
                entry for entry in failed_specialists if _is_recoverable_agent_failure(entry.error)
            ]
            recovery_targets = [
                entry
                for entry in recoverable_entries
                if entry.idx < last_successful_specialist_idx or len(recoverable_entries) == 1
            ]
            if recovery_targets:
                target_names = tuple(entry.agent.name for entry in recovery_targets)
                log_event(
                    _logger,
                    logging.INFO,
                    "recovery_pass_start",
                    f"Starting recovery pass for {len(target_names)} failed agent(s)",
                    data={"agents": list(target_names)},
                    provider=self.provider,
                    model=self.model,
                )
                recovery_note = (
                    f"[recovery] retrying {len(recovery_targets)} failed agent(s) "
                    f"before synthesis: {', '.join(target_names)}"
                )
                if self.progress is not None:
                    self.progress.on_event(AgentRecoveryStarted(agent_names=target_names))
                debug_sink = getattr(self.llm, "debug_sink", None)
                if debug_sink is not None:
                    debug_sink(recovery_note)
                elif self.progress is None:
                    sys.stderr.write(f"{recovery_note}\n")
                    sys.stderr.flush()

                for entry in recovery_targets:
                    with log_context(
                        agent=entry.agent.name, provider=self.provider, model=self.model
                    ):
                        recovery_context = build_agent_context(
                            repository_path,
                            review_state=state,
                            llm=self.llm,
                        )
                        current_agent_execution = entry.execution
                        recovery_started = self.clock.monotonic()
                        agent_started = recovery_started
                        recovery_status_msg = (
                            f"[recovery] [{entry.idx}/{total_agents}] {entry.agent.name}..."
                        )
                        if self.progress is not None:
                            if hasattr(self.progress, "_start_status"):
                                self.progress._start_status(recovery_status_msg)
                            elif hasattr(self.progress, "update_status"):
                                self.progress.update_status(recovery_status_msg)
                        try:
                            (
                                rec_result,
                                rec_allowed_ids,
                                rec_supplied_items,
                            ) = _execute_and_validate_agent(
                                entry.agent,
                                recovery_context,
                                state,
                                validator,
                                self.llm,
                            )
                        except Exception as rec_exc:
                            recovery_duration = self.clock.monotonic() - recovery_started
                            current_agent_execution = None
                            agent_started = None
                            entry.execution.error = str(rec_exc)
                            entry.execution.completed_at = self.clock.now()
                            entry.execution.duration_ms = (entry.execution.duration_ms or 0.0) + (
                                recovery_duration * 1000.0
                            )
                            log_event(
                                _logger,
                                logging.WARNING,
                                "recovery_agent_failed",
                                f"Recovery retry failed for {entry.agent.name}: {rec_exc}",
                                data={
                                    "error_type": rec_exc.__class__.__name__,
                                    "error_message": str(rec_exc),
                                    "duration_seconds": round(float(recovery_duration), 3),
                                },
                                exc_info=True,
                            )
                            fail_note = f"[recovery] {entry.agent.name} retry failed: {rec_exc}"
                            if debug_sink is not None:
                                debug_sink(fail_note)
                            elif self.progress is None:
                                sys.stderr.write(f"{fail_note}\n")
                                sys.stderr.flush()
                            continue

                        recovery_duration = self.clock.monotonic() - recovery_started
                        current_agent_execution = None
                        agent_started = None

                        rec_usage = _resolve_agent_usage(rec_result, self.llm)
                        prior_usage = entry.execution.usage
                        if rec_usage is not None:
                            combined_usage = (
                                (prior_usage + rec_usage) if prior_usage is not None else rec_usage
                            )
                            rec_result.usage = combined_usage
                            entry.execution.usage = combined_usage
                            total_usage = (
                                (total_usage + rec_usage)
                                if total_usage is not None
                                else rec_usage.model_copy()
                            )
                        else:
                            combined_usage = prior_usage

                        total_agent_duration_ms = (entry.execution.duration_ms or 0.0) + (
                            recovery_duration * 1000.0
                        )
                        total_agent_duration_s = total_agent_duration_ms / 1000.0

                        state.add_result(rec_result)
                        entry.execution.result = rec_result
                        entry.execution.finding_count = len(rec_result.findings)
                        entry.execution.error = None
                        entry.execution.provider = self.provider
                        entry.execution.model = self.model
                        entry.execution.completed_at = self.clock.now()
                        entry.execution.duration_ms = total_agent_duration_ms
                        entry.execution.status = AgentExecutionStatus.COMPLETED
                        failed_agents = max(0, failed_agents - 1)
                        successful_agents += 1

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
                            agent_name=entry.agent.name,
                            result=rec_result,
                            duration_seconds=total_agent_duration_s,
                            usage=combined_usage,
                            supplied_evidence_ids=rec_allowed_ids,
                            evidence_items=rec_supplied_items,
                            base_dir=checkpoint_dir,
                            provider=self.provider,
                            model=self.model,
                        )
                        log_event(
                            _logger,
                            logging.INFO,
                            "recovery_agent_complete",
                            f"Recovery retry succeeded for {entry.agent.name} "
                            f"({len(rec_result.findings)} finding(s))",
                            data={
                                "duration_seconds": round(float(total_agent_duration_s), 3),
                                "findings_count": len(rec_result.findings),
                                "input_tokens": (
                                    combined_usage.input_tokens if combined_usage else None
                                ),
                                "output_tokens": (
                                    combined_usage.output_tokens if combined_usage else None
                                ),
                                "total_tokens": (
                                    combined_usage.total_tokens if combined_usage else None
                                ),
                            },
                        )

                        if self.progress is not None:
                            self.progress.on_event(
                                AgentCompleted(
                                    agent_name=entry.agent.name,
                                    index=entry.idx,
                                    total=total_agents,
                                    duration=total_agent_duration_s,
                                    finding_count=len(rec_result.findings),
                                    usage=combined_usage,
                                )
                            )

            specialist_duration = self.clock.monotonic() - specialist_started_monotonic
            if self.progress is not None:
                self.progress.on_event(SpecialistReviewCompleted(duration=specialist_duration))

            raw_redacted = state.metadata.get("_redacted_files")
            if isinstance(raw_redacted, dict) and raw_redacted:
                total_redactions = sum(int(v) for v in raw_redacted.values())
                if total_redactions > 0:
                    redacted_msg = (
                        f"Secret scrubber redacted {total_redactions} inline secret(s) "
                        f"across {len(raw_redacted)} file(s) before transmission"
                    )
                    if self.progress is not None and hasattr(self.progress, "console"):
                        self.progress.console.print(f"[dim]{redacted_msg}[/dim]")
                    else:
                        sys.stderr.write(f"{redacted_msg}\n")
                        sys.stderr.flush()

            if active_checkpoint is not None:
                save_checkpoint(active_checkpoint, base_dir=checkpoint_dir)

            if self.progress is not None:
                self.progress.on_event(SynthesisStarted())

            synthesis_started_monotonic = self.clock.monotonic()
            synthesis_usage: LLMUsage | None = None

            with log_context(agent="synthesis", provider=self.provider, model=self.model):
                try:
                    source_findings = state.collect_source_findings()
                    state.source_findings = source_findings
                    log_event(
                        _logger,
                        logging.INFO,
                        "synthesis_start",
                        f"Starting synthesis across {len(source_findings)} source finding(s)",
                        data={"source_findings_count": len(source_findings)},
                    )

                    if self.llm is not None:
                        if hasattr(self.llm, "reset_usage"):
                            self.llm.reset_usage()
                        if hasattr(self.llm, "active_agent"):
                            self.llm.active_agent = "synthesis"

                    synthesis_agent = ReviewSynthesisAgent(llm=self.llm)
                    synthesis = synthesis_agent.synthesize(source_findings)

                    synthesis_usage = resolve_llm_usage(synthesis, self.llm)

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
                        log_event(
                            _logger,
                            logging.WARNING,
                            "synthesis_fallback",
                            f"Synthesis validation failed ({val_exc}); "
                            "falling back to deterministic synthesis",
                            data={
                                "reason": str(val_exc) or val_exc.__class__.__name__,
                                "error_type": val_exc.__class__.__name__,
                            },
                            exc_info=True,
                        )
                        sys.stderr.write(
                            f"⚠ [synthesis] Synthesis validation failed ({val_exc}); "
                            "falling back to deterministic synthesis.\n"
                        )
                        sys.stderr.flush()
                        from erboard.synthesis.deduplication import synthesize_deterministically

                        synthesis = synthesize_deterministically(source_findings)
                        synthesis.usage = synthesis_usage
                        synthesis.used_deterministic_fallback = True
                        synthesis.fallback_reason = str(val_exc) or val_exc.__class__.__name__
                        state.synthesis = synthesis
                except Exception:
                    review_completed_at = self.clock.now()
                    review_duration = (
                        (self.clock.monotonic() - review_started_monotonic) + restored_duration_s
                    ) * 1000
                    state.execution.fail(
                        review_completed_at,
                        review_duration,
                    )
                    if active_checkpoint and active_checkpoint.completed_agents:
                        completed_count = len(active_checkpoint.completed_agents)
                        sys.stderr.write(
                            f"\nProgress saved ({completed_count}/{total_agents} agents "
                            f"completed). Re-run 'erboard review {repository_path}' "
                            f"to resume.\n\n"
                        )
                        sys.stderr.flush()
                    raise

                synthesis_fallback = bool(getattr(synthesis, "used_deterministic_fallback", False))
                synthesis_fallback_reason = getattr(synthesis, "fallback_reason", None)
                if not synthesis_fallback and self.llm is not None:
                    state.execution.synthesis_provider = self.provider
                    state.execution.synthesis_model = self.model
                synthesis_duration = self.clock.monotonic() - synthesis_started_monotonic
                log_event(
                    _logger,
                    logging.INFO,
                    "synthesis_complete",
                    f"Synthesis completed ({len(synthesis.findings)} finding(s)) in "
                    f"{synthesis_duration:.2f}s",
                    data={
                        "duration_seconds": round(float(synthesis_duration), 3),
                        "findings_count": len(synthesis.findings),
                        "used_deterministic_fallback": synthesis_fallback,
                        "fallback_reason": synthesis_fallback_reason,
                        "input_tokens": synthesis_usage.input_tokens if synthesis_usage else None,
                        "output_tokens": (
                            synthesis_usage.output_tokens if synthesis_usage else None
                        ),
                        "total_tokens": synthesis_usage.total_tokens if synthesis_usage else None,
                    },
                )
            if self.progress is not None:
                self.progress.on_event(
                    SynthesisCompleted(
                        duration=synthesis_duration,
                        finding_count=len(synthesis.findings),
                        usage=synthesis_usage,
                        used_deterministic_fallback=synthesis_fallback,
                    )
                )

            review_completed_at = self.clock.now()
            total_duration_s = (
                self.clock.monotonic() - review_started_monotonic
            ) + restored_duration_s
            review_duration = total_duration_s * 1000

            state.execution.total_usage = total_usage
            state.execution.complete(
                review_completed_at,
                review_duration,
            )

            failed_agent_names = [
                ex.agent_name
                for ex in state.execution.agents
                if ex.status == AgentExecutionStatus.FAILED
            ]
            is_clean_completion = (failed_agents == 0) and (not synthesis_fallback)

            state.metadata["failed_agent_names"] = list(failed_agent_names)
            state.metadata["synthesis_fallback"] = synthesis_fallback
            state.metadata["synthesis_fallback_reason"] = synthesis_fallback_reason
            state.metadata["incomplete_review"] = not is_clean_completion

            checkpoint_retained = False
            if is_clean_completion:
                if cleanup_checkpoint:
                    delete_checkpoint(project_name, base_dir=checkpoint_dir)
            elif active_checkpoint is not None and active_checkpoint.completed_agents:
                save_checkpoint(active_checkpoint, base_dir=checkpoint_dir)
                checkpoint_retained = True
            state.metadata["checkpoint_retained"] = checkpoint_retained

            log_review_summary(
                _logger,
                findings_count=len(synthesis.findings),
                duration_seconds=total_duration_s,
                usage=total_usage,
                agents_completed=sum(
                    1
                    for ex in state.execution.agents
                    if ex.status == AgentExecutionStatus.COMPLETED
                ),
                agents_failed=sum(
                    1 for ex in state.execution.agents if ex.status == AgentExecutionStatus.FAILED
                ),
                agents_skipped=sum(
                    1 for ex in state.execution.agents if ex.status == AgentExecutionStatus.SKIPPED
                ),
                provider=self.provider,
                model=self.model,
            )

            if self.progress is not None:
                self.progress.on_event(
                    ReviewCompleted(
                        duration=total_duration_s,
                        finding_count=len(synthesis.findings),
                        successful_agents=successful_agents,
                        failed_agents=failed_agents,
                        total_usage=total_usage,
                        synthesis_fallback=synthesis_fallback,
                        synthesis_fallback_reason=synthesis_fallback_reason,
                        failed_agent_names=tuple(failed_agent_names),
                        checkpoint_retained=checkpoint_retained,
                    )
                )

            return state

        except KeyboardInterrupt:
            total_duration_s = (
                self.clock.monotonic() - review_started_monotonic
            ) + restored_duration_s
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
                    f"completed). Re-run 'erboard review {repository_path}' "
                    f"to resume from {current_name}.\n\n"
                )
                sys.stderr.flush()

            raise

        finally:
            if self.progress is not None and hasattr(self.progress, "_stop_status"):
                self.progress._stop_status()

    def run(
        self,
        repository_path: str | Path,
    ) -> list[AgentResult]:
        """Run all applicable agents and return ordered results."""

        state = self.run_review(repository_path)
        return results_from_state(state)
