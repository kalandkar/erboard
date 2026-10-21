from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from erb.llm.models import LLMUsage
from erb.policy.models import PolicyResult
from erb.review.execution import AgentExecutionStatus
from erb.review.state import ReviewState
from erb.synthesis.models import ReviewTheme, SourceFinding, SynthesizedFinding


class OutputFormat(StrEnum):
    """Output formats supported for final review reports."""

    TERMINAL = "terminal"
    JSON = "json"
    TEXT = "text"


class ReviewStatistics(BaseModel):
    """High-level review execution statistics."""

    agents_executed: int = 0
    raw_findings: int = 0
    consolidated_findings: int = 0
    themes: int = 0
    total_tokens: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class FinalReviewReport(BaseModel):
    """Final consolidated review report suitable for terminal or machine output."""

    model_config = ConfigDict(populate_by_name=True)

    repository: str
    project_types: list[str] | None = None
    summary: str = ""
    executive_summary: str = ""
    themes: list[ReviewTheme] = Field(default_factory=list)
    findings: list[SynthesizedFinding] = Field(default_factory=list)
    statistics: ReviewStatistics = Field(default_factory=ReviewStatistics)
    duration_seconds: float | None = None
    raw_findings: list[SourceFinding] = Field(default_factory=list)
    policy: PolicyResult | None = None
    total_usage: LLMUsage | None = None

    @model_validator(mode="before")
    @classmethod
    def _sync_summaries(cls, data: Any) -> Any:
        if isinstance(data, dict):
            exec_sum = data.get("executive_summary") or data.get("summary") or ""
            if not data.get("executive_summary"):
                data["executive_summary"] = exec_sum
            if not data.get("summary"):
                data["summary"] = exec_sum
        return data

    @classmethod
    def from_review_state(cls, state: ReviewState) -> FinalReviewReport:
        repo_name = state.repository.repository_name
        duration_s: float | None = None
        agents_executed: int = 0

        if state.execution is not None:
            if state.execution.duration_ms is not None:
                duration_s = state.execution.duration_ms / 1000.0
            completed_agents = [
                a for a in state.execution.agents if a.status == AgentExecutionStatus.COMPLETED
            ]
            agents_executed = (
                len(completed_agents) if completed_agents else len(state.execution.agents)
            )
        else:
            agents_executed = len(state.completed_agents())

        raw_findings = state.source_findings or state.collect_source_findings()
        synthesis = state.synthesis

        if synthesis is not None:
            findings = list(synthesis.findings)
            themes = list(synthesis.themes)
            exec_summary = synthesis.executive_summary
        elif raw_findings:
            from erb.synthesis.deduplication import synthesize_deterministically

            fallback_synthesis = synthesize_deterministically(raw_findings)
            findings = list(fallback_synthesis.findings)
            themes = list(fallback_synthesis.themes)
            exec_summary = fallback_synthesis.executive_summary
        else:
            findings = []
            themes = []
            exec_summary = ""

        total_usage: LLMUsage | None = None
        if state.execution is not None:
            total_usage = state.execution.total_usage

        stats = ReviewStatistics(
            agents_executed=agents_executed,
            raw_findings=len(raw_findings),
            consolidated_findings=len(findings),
            themes=len(themes),
            total_tokens=total_usage.total_tokens if total_usage else None,
            prompt_tokens=total_usage.input_tokens if total_usage else None,
            completion_tokens=total_usage.output_tokens if total_usage else None,
        )

        project_types: list[str] | None = None
        if hasattr(state, "repository") and state.repository is not None:
            app_ctx = getattr(state.repository, "application_context", None)
            if app_ctx is not None:
                types = getattr(app_ctx, "types", None) or getattr(
                    app_ctx, "application_types", None
                )
                if types:
                    project_types = list(types)
                elif types is not None and isinstance(types, (list, tuple, set)):
                    project_types = ["unknown"]

        return cls(
            repository=repo_name,
            project_types=project_types,
            executive_summary=exec_summary,
            summary=exec_summary,
            themes=themes,
            findings=findings,
            statistics=stats,
            duration_seconds=duration_s,
            raw_findings=raw_findings,
            total_usage=total_usage,
        )
