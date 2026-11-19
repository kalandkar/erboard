from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from erboard.agents.runner import AgentRunner
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.review.execution import (
    AgentExecution,
    AgentExecutionStatus,
    ReviewExecution,
)
from erboard.review.timing import ReviewClock


class FakeClock(ReviewClock):
    def __init__(self) -> None:
        self._now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
        self._mono = 100.0

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        self._mono += 0.5
        return self._mono


class SuccessfulAgent(Agent):
    name = "successful-agent"
    description = "Succeeds."

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        if context.review_state is not None:
            context.review_state.register_evidence(self.name, {"ev-1234567890abcdef"})

        return AgentResult(
            agent_name=self.name,
            summary="Success",
            findings=[
                Finding(
                    category=FindingCategory.ARCHITECTURE,
                    severity=FindingSeverity.LOW,
                    title="Clean module",
                    description="Good structure.",
                    impact="Maintainability",
                    recommendation="Keep it up",
                    confidence=1.0,
                    evidence_ids=["ev-1234567890abcdef"],
                )
            ],
        )


class SkippedAgent(Agent):
    name = "skipped-agent"
    description = "Always skipped."

    def should_run(self, context: AgentContext) -> bool:
        return False

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="Should not run")


class DependencySkippedAgent(Agent):
    name = "dependency-skipped"
    description = "Skipped because dependency was skipped."

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("skipped-agent",)

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="Should not run")


class FailingAgent(Agent):
    name = "failing-agent"
    description = "Throws an error."

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        raise RuntimeError("Agent failure occurred.")


def test_agent_execution_defaults_to_pending() -> None:
    execution = AgentExecution(agent_name="architecture")

    assert execution.status == AgentExecutionStatus.PENDING
    assert execution.finding_count == 0
    assert execution.error is None
    assert execution.result is None


def test_review_execution_complete_counts_findings() -> None:
    started = datetime.now(UTC)

    execution = ReviewExecution(
        repository_name="example",
        repository_path="/tmp/example",
        provider="gemini",
        model="test-model",
        started_at=started,
        agents=[
            AgentExecution(
                agent_name="architecture",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=2,
            ),
            AgentExecution(
                agent_name="repository-analyst",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=3,
            ),
        ],
    )

    completed = datetime.now(UTC)

    execution.complete(
        completed_at=completed,
        duration_ms=1234.5,
    )

    assert execution.status == AgentExecutionStatus.COMPLETED
    assert execution.duration_ms == 1234.5
    assert execution.total_findings == 5


def test_review_execution_fail_counts_findings() -> None:
    started = datetime.now(UTC)

    execution = ReviewExecution(
        repository_name="example",
        repository_path="/tmp/example",
        provider="gemini",
        model="test-model",
        started_at=started,
        agents=[
            AgentExecution(
                agent_name="architecture",
                status=AgentExecutionStatus.COMPLETED,
                finding_count=1,
            ),
            AgentExecution(
                agent_name="failing-agent",
                status=AgentExecutionStatus.FAILED,
                error="boom",
            ),
        ],
    )

    completed = datetime.now(UTC)

    execution.fail(
        completed_at=completed,
        duration_ms=500.0,
    )

    assert execution.status == AgentExecutionStatus.FAILED
    assert execution.duration_ms == 500.0
    assert execution.total_findings == 1


def test_runner_records_execution_metadata(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")

    agents = [
        SuccessfulAgent(),
        SkippedAgent(),
        DependencySkippedAgent(),
    ]

    clock = FakeClock()
    runner = AgentRunner(
        agents=agents,
        provider="fake",
        model="test-model",
        clock=clock,
    )

    results = runner.run(tmp_path)
    state = runner.last_state

    assert len(results) == 1
    assert state is not None
    assert state.execution is not None
    assert state.execution.provider == "fake"
    assert state.execution.model == "test-model"
    assert state.execution.status == AgentExecutionStatus.COMPLETED
    assert state.execution.duration_ms is not None
    assert state.execution.total_findings == 1

    assert len(state.execution.agents) == 3

    success_exec = state.execution.agents[0]
    assert success_exec.agent_name == "successful-agent"
    assert success_exec.status == AgentExecutionStatus.COMPLETED
    assert success_exec.result is not None
    assert success_exec.finding_count == 1
    assert success_exec.duration_ms is not None

    skipped_exec = state.execution.agents[1]
    assert skipped_exec.agent_name == "skipped-agent"
    assert skipped_exec.status == AgentExecutionStatus.SKIPPED
    assert skipped_exec.completed_at is not None

    dep_skipped_exec = state.execution.agents[2]
    assert dep_skipped_exec.agent_name == "dependency-skipped"
    assert dep_skipped_exec.status == AgentExecutionStatus.SKIPPED
    assert dep_skipped_exec.completed_at is not None


def test_runner_records_agent_failure(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")

    agents = [
        FailingAgent(),
    ]

    clock = FakeClock()
    runner = AgentRunner(
        agents=agents,
        provider="fake",
        model="test-model",
        clock=clock,
    )

    with pytest.raises(RuntimeError, match="Agent failure occurred."):
        runner.run(tmp_path)

    state = runner.last_state
    assert state is not None
    assert state.execution is not None
    assert state.execution.status == AgentExecutionStatus.FAILED
    assert len(state.execution.agents) == 1

    failed_exec = state.execution.agents[0]
    assert failed_exec.agent_name == "failing-agent"
    assert failed_exec.status == AgentExecutionStatus.FAILED
    assert failed_exec.error == "Agent failure occurred."
    assert failed_exec.duration_ms is not None
