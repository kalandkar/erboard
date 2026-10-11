from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from rich.console import Console
from rich.status import Status

DIVIDER_LENGTH = 60


@dataclass(frozen=True)
class ReviewStarted:
    """Emitted when a review session begins."""

    repository_name: str
    profile: str
    provider: str
    model: str
    total_agents: int


@dataclass(frozen=True)
class RepositoryAnalysisStarted:
    """Emitted when repository intelligence analysis begins."""


@dataclass(frozen=True)
class RepositoryAnalysisCompleted:
    """Emitted when repository intelligence analysis finishes."""

    duration: float


@dataclass(frozen=True)
class ReviewPlanResolved:
    """Emitted when the dependency-expanded agent execution plan is ready."""

    total_agents: int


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


@dataclass(frozen=True)
class AgentFailed:
    """Emitted when an individual specialist agent encounters a failure."""

    agent_name: str
    index: int
    total: int
    duration: float
    error: str


@dataclass(frozen=True)
class AgentSkipped:
    """Emitted when an agent is skipped (e.g. unmet dependencies or should_run=False)."""

    agent_name: str
    index: int
    total: int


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


@dataclass(frozen=True)
class ReviewCompleted:
    """Emitted when the entire review and synthesis workflow is complete."""

    duration: float
    finding_count: int
    successful_agents: int
    failed_agents: int


ProgressEvent = (
    ReviewStarted
    | RepositoryAnalysisStarted
    | RepositoryAnalysisCompleted
    | ReviewPlanResolved
    | AgentStarted
    | AgentCompleted
    | AgentFailed
    | AgentSkipped
    | SpecialistReviewCompleted
    | SynthesisStarted
    | SynthesisCompleted
    | ReviewCompleted
)


class ProgressReporter(Protocol):
    """Protocol for components that receive review progress events."""

    def on_event(self, event: Any) -> None:
        """Handle a progress event."""
        ...


class CLIProgressReporter:
    """Live Rich-based progress reporter for CLI execution.

    Writes to stderr so stdout remains clean for machine-readable output (e.g. JSON).
    """

    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console(stderr=True)
        self.events: list[Any] = []
        self._status: Status | None = None

    def _start_status(self, message: str) -> None:
        if self._status is None:
            self._status = self.console.status(message, spinner="dots")
            self._status.start()
        else:
            self._status.update(message)

    def _stop_status(self) -> None:
        if self._status is not None:
            self._status.stop()
            self._status = None

    def on_event(self, event: Any) -> None:
        """Record and render a review progress event."""
        self.events.append(event)

        divider = "─" * DIVIDER_LENGTH

        if isinstance(event, ReviewStarted):
            self.console.print("Engineering Review Board", style="bold")
            self.console.print(divider)
            self.console.print(f"Repository: [cyan]{event.repository_name}[/cyan]")
            self.console.print(f"Profile:    [cyan]{event.profile.upper()}[/cyan]")
            self.console.print(f"Provider:   [cyan]{event.provider.capitalize()}[/cyan]")
            self.console.print(f"Model:      [cyan]{event.model}[/cyan]")
            self.console.print()

        elif isinstance(event, RepositoryAnalysisStarted):
            self._start_status("Analyzing repository...")

        elif isinstance(event, RepositoryAnalysisCompleted):
            self._stop_status()
            self.console.print(
                f"[green]✓[/green] Repository analysis completed                    "
                f"[dim]{event.duration:.2f}s[/dim]"
            )

        elif isinstance(event, ReviewPlanResolved):
            self.console.print()
            self.console.print(f"Review plan: [bold]{event.total_agents}[/bold] agents")
            self.console.print()

        elif isinstance(event, AgentStarted):
            self._start_status(f"[{event.index}/{event.total}] {event.agent_name}...")

        elif isinstance(event, AgentCompleted):
            self._stop_status()
            findings_label = (
                "1 finding" if event.finding_count == 1 else f"{event.finding_count} findings"
            )
            self.console.print(
                f"[green]✓[/green] [{event.index:>2}/{event.total}] {event.agent_name:<32} "
                f"[dim]{event.duration:.2f}s[/dim]  {findings_label}"
            )

        elif isinstance(event, AgentFailed):
            self._stop_status()
            self.console.print(
                f"[red]✗[/red] [{event.index:>2}/{event.total}] {event.agent_name:<32} "
                f"[dim]{event.duration:.2f}s[/dim]  [red]failed[/red]"
            )

        elif isinstance(event, AgentSkipped):
            self._stop_status()
            self.console.print(
                f"[dim]- [{event.index:>2}/{event.total}] {event.agent_name:<32} "
                f"       skipped[/dim]"
            )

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
            self.console.print(
                f"[green]✓[/green] Synthesis completed                              "
                f"[dim]{event.duration:.2f}s[/dim]"
            )

        elif isinstance(event, ReviewCompleted):
            self._stop_status()
            self.console.print()
            self.console.print(divider)
            if event.failed_agents > 0:
                self.console.print("[yellow]Review completed with warnings[/yellow]", style="bold")
                total = event.successful_agents + event.failed_agents
                self.console.print(
                    f"Agents completed: [bold]{event.successful_agents}/{total}[/bold]"
                )
                self.console.print(f"Agent failures:   [red]{event.failed_agents}[/red]")
            else:
                self.console.print("[bold]Review completed[/bold]")
            self.console.print(f"Findings: [bold]{event.finding_count}[/bold]")
            self.console.print(f"Duration: [dim]{event.duration:.2f}s[/dim]")
            self.console.print(divider)
