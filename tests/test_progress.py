from __future__ import annotations

import io
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from erboard.agents.runner import AgentRunner
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.progress import (
    AgentCompleted,
    AgentFailed,
    AgentSkipped,
    AgentStarted,
    CLIProgressReporter,
    RepositoryAnalysisCompleted,
    RepositoryAnalysisStarted,
    ReviewCancelled,
    ReviewCompleted,
    ReviewPlanResolved,
    ReviewStarted,
    SpecialistReviewCompleted,
    SynthesisCompleted,
    SynthesisStarted,
    _format_elapsed,
)
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.profile_resolver import ReviewProfileResolver
from erboard.review.profiles import ReviewProfile


class DummySpecialist(Agent):
    """Test specialist producing predetermined findings."""

    def __init__(
        self,
        name: str,
        findings_count: int = 1,
        should_fail: bool = False,
        dependencies: list[str] | None = None,
    ) -> None:
        self.name = name
        self.description = f"Test specialist {name}"
        self.findings_count = findings_count
        self.should_fail = should_fail
        self._dependencies = dependencies or ["repository-analyst"]

    @property
    def dependencies(self) -> list[str]:
        return self._dependencies

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.ARCHITECTURE, FindingCategory.GENERAL})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        if self.should_fail:
            raise RuntimeError(f"Agent {self.name} deliberate failure")

        ev_id = f"ev-{self.name}"
        if context.review_state:
            context.review_state.register_evidence(self.name, {ev_id})

        findings = [
            Finding(
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                title=f"Finding {idx + 1} from {self.name}",
                description="Description",
                impact="Impact",
                recommendation="Fix",
                confidence=0.9,
                evidence_ids=[ev_id],
            )
            for idx in range(self.findings_count)
        ]
        return AgentResult(
            agent_name=self.name,
            summary=f"Run of {self.name}",
            findings=findings,
        )


def test_progress_events_basic_lifecycle() -> None:
    """Verify that all review lifecycle events can be recorded and rendered."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(
        ReviewStarted(
            repository_name="test-repo",
            profile="quality",
            provider="gemini",
            model="gemini-3.1-flash-lite",
            total_agents=5,
        )
    )
    reporter.on_event(RepositoryAnalysisStarted())
    reporter.on_event(RepositoryAnalysisCompleted(duration=2.41))
    reporter.on_event(ReviewPlanResolved(total_agents=5))
    reporter.on_event(AgentStarted(agent_name="architecture", index=1, total=5))
    reporter.on_event(
        AgentCompleted(
            agent_name="architecture",
            index=1,
            total=5,
            duration=8.73,
            finding_count=2,
        )
    )
    reporter.on_event(SpecialistReviewCompleted(duration=15.0))
    reporter.on_event(SynthesisStarted())
    reporter.on_event(SynthesisCompleted(duration=1.84, finding_count=2))
    reporter.on_event(
        ReviewCompleted(
            duration=19.25,
            finding_count=2,
            successful_agents=1,
            failed_agents=0,
        )
    )

    rendered = output_stream.getvalue()
    assert "Engineering Review Board" in rendered
    assert "Repository: test-repo" in rendered
    assert "Profile:    QUALITY" in rendered
    assert "Provider:   Gemini" in rendered
    assert "Repository analysis completed" in rendered
    assert "2.41s" in rendered
    assert "Review plan: 5 agents" in rendered
    assert "[ 1/5] architecture" in rendered
    assert "8.73s  2 findings" in rendered
    assert "Specialist review completed" in rendered
    assert "Synthesis completed" in rendered
    assert "Review completed" in rendered
    assert "Findings: 2" in rendered
    assert "Duration: 19.25s" in rendered


def test_progress_runner_end_to_end_counts(tmp_path: Path) -> None:
    """Verify that AgentRunner populates progress events with accurate agent and finding counts."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")

    from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent
    from erboard.llm.mock import MockLLMProvider

    mock_llm = MockLLMProvider('{"summary": "Analysis", "confidence": 0.9, "key_observations": []}')
    repo_agent = RepositoryAnalystAgent(llm=mock_llm)
    spec1 = DummySpecialist(name="architecture", findings_count=2)
    spec2 = DummySpecialist(name="code-quality", findings_count=1)

    runner = AgentRunner(
        agents=[repo_agent, spec1, spec2],
        profile="quality",
        llm=mock_llm,
        progress=reporter,
    )

    state = runner.run_review(tmp_path)
    assert state.synthesis is not None

    # Verify event types emitted
    event_types = [type(e) for e in reporter.events]
    assert ReviewStarted in event_types
    assert RepositoryAnalysisStarted in event_types
    assert RepositoryAnalysisCompleted in event_types
    assert ReviewPlanResolved in event_types
    assert AgentStarted in event_types
    assert AgentCompleted in event_types
    assert SpecialistReviewCompleted in event_types
    assert SynthesisStarted in event_types
    assert SynthesisCompleted in event_types
    assert ReviewCompleted in event_types

    # Verify agent count in plan
    plan_event = next(e for e in reporter.events if isinstance(e, ReviewPlanResolved))
    assert plan_event.total_agents == 3

    # Verify finding counts on completed agents
    completed_events = [e for e in reporter.events if isinstance(e, AgentCompleted)]
    by_name = {e.agent_name: e for e in completed_events}
    assert by_name["architecture"].finding_count == 2
    assert by_name["code-quality"].finding_count == 1
    assert by_name["repository-analyst"].finding_count == 0

    rendered = output_stream.getvalue()
    assert "2 findings" in rendered
    assert "1 finding" in rendered
    assert "0 findings" in rendered


def test_progress_profile_dependency_expanded_count() -> None:
    """Verify that profile resolution + dependency expansion accurately reports total agents."""
    from erboard.agents.defaults import create_default_agent_registry

    mock_llm = MagicMock()
    registry = create_default_agent_registry(mock_llm)

    profile_resolver = ReviewProfileResolver(registry)
    requested = profile_resolver.resolve(ReviewProfile.QUALITY)
    assert len(requested) == 4

    execution_plan = AgentDependencyResolver(registry.all()).resolve(requested)
    # Repository analyst must be added as dependency -> 5 agents
    assert len(execution_plan) == 5

    output_stream = io.StringIO()
    reporter = CLIProgressReporter(console=Console(file=output_stream, force_terminal=False))
    reporter.on_event(ReviewPlanResolved(total_agents=len(execution_plan)))

    assert "Review plan: 5 agents" in output_stream.getvalue()


def test_progress_handles_agent_failure(tmp_path: Path) -> None:
    """Verify that AgentFailed is emitted and recorded without crashing progress reporting."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")

    from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent
    from erboard.llm.mock import MockLLMProvider

    mock_llm = MockLLMProvider('{"summary": "Analysis", "confidence": 0.9, "key_observations": []}')
    repo_agent = RepositoryAnalystAgent(llm=mock_llm)
    failing_agent = DummySpecialist(name="broken-specialist", should_fail=True)

    runner = AgentRunner(
        agents=[repo_agent, failing_agent],
        profile="custom",
        llm=mock_llm,
        progress=reporter,
    )

    with pytest.raises(RuntimeError, match="deliberate failure"):
        runner.run_review(tmp_path)

    failed_events = [e for e in reporter.events if isinstance(e, AgentFailed)]
    assert len(failed_events) == 1
    assert failed_events[0].agent_name == "broken-specialist"
    assert "deliberate failure" in failed_events[0].error

    rendered = output_stream.getvalue()
    assert "broken-specialist" in rendered
    assert "failed" in rendered


def test_progress_handles_skipped_agent() -> None:
    """Verify that AgentSkipped event is recorded and rendered."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(AgentSkipped(agent_name="frontend-engineering", index=5, total=25))

    rendered = output_stream.getvalue()
    assert "frontend-engineering" in rendered
    assert "skipped" in rendered


def test_progress_review_completed_with_warnings() -> None:
    """Verify summary display when there are failed agents."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(
        ReviewCompleted(
            duration=30.0,
            finding_count=5,
            successful_agents=4,
            failed_agents=1,
        )
    )

    rendered = output_stream.getvalue()
    assert "Review completed with warnings" in rendered
    assert "Agents completed: 4/5" in rendered
    assert "Agent failures:   1" in rendered
    assert "Findings: 5" in rendered


def test_progress_default_writes_to_stderr() -> None:
    """Verify that CLIProgressReporter defaults to stderr and does not write to stdout."""
    import sys

    reporter = CLIProgressReporter()
    assert reporter.console.file is sys.stderr


def test_progress_cancellation_renders_correctly() -> None:
    """Verify that ReviewCancelled event renders correctly and omits completion divider."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(
        ReviewCancelled(
            duration=18.42,
            completed_agents=2,
            total_agents=23,
        )
    )

    rendered = output_stream.getvalue()
    assert "Review cancelled by user." in rendered
    assert "Completed agents: 2/23" in rendered
    assert "18.42s" in rendered
    assert "Review completed" not in rendered


def test_progress_cancellation_stops_active_status() -> None:
    """Verify that ReviewCancelled stops and cleans up active spinner status."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(AgentStarted(agent_name="code-quality", index=3, total=5))
    assert reporter._status is not None

    reporter.on_event(
        ReviewCancelled(
            duration=10.5,
            completed_agents=2,
            total_agents=5,
        )
    )
    assert reporter._status is None


def test_progress_header_displays_project_types() -> None:
    """Verify that ReviewStarted displays detected project Type: aligned under Repository:."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(
        ReviewStarted(
            repository_name="engineering-review-board",
            profile="AUTO",
            provider="Gemini",
            model="gemini-3.5-flash-lite",
            total_agents=13,
            project_types=["cli", "tooling"],
        )
    )

    rendered = output_stream.getvalue()
    expected_lines = [
        "Repository: engineering-review-board",
        "Type:       cli, tooling",
        "Profile:    AUTO",
        "Provider:   Gemini",
        "Model:      gemini-3.5-flash-lite",
    ]
    for line in expected_lines:
        assert line in rendered


def test_progress_header_displays_unknown_or_omitted_project_types() -> None:
    """Verify that unknown project types display 'Type: unknown' and None omits Type:."""
    # Unknown
    output_unknown = io.StringIO()
    console_unknown = Console(file=output_unknown, force_terminal=False)
    reporter_unknown = CLIProgressReporter(console=console_unknown)
    reporter_unknown.on_event(
        ReviewStarted(
            repository_name="unknown-repo",
            profile="AUTO",
            provider="Gemini",
            model="gemini-3.5-flash-lite",
            total_agents=10,
            project_types=["unknown"],
        )
    )
    assert "Type:       unknown" in output_unknown.getvalue()

    # None (omitted)
    output_none = io.StringIO()
    console_none = Console(file=output_none, force_terminal=False)
    reporter_none = CLIProgressReporter(console=console_none)
    reporter_none.on_event(
        ReviewStarted(
            repository_name="synthetic-repo",
            profile="AUTO",
            provider="Gemini",
            model="gemini-3.5-flash-lite",
            total_agents=10,
            project_types=None,
        )
    )
    assert "Type:" not in output_none.getvalue()


def test_progress_header_displays_openrouter_zdr_enforced() -> None:
    """Verify ReviewStarted with zdr=True on OpenRouter displays 'OpenRouter (ZDR enforced)'."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(
        ReviewStarted(
            repository_name="private-repo",
            profile="auto",
            provider="openrouter",
            model="anthropic/claude-3.5-sonnet",
            total_agents=5,
            auth_line=(
                "Auth: OpenRouter (ZDR enforced) · API key configured via ERB_OPENROUTER_API_KEY"
            ),
            zdr=True,
        )
    )

    rendered = output_stream.getvalue()
    assert "Provider:   OpenRouter (ZDR enforced)" in rendered
    assert "Auth: OpenRouter (ZDR enforced)" in rendered


def test_progress_renders_debug_details_when_debug_enabled() -> None:
    """Verify that CLIProgressReporter renders debug details only when debug is True."""
    # Debug disabled: only first line
    output_stream1 = io.StringIO()
    reporter_normal = CLIProgressReporter(
        console=Console(file=output_stream1, force_terminal=False),
        debug=False,
    )
    details_msg = (
        "Validation error details:\n- summary: Field required\nRaw LLM response preview:\n{}"
    )
    reporter_normal.on_event(
        AgentFailed(
            agent_name="repository-analyst",
            index=1,
            total=5,
            duration=1.2,
            error="LLM response failed RepositoryAnalystResult validation.",
            debug_details=details_msg,
        )
    )
    rendered1 = output_stream1.getvalue()
    assert "Error: LLM response failed RepositoryAnalystResult validation." in rendered1
    assert "Field required" not in rendered1

    # Debug enabled: full details rendered
    output_stream2 = io.StringIO()
    reporter_debug = CLIProgressReporter(
        console=Console(file=output_stream2, force_terminal=False),
        debug=True,
    )
    reporter_debug.on_event(
        AgentFailed(
            agent_name="repository-analyst",
            index=1,
            total=5,
            duration=1.2,
            error="LLM response failed RepositoryAnalystResult validation.",
            debug_details=details_msg,
        )
    )
    rendered2 = output_stream2.getvalue()
    assert "Error: LLM response failed RepositoryAnalystResult validation." in rendered2
    assert "Validation error details:" in rendered2
    assert "- summary: Field required" in rendered2


def test_cli_progress_reporter_recovery_and_synthesis_fallback_warnings() -> None:
    from erboard.progress import (
        AgentRecoveryStarted,
        CLIProgressReporter,
        ReviewCompleted,
        SynthesisCompleted,
    )

    output_stream = io.StringIO()
    reporter = CLIProgressReporter(console=Console(file=output_stream, force_terminal=False))

    reporter.on_event(AgentRecoveryStarted(agent_names=("scalability",)))
    reporter.on_event(
        SynthesisCompleted(duration=0.4, finding_count=4, used_deterministic_fallback=True)
    )
    reporter.on_event(
        ReviewCompleted(
            duration=12.5,
            finding_count=4,
            successful_agents=23,
            failed_agents=0,
            synthesis_fallback=True,
            checkpoint_retained=True,
        )
    )

    rendered = output_stream.getvalue()
    assert "[recovery] retrying 1 failed agent(s) before synthesis: scalability" in rendered
    assert "Synthesis completed (deterministic fallback)" in rendered
    assert "Review completed with warnings" in rendered
    assert "Agents completed: 23/23" in rendered
    assert "Synthesis mode:   deterministic fallback (LLM failed)" in rendered


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (-1.0, "0s"),
        (0, "0s"),
        (0.9, "0s"),
        (12.4, "12s"),
        (45, "45s"),
        (59.9, "59s"),
        (60, "1m 00s"),
        (65, "1m 05s"),
        (118, "1m 58s"),
        (138, "2m 18s"),
    ],
)
def test_format_elapsed(seconds: float, expected: str) -> None:
    """Verify elapsed time formatting for sub-minute and multi-minute durations."""
    assert _format_elapsed(seconds) == expected


@pytest.mark.parametrize(
    ("start_event", "stop_event"),
    [
        (
            AgentStarted(agent_name="dependency-security", index=6, total=24),
            AgentCompleted(
                agent_name="dependency-security",
                index=6,
                total=24,
                duration=18.73,
                finding_count=2,
            ),
        ),
        (
            AgentStarted(agent_name="architecture", index=2, total=24),
            AgentFailed(
                agent_name="architecture",
                index=2,
                total=24,
                duration=4.2,
                error="boom",
            ),
        ),
        (
            SynthesisStarted(),
            SynthesisCompleted(duration=3.1, finding_count=5),
        ),
        (
            AgentStarted(agent_name="code-quality", index=3, total=5),
            ReviewCancelled(duration=10.5, completed_agents=2, total_agents=5),
        ),
    ],
)
def test_live_timer_updates_and_stops_cleanly(start_event: object, stop_event: object) -> None:
    """Verify live timer updates status text while active and cleans up on completion events."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(
        console=console,
        enable_elapsed_timer=True,
        timer_interval=0.02,
    )

    updated_messages: list[str] = []
    ticked = threading.Event()

    def _spy_console_status(message: str, spinner: str = "dots") -> MagicMock:
        mock_status = MagicMock()
        updated_messages.append(message)

        def _record_update(new_msg: str) -> None:
            updated_messages.append(new_msg)
            ticked.set()

        mock_status.update.side_effect = _record_update
        return mock_status

    console.status = _spy_console_status  # type: ignore[method-assign]

    reporter.on_event(start_event)
    thread = reporter._timer_thread
    assert thread is not None
    assert thread.is_alive()

    # Backdate start time so next timer tick formats a minute+ elapsed string too
    reporter._status_started_at -= 72.0
    assert ticked.wait(timeout=1.0), "Expected live timer thread to tick and update status"
    assert any("[dim](0s)[/dim]" in msg for msg in updated_messages)
    assert any("[dim](1m 1" in msg and "s)[/dim]" in msg for msg in updated_messages)

    # Base status_text must remain free of elapsed timer suffix
    assert "[dim](" not in reporter.status_text

    reporter.on_event(stop_event)
    assert reporter._status is None
    assert reporter._timer_thread is None
    assert not thread.is_alive()

    if isinstance(stop_event, AgentCompleted):
        rendered = output_stream.getvalue()
        assert "[ 6/24] dependency-security" in rendered
        assert "18.73s  2 findings" in rendered
        assert "(0s)" not in rendered
        assert "(1m " not in rendered


def test_live_timer_disabled_for_non_tty_and_explicit_false() -> None:
    """Verify non-TTY consoles and explicit opt-out never spawn timer threads."""
    from erboard.progress import AgentRecoveryStarted

    non_tty_reporter = CLIProgressReporter(
        console=Console(file=io.StringIO(), force_terminal=False)
    )
    non_tty_reporter.on_event(AgentStarted(agent_name="security", index=1, total=4))
    assert non_tty_reporter._timer_thread is None
    assert "[dim](" not in non_tty_reporter.status_text
    non_tty_reporter.on_event(AgentRecoveryStarted(agent_names=("security",)))
    assert non_tty_reporter._timer_thread is None
    non_tty_reporter.on_event(SynthesisStarted())
    assert non_tty_reporter._timer_thread is None
    non_tty_reporter._stop_status()

    opt_out_reporter = CLIProgressReporter(
        console=Console(file=io.StringIO(), force_terminal=True),
        enable_elapsed_timer=False,
    )
    opt_out_reporter.on_event(AgentStarted(agent_name="security", index=1, total=4))
    assert opt_out_reporter._timer_thread is None
    opt_out_reporter._stop_status()

    assert not any(
        t.name == "erboard-progress-timer" and t.is_alive() for t in threading.enumerate()
    )


def test_live_timer_recovery_and_update_status_no_suffix_stacking() -> None:
    """Verify recovery starts the live timer and update_status keeps base text clean."""
    from erboard.progress import AgentRecoveryStarted

    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(
        console=console,
        enable_elapsed_timer=True,
        timer_interval=0.02,
    )

    updated_messages: list[str] = []
    ticked = threading.Event()

    def _spy_console_status(message: str, spinner: str = "dots") -> MagicMock:
        mock_status = MagicMock()
        updated_messages.append(message)

        def _record_update(new_msg: str) -> None:
            updated_messages.append(new_msg)
            ticked.set()

        mock_status.update.side_effect = _record_update
        return mock_status

    console.status = _spy_console_status  # type: ignore[method-assign]

    reporter.on_event(AgentRecoveryStarted(agent_names=("scalability",)))
    thread = reporter._timer_thread
    assert thread is not None
    assert thread.is_alive()
    assert ticked.wait(timeout=1.0)

    reporter.update_status("Retrying JSON format...")
    reporter.update_status(reporter.status_text)
    assert reporter.status_text == "Retrying JSON format..."
    assert updated_messages[-1].count("[dim](") == 1

    # Simulate exception teardown path
    reporter._stop_status()
    assert reporter._status is None
    assert reporter._timer_thread is None
    assert not thread.is_alive()
