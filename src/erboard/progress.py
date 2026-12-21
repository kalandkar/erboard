from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

from rich.console import Console
from rich.status import Status

from erboard.llm.models import LLMUsage

DIVIDER_LENGTH = 60


@dataclass(frozen=True)
class ReviewStarted:
    """Emitted when a review session begins."""

    repository_name: str
    profile: str
    provider: str
    model: str
    total_agents: int
    project_types: list[str] | None = None
    mode: str | None = None
    auth_line: str | None = None
    zdr: bool = False
    thinking_level: str | None = None


@dataclass(frozen=True)
class RepositoryAnalysisStarted:
    """Emitted when repository intelligence analysis begins."""


@dataclass(frozen=True)
class RepositoryAnalysisCompleted:
    """Emitted when repository intelligence analysis finishes."""

    duration: float


@dataclass(frozen=True)
class ContextDumpGenerated:
    """Emitted when repository context dump is generated."""

    filename: str
    duration: float
    total_files: int
    total_tokens: int
    total_chunks: int
    total_redactions: int = 0
    redacted_files_count: int = 0


@dataclass(frozen=True)
class ReviewPlanResolved:
    """Emitted when the dependency-expanded agent execution plan is ready."""

    total_agents: int
    plan_text: str | None = None


@dataclass(frozen=True)
class AgentStarted:
    """Emitted when an individual specialist agent starts running."""

    agent_name: str
    index: int
    total: int


@dataclass(frozen=True)
class AgentCompleted:
    """Emitted when an individual specialist agent finishes successfully."""

    agent_name: str
    index: int
    total: int
    duration: float
    finding_count: int
    usage: LLMUsage | None = None
    finding_label: str | None = None


@dataclass(frozen=True)
class AgentFailed:
    """Emitted when an individual specialist agent encounters a failure."""

    agent_name: str
    index: int
    total: int
    duration: float
    error: str
    debug_details: str | None = None


@dataclass(frozen=True)
class AgentSkipped:
    """Emitted when an agent is skipped (e.g. unmet dependencies or should_run=False)."""

    agent_name: str
    index: int
    total: int


@dataclass(frozen=True)
class AgentRecoveryStarted:
    """Emitted when failed non-foundation agents are retried before synthesis."""

    agent_names: tuple[str, ...]


@dataclass(frozen=True)
class SpecialistReviewCompleted:
    """Emitted when all specialist agents in the plan have finished."""

    duration: float


@dataclass(frozen=True)
class SynthesisStarted:
    """Emitted when findings synthesis and consolidation starts."""


@dataclass(frozen=True)
class SynthesisCompleted:
    """Emitted when findings synthesis and consolidation completes."""

    duration: float
    finding_count: int
    usage: LLMUsage | None = None
    used_deterministic_fallback: bool = False


@dataclass(frozen=True)
class ReviewCompleted:
    """Emitted when the entire review and synthesis workflow is complete."""

    duration: float
    finding_count: int
    successful_agents: int
    failed_agents: int
    total_usage: LLMUsage | None = None
    finding_label: str | None = None
    findings_summary: str | None = None
    synthesis_fallback: bool = False
    synthesis_fallback_reason: str | None = None
    failed_agent_names: tuple[str, ...] = ()
    checkpoint_retained: bool = False


@dataclass(frozen=True)
class ReviewCancelled:
    """Emitted when a review is cancelled by the user."""

    duration: float
    completed_agents: int
    total_agents: int


ProgressEvent = (
    ReviewStarted
    | RepositoryAnalysisStarted
    | RepositoryAnalysisCompleted
    | ContextDumpGenerated
    | ReviewPlanResolved
    | AgentStarted
    | AgentCompleted
    | AgentFailed
    | AgentSkipped
    | SpecialistReviewCompleted
    | SynthesisStarted
    | SynthesisCompleted
    | ReviewCompleted
    | ReviewCancelled
)


def _format_elapsed(seconds: float) -> str:
    """Format elapsed seconds for live spinner display (e.g. '45s' or '1m 05s')."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    mins, secs = divmod(total, 60)
    return f"{mins}m {secs:02d}s"


def _format_token_count(n: int) -> str:
    if n >= 1000:
        val = n / 1000
        if val == int(val):
            return f"{int(val)}k"
        return f"{val:.1f}k"
    return f"{n:,}"


def _format_tokens(usage: LLMUsage | None) -> str:
    if usage is None or usage.total_tokens is None:
        return ""
    total_str = _format_token_count(usage.total_tokens)
    if usage.input_tokens is not None and usage.output_tokens is not None:
        in_str = _format_token_count(usage.input_tokens)
        out_str = _format_token_count(usage.output_tokens)
        return f"{total_str} total: {in_str} input, {out_str} output"
    return f"{total_str} tokens"


class ProgressReporter(Protocol):
    """Protocol for components that receive review progress events."""

    def on_event(self, event: Any) -> None:
        """Handle a progress event."""
        ...


class CLIProgressReporter:
    """Live Rich-based progress reporter for CLI execution.

    Writes to stderr so stdout remains clean for machine-readable output (e.g. JSON).
    """

    _ACTIVE_INSTANCE: CLIProgressReporter | None = None

    def __init__(
        self,
        console: Console | None = None,
        *,
        debug: bool = False,
        enable_elapsed_timer: bool | None = None,
        timer_interval: float = 0.5,
    ) -> None:
        self.console = console or Console(stderr=True)
        self.debug = debug
        self.events: list[Any] = []
        self._status: Status | None = None
        self._status_text: str = ""
        self._status_started_at: float = 0.0
        self._enable_elapsed_timer = enable_elapsed_timer
        self._timer_interval = timer_interval
        self._status_lock = threading.Lock()
        self._timer_stop: threading.Event | None = None
        self._timer_thread: threading.Thread | None = None
        CLIProgressReporter._ACTIVE_INSTANCE = self

    @property
    def status_text(self) -> str:
        """Current status message text."""
        return self._status_text

    def _should_run_timer(self) -> bool:
        if self._enable_elapsed_timer is not None:
            return bool(self._enable_elapsed_timer)
        return bool(self.console.is_terminal)

    def _render_status_message(self, base_message: str, started_at: float) -> str:
        if self._should_run_timer():
            elapsed = _format_elapsed(time.monotonic() - started_at)
            return f"{base_message} [dim]({elapsed})[/dim]"
        return base_message

    def _timer_loop(self, stop_event: threading.Event) -> None:
        while not stop_event.wait(self._timer_interval):
            with self._status_lock:
                if stop_event.is_set() or self._status is None:
                    return
                display_msg = self._render_status_message(
                    self._status_text,
                    self._status_started_at,
                )
                try:
                    self._status.update(display_msg)
                except Exception:
                    return

    def _start_timer_locked(self) -> None:
        if self._status is None or not self._should_run_timer():
            return
        if self._timer_thread is not None and self._timer_thread.is_alive():
            return
        stop_event = threading.Event()
        thread = threading.Thread(
            target=self._timer_loop,
            args=(stop_event,),
            name="erboard-progress-timer",
            daemon=True,
        )
        self._timer_stop = stop_event
        self._timer_thread = thread
        thread.start()

    def update_status(self, message: str) -> None:
        """Update live status message without interrupting spinner."""
        with self._status_lock:
            self._status_text = message
            if self._status is None:
                self._status_started_at = time.monotonic()
                display_msg = self._render_status_message(message, self._status_started_at)
                self._status = self.console.status(display_msg, spinner="dots")
                self._status.start()
                self._start_timer_locked()
            else:
                display_msg = self._render_status_message(message, self._status_started_at)
                self._status.update(display_msg)

    @classmethod
    def get_active(cls) -> CLIProgressReporter | None:
        """Return the currently active CLIProgressReporter instance if available."""
        return cls._ACTIVE_INSTANCE

    def _start_status(self, message: str) -> None:
        with self._status_lock:
            now = time.monotonic()
            self._status_text = message
            self._status_started_at = now
            display_msg = self._render_status_message(message, now)
            if self._status is None:
                self._status = self.console.status(display_msg, spinner="dots")
                self._status.start()
            else:
                self._status.update(display_msg)
            self._start_timer_locked()

    def _stop_status(self) -> None:
        with self._status_lock:
            stop_event = self._timer_stop
            thread = self._timer_thread
            self._timer_stop = None
            self._timer_thread = None
            if stop_event is not None:
                stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._status_lock:
            if self._status is not None:
                try:
                    self._status.stop()
                finally:
                    self._status = None
                    self._status_text = ""

    def on_event(self, event: Any) -> None:
        """Record and render a review progress event."""
        self.events.append(event)

        divider = "─" * DIVIDER_LENGTH

        if isinstance(event, ReviewStarted):
            self.console.print("Engineering Review Board", style="bold")
            self.console.print(divider)
            self.console.print(f"Repository: [cyan]{event.repository_name}[/cyan]")
            if event.project_types:
                type_str = ", ".join(event.project_types)
                self.console.print(f"Type:       [cyan]{type_str}[/cyan]")
            elif event.project_types is not None:
                self.console.print("Type:       [cyan]unknown[/cyan]")
            if event.mode:
                self.console.print(f"Mode:       [cyan]{event.mode}[/cyan]")
            else:
                self.console.print(f"Profile:    [cyan]{event.profile.upper()}[/cyan]")
            if event.zdr and event.provider.lower() == "openrouter":
                provider_display = "OpenRouter (ZDR enforced)"
            else:
                provider_display = event.provider.capitalize()
            self.console.print(f"Provider:   [cyan]{provider_display}[/cyan]")
            if event.thinking_level:
                self.console.print(
                    f"Model:      [cyan]{event.model}[/cyan] (thinking: {event.thinking_level})"
                )
            else:
                self.console.print(f"Model:      [cyan]{event.model}[/cyan]")
            if event.auth_line:
                self.console.print(event.auth_line)
            self.console.print()

        elif isinstance(event, RepositoryAnalysisStarted):
            self._start_status("Analyzing repository...")

        elif isinstance(event, RepositoryAnalysisCompleted):
            self._stop_status()
            self.console.print(
                f"[green]✓[/green] Repository analysis completed                    "
                f"[dim]{event.duration:.2f}s[/dim]"
            )

        elif isinstance(event, ContextDumpGenerated):
            self._stop_status()
            token_str = _format_token_count(event.total_tokens)
            self.console.print(
                f"[green]✓[/green] Context dump generated ({event.filename})              "
                f"[dim]{event.duration:.2f}s[/dim]  "
                f"[dim]({event.total_files} files, {token_str} est. tokens, "
                f"{event.total_chunks} chunks)[/dim]"
            )
            if event.total_redactions > 0:
                self.console.print(
                    f"  [dim]Secret scrubber redacted {event.total_redactions} inline secret(s) "
                    f"across {event.redacted_files_count} file(s) before transmission[/dim]"
                )

        elif isinstance(event, ReviewPlanResolved):
            self.console.print()
            if event.plan_text:
                self.console.print(f"Review plan: [bold]{event.plan_text}[/bold]")
            else:
                self.console.print(f"Review plan: [bold]{event.total_agents}[/bold] agents")
            self.console.print()

        elif isinstance(event, AgentStarted):
            self._start_status(f"[{event.index}/{event.total}] {event.agent_name}...")

        elif isinstance(event, AgentCompleted):
            self._stop_status()
            if event.finding_label:
                findings_label = event.finding_label
            else:
                findings_label = (
                    "1 finding" if event.finding_count == 1 else f"{event.finding_count} findings"
                )
            token_label = ""
            if event.usage and event.usage.total_tokens is not None:
                token_str = _format_tokens(event.usage)
                if token_str:
                    token_label = f"  [dim]({token_str})[/dim]"

            self.console.print(
                f"[green]✓[/green] [{event.index:>2}/{event.total}] {event.agent_name:<28} "
                f"[dim]{event.duration:.2f}s[/dim]  {findings_label}{token_label}",
                soft_wrap=True,
            )

        elif isinstance(event, AgentFailed):
            self._stop_status()
            self.console.print(
                f"[red]✗[/red] [{event.index:>2}/{event.total}] {event.agent_name:<28} "
                f"[dim]{event.duration:.2f}s[/dim]  [red]failed[/red]",
                soft_wrap=True,
            )
            if event.error:
                first_line = str(event.error).strip().splitlines()[0]
                self.console.print(f"      [dim red]Error: {first_line}[/dim red]")
            if self.debug and event.debug_details:
                for line in event.debug_details.splitlines():
                    self.console.print(f"      [dim red]{line}[/dim red]")

        elif isinstance(event, AgentSkipped):
            self._stop_status()
            self.console.print(
                f"[dim]- [{event.index:>2}/{event.total}] {event.agent_name:<28} "
                f"       skipped[/dim]",
                soft_wrap=True,
            )

        elif isinstance(event, AgentRecoveryStarted):
            self._stop_status()
            names = ", ".join(event.agent_names)
            self.console.print(
                f"[yellow]\\[recovery][/yellow] retrying {len(event.agent_names)} failed agent(s) "
                f"before synthesis: {names}",
                soft_wrap=True,
            )
            self._start_status(f"[recovery] retrying {names}...")

        elif isinstance(event, SpecialistReviewCompleted):
            self._stop_status()
            self.console.print()
            self.console.print(
                f"[green]✓[/green] Specialist review completed                    "
                f"[dim]{event.duration:.2f}s[/dim]"
            )
            self.console.print()

        elif isinstance(event, SynthesisStarted):
            self._start_status("Synthesizing findings...")

        elif isinstance(event, SynthesisCompleted):
            self._stop_status()
            token_label = ""
            if event.usage and event.usage.total_tokens is not None:
                token_str = _format_tokens(event.usage)
                if token_str:
                    token_label = f"  [dim]({token_str})[/dim]"

            if event.used_deterministic_fallback:
                self.console.print(
                    "[yellow]⚠[/yellow] Synthesis completed (deterministic fallback) "
                    f"[dim]{event.duration:.2f}s[/dim]{token_label}",
                    soft_wrap=True,
                )
            else:
                self.console.print(
                    f"[green]✓[/green] Synthesis completed                              "
                    f"[dim]{event.duration:.2f}s[/dim]{token_label}",
                    soft_wrap=True,
                )

        elif isinstance(event, ReviewCompleted):
            self._stop_status()
            self.console.print()
            self.console.print(divider)
            if event.failed_agents > 0 or event.synthesis_fallback:
                self.console.print("[yellow]Review completed with warnings[/yellow]", style="bold")
                total = event.successful_agents + event.failed_agents
                self.console.print(
                    f"Agents completed: [bold]{event.successful_agents}/{total}[/bold]"
                )
                if event.failed_agents > 0:
                    self.console.print(f"Agent failures:   [red]{event.failed_agents}[/red]")
                if event.synthesis_fallback:
                    self.console.print(
                        "Synthesis mode:   [yellow]deterministic fallback (LLM failed)[/yellow]"
                    )
            else:
                self.console.print("[bold]Review completed[/bold]")
            if event.finding_label:
                detail = f" ({event.findings_summary})" if event.findings_summary else ""
                self.console.print(
                    f"{event.finding_label}: [bold]{event.finding_count}[/bold]{detail}"
                )
            else:
                self.console.print(f"Findings: [bold]{event.finding_count}[/bold]")
            self.console.print(f"Duration: [dim]{event.duration:.2f}s[/dim]")
            if event.total_usage and event.total_usage.total_tokens is not None:
                usage = event.total_usage
                in_tok = f"{usage.input_tokens:,}" if usage.input_tokens is not None else "-"
                out_tok = f"{usage.output_tokens:,}" if usage.output_tokens is not None else "-"
                tot_tok = f"{usage.total_tokens:,}"
                self.console.print(f"Input tokens (prompt):      [bold]{in_tok}[/bold]")
                self.console.print(f"Output tokens (completion):  [bold]{out_tok}[/bold]")
                self.console.print(f"Total tokens:               [bold]{tot_tok}[/bold]")
            self.console.print(divider)

        elif isinstance(event, ReviewCancelled):
            self._stop_status()
            self.console.print()
            self.console.print("[yellow]Review cancelled by user.[/yellow]")
            self.console.print(
                f"Completed agents: [bold]{event.completed_agents}/{event.total_agents}[/bold]"
            )
            self.console.print(f"Duration: [dim]{event.duration:.2f}s[/dim]")
