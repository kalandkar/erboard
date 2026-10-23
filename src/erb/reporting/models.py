from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from erb.evidence.models import EvidenceType, ResolvedEvidence
from erb.evidence.source_roles import SourceRole, classify_source_file
from erb.llm.models import LLMUsage
from erb.policy.models import PolicyResult
from erb.review.execution import AgentExecutionStatus
from erb.review.state import ReviewState
from erb.synthesis.models import ReviewTheme, SourceFinding, SynthesizedFinding

ReportFinding = SynthesizedFinding
ReportEvidenceDetail = ResolvedEvidence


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

        # Enrich findings with resolved evidence
        enriched_findings: list[SynthesizedFinding] = []
        for finding in findings:
            details, combined_ev = resolve_evidence_for_finding(finding, state)
            enriched_findings.append(
                finding.model_copy(
                    update={
                        "evidence": combined_ev,
                        "evidence_details": details,
                    }
                )
            )

        enriched_raw_findings: list[SourceFinding] = []
        for rf in raw_findings:
            rf_details, rf_combined_ev = resolve_evidence_for_finding(rf, state)
            enriched_raw_findings.append(
                rf.model_copy(
                    update={
                        "evidence": rf_combined_ev,
                        "evidence_details": rf_details,
                    }
                )
            )

        total_usage: LLMUsage | None = None
        if state.execution is not None:
            total_usage = state.execution.total_usage

        stats = ReviewStatistics(
            agents_executed=agents_executed,
            raw_findings=len(enriched_raw_findings),
            consolidated_findings=len(enriched_findings),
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
            findings=enriched_findings,
            statistics=stats,
            duration_seconds=duration_s,
            raw_findings=enriched_raw_findings,
            total_usage=total_usage,
        )


ReviewReport = FinalReviewReport


def resolve_evidence_for_finding(
    finding: Any,
    state: ReviewState,
) -> tuple[list[ResolvedEvidence], list[str]]:
    """Resolve opaque evidence IDs into file paths, line ranges, roles, and excerpts."""
    resolved_details: list[ResolvedEvidence] = []
    resolved_locations: list[str] = []

    evidence_ids = getattr(finding, "evidence_ids", []) or []

    for ev_id in evidence_ids:
        item = state.get_evidence_item(ev_id) if hasattr(state, "get_evidence_item") else None
        if item is None and hasattr(state, "evidence_catalog"):
            item = state.evidence_catalog.get(ev_id)
        if item is None and hasattr(state, "_evidence_catalog"):
            item = state._evidence_catalog.get(ev_id)

        if item is None:
            # Backward Compatibility Guard: unregistered ID in synthetic fixtures
            continue

        # Format human-readable location string:
        # If path and line_start and line_end exist: f"{path}:{line_start}-{line_end}"
        # (or f"{path}:{line_start}" if line_start == line_end).
        # If only path exists: f"{path}".
        # If no path exists: fall back to its title/kind or evidence_id.
        if item.path:
            if item.line_start is not None and item.line_end is not None:
                if item.line_start == item.line_end:
                    loc = f"{item.path}:{item.line_start}"
                else:
                    loc = f"{item.path}:{item.line_start}-{item.line_end}"
            elif item.line_start is not None:
                loc = f"{item.path}:{item.line_start}"
            else:
                loc = str(item.path)
        else:
            loc = (
                getattr(item, "title", None)
                or getattr(item, "kind", None)
                or item.evidence_id
            )

        # Role (from source_role / kind / evidence_type)
        role: str | None = None
        if hasattr(item, "source_role") and item.source_role:
            role = str(
                item.source_role.value
                if hasattr(item.source_role, "value")
                else item.source_role
            )
        elif hasattr(item, "role") and item.role:
            role = str(item.role.value if hasattr(item.role, "value") else item.role)
        elif getattr(item, "evidence_type", None) == EvidenceType.SOURCE and item.path:
            classified = classify_source_file(item.path)
            role = classified.value if classified != SourceRole.GENERIC else "source"
        elif getattr(item, "evidence_type", None):
            role = str(
                item.evidence_type.value
                if hasattr(item.evidence_type, "value")
                else item.evidence_type
            )
        elif hasattr(item, "kind") and item.kind:
            role = str(item.kind)

        detail = ResolvedEvidence(
            evidence_id=item.evidence_id,
            path=item.path if item.path else None,
            line_start=item.line_start,
            line_end=item.line_end,
            location=loc,
            role=role,
            excerpt=item.content,
            is_excerpt=item.is_excerpt,
        )
        resolved_details.append(detail)
        if loc not in resolved_locations:
            resolved_locations.append(loc)

    # Combine existing explicit entries in finding.evidence with resolved locations
    existing_evidence = list(getattr(finding, "evidence", []) or [])
    combined_evidence: list[str] = list(existing_evidence)
    for loc in resolved_locations:
        if loc not in combined_evidence:
            combined_evidence.append(loc)

    return resolved_details, combined_evidence
