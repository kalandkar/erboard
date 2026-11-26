from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from erboard.core.agent import AgentResult
from erboard.llm.models import LLMUsage


class AgentExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


class AgentExecution(BaseModel):
    agent_name: str
    status: AgentExecutionStatus = AgentExecutionStatus.PENDING
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float | None = None
    finding_count: int = 0
    error: str | None = None
    result: AgentResult | None = None
    usage: LLMUsage | None = None
    provider: str | None = None
    model: str | None = None


class ReviewExecution(BaseModel):
    repository_name: str
    repository_path: str

    provider: str
    model: str

    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: float | None = None

    status: AgentExecutionStatus = AgentExecutionStatus.RUNNING

    agents: list[AgentExecution] = Field(default_factory=list)

    total_findings: int = 0
    total_usage: LLMUsage | None = None
    synthesis_usage: LLMUsage | None = None
    synthesis_provider: str | None = None
    synthesis_model: str | None = None

    def complete(self, completed_at: datetime, duration_ms: float) -> None:
        self.completed_at = completed_at
        self.duration_ms = duration_ms
        self.status = AgentExecutionStatus.COMPLETED
        self.total_findings = sum(agent.finding_count for agent in self.agents)

    def fail(
        self,
        completed_at: datetime,
        duration_ms: float,
    ) -> None:
        self.completed_at = completed_at
        self.duration_ms = duration_ms
        self.status = AgentExecutionStatus.FAILED
        self.total_findings = sum(agent.finding_count for agent in self.agents)
