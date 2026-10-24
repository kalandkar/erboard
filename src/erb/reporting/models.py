from __future__ import annotations

import re
from collections import defaultdict
from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from erb.evidence.models import EvidenceType, ResolvedEvidence
from erb.evidence.source_roles import SourceRole, classify_source_file
from erb.llm.models import LLMUsage
from erb.policy.models import PolicyResult
from erb.reporting.formatter import _finding_sort_key
from erb.review.execution import AgentExecutionStatus
from erb.review.state import ReviewState
from erb.synthesis.models import ReviewTheme, SourceFinding, SynthesizedFinding

ReportFinding = SynthesizedFinding
ReportEvidenceDetail = ResolvedEvidence

CATEGORY_PREFIXES: dict[str, str] = {
    "architecture": "arch",
    "security": "sec",
    "performance": "perf",
    "reliability": "rel",
    "scalability": "scale",
    "maintainability": "maint",
    "testing": "test",
    "documentation": "doc",
    "observability": "obs",
    "devops": "devops",
    "production_readiness": "prod",
    "infrastructure_cost": "cost",
    "developer_experience": "devex",
    "product_engineering": "prod-eng",
    "frontend_engineering": "fe",
    "ai_llm_engineering": "ai",
    "portfolio_hiring": "hiring",
    "ci-cd": "ci",
    "dependencies": "dep",
    "dependency-security": "dep-sec",
    "data": "data",
    "data-architecture": "data-arch",
    "caching": "cache",
    "api": "api",
    "code-quality": "code",
    "distributed-systems": "dist",
    "event-driven-systems": "event",
    "operations": "ops",
    "general": "gen",
}


def get_category_prefix(category: Any) -> str:
    """Map a finding category to a clean, canonical prefix."""
    cat_val = category.value if hasattr(category, "value") else str(category)
    cat_normalized = cat_val.lower().strip()
    if cat_normalized in CATEGORY_PREFIXES:
        return CATEGORY_PREFIXES[cat_normalized]
    with_hyphens = cat_normalized.replace("_", "-")
    if with_hyphens in CATEGORY_PREFIXES:
        return CATEGORY_PREFIXES[with_hyphens]
    with_underscores = cat_normalized.replace("-", "_")
    if with_underscores in CATEGORY_PREFIXES:
        return CATEGORY_PREFIXES[with_underscores]
    cleaned = re.sub(r"[^a-z0-9]", "", cat_normalized)
    return cleaned[:4] if cleaned else "gen"


def assign_consolidated_finding_ids(
    findings: list[SynthesizedFinding],
) -> list[SynthesizedFinding]:
    """Deterministically assign category-prefixed IDs to findings where id is None or empty.

    Preserves existing explicit IDs, avoiding ID collisions.
    """
    existing_ids = {
        str(f.id).strip()
        for f in findings
        if f.id is not None and str(f.id).strip()
    }
    category_counters: dict[str, int] = {}
    updated: list[SynthesizedFinding] = []

    for f in findings:
        if f.id is not None and str(f.id).strip():
            final_id = str(f.id).strip()
        else:
            prefix = get_category_prefix(f.category)
            idx = category_counters.get(prefix, 0) + 1
            while f"{prefix}:{idx}" in existing_ids:
                idx += 1
            category_counters[prefix] = idx
            final_id = f"{prefix}:{idx}"
            existing_ids.add(final_id)

        if f.id == final_id:
            updated.append(f)
        else:
            updated.append(f.model_copy(update={"id": final_id}))

    return updated


def resolve_theme_relationships(
    findings: list[SynthesizedFinding],
    themes: list[ReviewTheme],
) -> list[SynthesizedFinding]:
    """Populate matched_themes on each finding based on theme.finding_ids overlap."""
    if not themes:
        return findings

    # Build bidirectional lookup maps
    id_to_sources: dict[str, set[str]] = {}
    source_to_ids: dict[str, set[str]] = defaultdict(set)
    for f in findings:
        if f.id:
            id_to_sources[f.id] = set(f.finding_ids)
        for fid in f.finding_ids:
            if f.id:
                source_to_ids[fid].add(f.id)

    updated: list[SynthesizedFinding] = []
    for f in findings:
        matched = list(f.matched_themes)
        for theme in themes:
            expanded_theme_fids = set(theme.finding_ids)
            for tfid in list(expanded_theme_fids):
                if tfid in id_to_sources:
                    expanded_theme_fids.update(id_to_sources[tfid])
                if tfid in source_to_ids:
                    expanded_theme_fids.update(source_to_ids[tfid])

            is_matched = False
            if f.id and f.id in expanded_theme_fids:
                is_matched = True
            elif bool(set(f.finding_ids) & expanded_theme_fids):
                is_matched = True

            if is_matched and theme.title not in matched:
                matched.append(theme.title)

        if matched != f.matched_themes:
            updated.append(f.model_copy(update={"matched_themes": matched}))
        else:
            updated.append(f)

    return updated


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

    @model_validator(mode="after")
    def _sync_findings_and_themes(self) -> Self:
        if self.findings:
            needs_ids = any(f.id is None or not str(f.id).strip() for f in self.findings)
            findings_to_use = self.findings
            if needs_ids:
                sorted_f = sorted(self.findings, key=_finding_sort_key)
                findings_to_use = assign_consolidated_finding_ids(sorted_f)
            if self.themes and any(not f.matched_themes for f in findings_to_use):
                findings_to_use = resolve_theme_relationships(findings_to_use, self.themes)
            if findings_to_use is not self.findings:
                object.__setattr__(self, "findings", findings_to_use)
        return self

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

        # 1. Sort in canonical report order
        sorted_findings = sorted(enriched_findings, key=_finding_sort_key)

        # 2. Preserve explicit IDs, auto-assign deterministic category-prefixed IDs
        assigned_findings = assign_consolidated_finding_ids(sorted_findings)

        # 3. Extract multi-agent consensus metadata
        consensus_findings: list[SynthesizedFinding] = []
        for f in assigned_findings:
            sources: list[str] = []
            for fid in f.finding_ids:
                agent = fid.split(":")[0] if ":" in fid else fid
                if agent and agent not in sources:
                    sources.append(agent)
            source_agents = sorted(sources)
            corroboration_count = max(1, len(source_agents))
            consensus_findings.append(
                f.model_copy(
                    update={
                        "source_agents": source_agents,
                        "corroboration_count": corroboration_count,
                    }
                )
            )

        # 4. Bidirectional theme resolution
        final_findings = resolve_theme_relationships(consensus_findings, themes)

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
            consolidated_findings=len(final_findings),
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
            findings=final_findings,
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
