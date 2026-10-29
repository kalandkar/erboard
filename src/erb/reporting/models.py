from __future__ import annotations

import re
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from erb.core.findings import FindingCategory, FindingSeverity
from erb.evidence.models import EvidenceType, ResolvedEvidence
from erb.evidence.source_roles import SourceRole, classify_source_file
from erb.llm.models import LLMUsage
from erb.policy.models import PolicyResult
from erb.reporting.formatter import _finding_sort_key
from erb.repository.intelligence import RepositoryIntelligence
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


DEFAULT_AGENT_GROUPS: dict[str, str] = {
    "repository-analyst": "foundation",
    "architecture": "architecture",
    "api-design": "architecture",
    "code-quality": "quality",
    "maintainability": "quality",
    "performance": "performance",
    "scalability": "performance",
    "reliability": "reliability",
    "distributed-systems": "reliability",
    "event-driven-systems": "reliability",
    "data-architecture": "data-architecture",
    "caching": "caching",
    "security": "security",
    "dependency-security": "dependency-security",
    "testing": "testing",
    "observability": "observability",
    "devops": "devops",
    "production-readiness": "production-readiness",
    "infrastructure-cost": "infrastructure-cost",
    "documentation": "documentation",
    "developer-experience": "developer-experience",
    "product-engineering": "product-engineering",
    "frontend-engineering": "frontend-engineering",
    "ai-llm-engineering": "ai-llm-engineering",
    "portfolio-hiring": "portfolio-hiring",
}

DEFAULT_AGENT_NAMES: list[str] = list(DEFAULT_AGENT_GROUPS.keys())

KNOWN_LOCKFILE_NAMES: set[str] = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lock",
    "bun.lockb",
    "uv.lock",
    "poetry.lock",
    "Pipfile.lock",
    "Cargo.lock",
    "Gemfile.lock",
    "composer.lock",
    "go.sum",
}


class AgentExecutionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    group: str | None = None
    status: str  # "clean" (ran, 0 findings), "findings" (ran, >0 findings), "skipped", "failed"
    findings_count: int = 0
    duration_seconds: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    summary: str | None = None  # Agent's executive summary if it ran
    error: str | None = None  # Error message if agent failed


class ReportRepositoryOverview(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_files: int = 0
    total_lines: int = 0
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    has_lockfile: bool = False
    lockfiles: list[str] = Field(default_factory=list)
    test_files_count: int = 0
    ci_files_count: int = 0
    infrastructure_files_count: int = 0
    git_branch: str | None = None
    git_commit: str | None = None
    git_is_dirty: bool | None = None


def extract_repository_overview(
    repository: RepositoryIntelligence | None,
) -> ReportRepositoryOverview | None:
    """Extract structured repository fingerprint overview from RepositoryIntelligence."""
    if repository is None:
        return None

    stats = getattr(repository, "statistics", None)
    files = list(getattr(repository, "files", []))
    total_files = getattr(stats, "total_files", 0) or len(files)
    total_lines = getattr(stats, "total_lines", 0)

    languages = list(getattr(repository, "languages", []))
    frameworks = list(getattr(repository, "frameworks", []))
    package_managers = list(getattr(repository, "package_managers", []))

    manifests = list(getattr(repository, "dependency_manifests", []))
    candidate_files = manifests if manifests else files
    lockfiles: list[str] = []
    for f in candidate_files:
        basename = Path(f).name
        if (
            basename in KNOWN_LOCKFILE_NAMES
            or basename.endswith(".lock")
            or basename.endswith(".lockb")
            or basename.endswith("-lock.yaml")
        ):
            if f not in lockfiles:
                lockfiles.append(f)

    if not lockfiles and files:
        for f in files:
            basename = Path(f).name
            if (
                basename in KNOWN_LOCKFILE_NAMES
                or basename.endswith(".lock")
                or basename.endswith(".lockb")
                or basename.endswith("-lock.yaml")
            ):
                if f not in lockfiles:
                    lockfiles.append(f)

    lockfiles.sort()
    has_lockfile = len(lockfiles) > 0

    test_files_count = len(getattr(repository, "test_files", []))
    ci_files_count = len(getattr(repository, "ci_files", []))
    infrastructure_files_count = len(getattr(repository, "infrastructure_files", []))

    git_info = getattr(repository, "git", {}) or {}
    git_branch = str(git_info.get("branch")) if git_info.get("branch") else None
    git_commit = str(git_info.get("commit")) if git_info.get("commit") else None
    git_is_dirty = (
        bool(git_info.get("is_dirty"))
        if "is_dirty" in git_info and git_info.get("is_dirty") is not None
        else None
    )

    return ReportRepositoryOverview(
        total_files=total_files,
        total_lines=total_lines,
        languages=languages,
        frameworks=frameworks,
        package_managers=package_managers,
        has_lockfile=has_lockfile,
        lockfiles=lockfiles,
        test_files_count=test_files_count,
        ci_files_count=ci_files_count,
        infrastructure_files_count=infrastructure_files_count,
        git_branch=git_branch,
        git_commit=git_commit,
        git_is_dirty=git_is_dirty,
    )


def build_agent_execution_reports(state: ReviewState) -> list[AgentExecutionReport]:
    """Build deterministic telemetry and coverage report across all disciplines."""
    reports_by_name: dict[str, AgentExecutionReport] = {}
    ordered_names: list[str] = []

    # 1. Inspect state.execution if available
    if state.execution is not None and state.execution.agents:
        for a in state.execution.agents:
            name = a.agent_name
            group = DEFAULT_AGENT_GROUPS.get(name)

            findings_count = a.finding_count
            if findings_count == 0 and a.result and a.result.findings:
                findings_count = len(a.result.findings)
            elif (
                findings_count == 0
                and name in state.agent_results
                and state.agent_results[name].findings
            ):
                findings_count = len(state.agent_results[name].findings)

            status_enum = a.status
            status_val = (
                status_enum.value
                if hasattr(status_enum, "value")
                else str(status_enum).lower()
            )
            if status_val == "failed":
                status = "failed"
            elif status_val == "skipped":
                status = "skipped"
            elif status_val == "completed":
                status = "findings" if findings_count > 0 else "clean"
            else:
                if name in state.skipped_agents:
                    status = "skipped"
                elif findings_count > 0:
                    status = "findings"
                else:
                    status = "clean"

            duration_s = (
                round(a.duration_ms / 1000.0, 3)
                if a.duration_ms is not None
                else None
            )

            usage = a.usage or (a.result.usage if a.result else None) or (
                state.agent_results[name].usage if name in state.agent_results else None
            )
            input_tokens = getattr(usage, "input_tokens", 0) or 0
            output_tokens = getattr(usage, "output_tokens", 0) or 0
            total_tokens = getattr(usage, "total_tokens", 0) or 0

            summary = (
                a.result.summary
                if a.result and getattr(a.result, "summary", None)
                else (
                    state.agent_results[name].summary
                    if name in state.agent_results
                    and getattr(state.agent_results[name], "summary", None)
                    else None
                )
            )

            agent_err = getattr(a, "error", None)

            report_entry = AgentExecutionReport(
                name=name,
                group=group,
                status=status,
                findings_count=findings_count,
                duration_seconds=duration_s,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                summary=summary,
                error=agent_err,
            )
            reports_by_name[name] = report_entry
            if name not in ordered_names:
                ordered_names.append(name)

    # 2. Add agents from state.agent_results not yet captured
    if state.agent_results:
        for name, res in state.agent_results.items():
            if name in reports_by_name:
                continue
            group = DEFAULT_AGENT_GROUPS.get(name)
            findings_count = len(res.findings) if res.findings else 0
            status = "findings" if findings_count > 0 else "clean"
            usage = getattr(res, "usage", None)
            input_tokens = getattr(usage, "input_tokens", 0) or 0
            output_tokens = getattr(usage, "output_tokens", 0) or 0
            total_tokens = getattr(usage, "total_tokens", 0) or 0

            report_entry = AgentExecutionReport(
                name=name,
                group=group,
                status=status,
                findings_count=findings_count,
                duration_seconds=None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                summary=res.summary,
            )
            reports_by_name[name] = report_entry
            if name not in ordered_names:
                ordered_names.append(name)

    # 3. Explicitly skipped agents
    for name in state.skipped_agents:
        if name not in reports_by_name:
            reports_by_name[name] = AgentExecutionReport(
                name=name,
                group=DEFAULT_AGENT_GROUPS.get(name),
                status="skipped",
                findings_count=0,
                duration_seconds=None,
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                summary=None,
            )
            if name not in ordered_names:
                ordered_names.append(name)

    # 4. Fill in all remaining default 25 disciplines
    for default_name in DEFAULT_AGENT_NAMES:
        if default_name not in reports_by_name:
            reports_by_name[default_name] = AgentExecutionReport(
                name=default_name,
                group=DEFAULT_AGENT_GROUPS.get(default_name),
                status="skipped",
                findings_count=0,
                duration_seconds=None,
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                summary=None,
            )
            ordered_names.append(default_name)

    return [reports_by_name[name] for name in ordered_names]


Severity = FindingSeverity


class PortfolioSignalItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    status: str  # "demonstrated", "potential", "gap", "unknown"
    signal_dimension: str  # e.g., "Engineering Craft", "Architecture", "Testing Discipline"
    title: str
    severity: FindingSeverity
    confidence: float = 1.0
    summary: str
    hiring_relevance: str  # Mapped from finding.impact (why a hiring team cares)
    recommendation: str  # How to highlight in interviews (for strengths) or remediate (for gaps)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    evidence_details: list[ResolvedEvidence] = Field(default_factory=list)

    @field_validator("severity", mode="before")
    @classmethod
    def _validate_severity(cls, v: Any) -> FindingSeverity:
        if isinstance(v, FindingSeverity):
            return v
        if isinstance(v, str):
            try:
                return FindingSeverity(v.lower())
            except ValueError:
                return FindingSeverity.INFO
        return FindingSeverity.INFO


class PortfolioHiringReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = False
    project_types: list[str] = Field(default_factory=list)
    executive_summary: str = ""
    technical_perspective: str = ""
    nontechnical_perspective: str = ""
    limitations: str = ""
    signals: list[PortfolioSignalItem] = Field(default_factory=list)
    demonstrated_count: int = 0
    potential_count: int = 0
    gap_count: int = 0
    unknown_count: int = 0


def _parse_portfolio_summary(summary_text: str) -> tuple[str, str, str, str]:
    """Parse executive_summary, perspectives, and limitations from summary."""
    if not summary_text:
        return "", "", "", ""

    exec_pat = (
        r"(?:^|\n)(?:#+\s*)?(?:\*\*)?(?:Executive Summary|Summary)(?:\*\*)?:?\s*(.+?)"
        r"(?=(?:\n(?:#+\s*)?(?:\*\*)?(?:Technical Reviewer|Technical Perspective|"
        r"Non-Technical|Recruiter|Assessment Limitations|Limitations)|$))"
    )
    tech_pat = (
        r"(?:^|\n)(?:#+\s*)?(?:\*\*)?(?:Technical Reviewer Perspective|Technical Perspective|"
        r"Technical Reviewer Lens)(?:\*\*)?:?\s*(.+?)"
        r"(?=(?:\n(?:#+\s*)?(?:\*\*)?(?:Non-Technical|Recruiter|Assessment Limitations|"
        r"Limitations)|$))"
    )
    nontech_pat = (
        r"(?:^|\n)(?:#+\s*)?(?:\*\*)?(?:Non-Technical Hiring Perspective|"
        r"Non-Technical Perspective|Recruiter & Hiring Manager Lens|Recruiter Perspective)"
        r"(?:\*\*)?:?\s*(.+?)"
        r"(?=(?:\n(?:#+\s*)?(?:\*\*)?(?:Assessment Limitations|Limitations)|$))"
    )
    limit_pat = (
        r"(?:^|\n)(?:#+\s*)?(?:\*\*)?(?:Assessment Limitations & Verification Notes|"
        r"Assessment Limitations|Limitations & Verification Notes|Limitations)"
        r"(?:\*\*)?:?\s*(.+?)$"
    )

    patterns = {
        "exec": re.compile(exec_pat, re.DOTALL | re.IGNORECASE),
        "tech": re.compile(tech_pat, re.DOTALL | re.IGNORECASE),
        "nontech": re.compile(nontech_pat, re.DOTALL | re.IGNORECASE),
        "limit": re.compile(limit_pat, re.DOTALL | re.IGNORECASE),
    }

    exec_m = patterns["exec"].search(summary_text)
    tech_m = patterns["tech"].search(summary_text)
    nontech_m = patterns["nontech"].search(summary_text)
    limit_m = patterns["limit"].search(summary_text)

    exec_s = exec_m.group(1).strip() if exec_m else ""
    tech_s = tech_m.group(1).strip() if tech_m else ""
    nontech_s = nontech_m.group(1).strip() if nontech_m else ""
    limit_s = limit_m.group(1).strip() if limit_m else ""

    if not exec_s and not tech_s and not nontech_s:
        exec_s = summary_text.strip()

    return exec_s, tech_s, nontech_s, limit_s


def _classify_signal_dimension(title: str, description: str, impact: str) -> str:
    """Classify a signal into one of ERB's hiring taxonomy dimensions."""
    text = f"{title} {description} {impact}".lower()
    if any(
        k in text
        for k in ("ci/cd", "pipeline", "delivery", "release", "github actions", "workflow")
    ):
        return "CI/CD & Delivery"
    if any(k in text for k in ("test", "coverage", "mock", "fixture", "assertion", "e2e")):
        return "Testing Discipline"
    if any(
        k in text
        for k in ("security", "secret", "token", "auth", "permission", "vulnerability")
    ):
        return "Security & Privacy"
    if any(
        k in text
        for k in ("architecture", "boundary", "isolation", "layer", "adr", "tradeoff", "decision")
    ):
        return "Architecture"
    if any(
        k in text
        for k in ("performance", "benchmark", "throughput", "latency", "rps", "cache")
    ):
        return "Performance"
    if any(
        k in text
        for k in (
            "reliability", "resilience", "timeout", "retry", "graceful", "shutdown",
            "observability", "metrics",
        )
    ):
        return "Reliability & Operations"
    if any(k in text for k in ("doc", "readme", "explanation", "guide", "diagram")):
        return "Documentation"
    if any(k in text for k in ("api", "contract", "endpoint", "status code", "payload")):
        return "API Quality"
    if any(
        k in text
        for k in ("database", "sql", "migration", "persistence", "schema", "transaction")
    ):
        return "Data Architecture"
    if any(
        k in text
        for k in (
            "tooling", "devex", "linter", "formatter", "lockfile", "environment", "setup"
        )
    ):
        return "Tooling & DevEx"
    if any(k in text for k in ("organization", "layout", "directory", "clean", "hygiene")):
        return "Repository Organization"
    if any(
        k in text
        for k in ("product", "user", "workflow", "problem statement", "cli ergonomics")
    ):
        return "Product Thinking"
    if any(k in text for k in ("collaboration", "onboarding", "contribution", "team")):
        return "Team Readiness"
    if any(k in text for k in ("ownership", "initiative", "judgment", "anticipation")):
        return "Engineering Judgment"
    if any(k in text for k in ("portfolio", "presentation", "demo", "sample", "entrypoint")):
        return "Portfolio Presentation"
    if any(k in text for k in ("evidence", "credibility", "traceable", "discrepancy")):
        return "Evidence Credibility"
    if any(k in text for k in ("cli", "service", "frontend", "worker", "library", "ai-llm")):
        return "Domain & Project Type"
    return "Engineering Craft"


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
    synthesis_usage: LLMUsage | None = None
    agent_executions: list[AgentExecutionReport] = Field(default_factory=list)
    repository_overview: ReportRepositoryOverview | None = None
    portfolio_hiring: PortfolioHiringReport | None = None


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
        repo_name = (
            state.repository.repository_name
            if hasattr(state, "repository") and state.repository is not None
            else "unknown"
        )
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

        # 5. Extract Portfolio & Hiring Signals Report when portfolio-hiring ran
        portfolio_hiring_report: PortfolioHiringReport | None = None
        port_result = None
        if hasattr(state, "agent_results") and "portfolio-hiring" in state.agent_results:
            port_result = state.agent_results["portfolio-hiring"]
        elif getattr(state, "execution", None) and getattr(state.execution, "agents", None):
            for a in state.execution.agents:
                if a.agent_name == "portfolio-hiring" and a.result:
                    port_result = a.result
                    break

        if port_result is not None:
            exec_s, tech_s, nontech_s, limit_s = _parse_portfolio_summary(port_result.summary or "")
            signal_items: list[PortfolioSignalItem] = []
            for idx, f in enumerate(port_result.findings):
                tag_match = re.match(
                    r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
                    f.title,
                    flags=re.IGNORECASE,
                )
                if tag_match:
                    status = tag_match.group(1).lower()
                    clean_title = re.sub(
                        r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
                        "",
                        f.title,
                        flags=re.IGNORECASE,
                    ).strip()
                else:
                    clean_title = f.title.strip()
                    sev_str = (
                        f.severity.value.lower()
                        if hasattr(f.severity, "value")
                        else str(f.severity).lower()
                    )
                    status = "demonstrated" if sev_str == "info" else "gap"

                if status in ("demonstrated", "unknown"):
                    signal_sev = FindingSeverity.INFO
                elif status == "potential":
                    signal_sev = FindingSeverity.LOW
                else:
                    signal_sev = (
                        f.severity
                        if isinstance(f.severity, FindingSeverity)
                        else FindingSeverity(str(f.severity).lower())
                    )

                dim = _classify_signal_dimension(
                    clean_title,
                    getattr(f, "description", "") or "",
                    getattr(f, "impact", "") or "",
                )
                details, combined_ev = resolve_evidence_for_finding(f, state)

                signal_items.append(
                    PortfolioSignalItem(
                        id=str(f.id) if getattr(f, "id", None) else f"hiring:{idx + 1}",
                        status=status,
                        signal_dimension=dim,
                        title=clean_title,
                        severity=signal_sev,
                        confidence=float(getattr(f, "confidence", 1.0)),
                        summary=(
                            getattr(f, "description", None)
                            or getattr(f, "summary", None)
                            or clean_title
                        ),
                        hiring_relevance=(
                            getattr(f, "impact", None)
                            or "Provides concrete evidence for technical and "
                            "non-technical hiring evaluation."
                        ),
                        recommendation=getattr(f, "recommendation", None) or (
                            "Highlight this demonstrated strength in technical interviews."
                            if status == "demonstrated"
                            else "Address this gap to strengthen portfolio credibility."
                        ),
                        evidence_ids=list(getattr(f, "evidence_ids", [])),
                        evidence=combined_ev,
                        evidence_details=details,
                    )
                )

            detected_ptypes = project_types or ["unknown"]
            portfolio_hiring_report = PortfolioHiringReport(
                enabled=True,
                project_types=detected_ptypes,
                executive_summary=exec_s,
                technical_perspective=tech_s,
                nontechnical_perspective=nontech_s,
                limitations=limit_s,
                signals=signal_items,
                demonstrated_count=sum(1 for s in signal_items if s.status == "demonstrated"),
                potential_count=sum(1 for s in signal_items if s.status == "potential"),
                gap_count=sum(1 for s in signal_items if s.status == "gap"),
                unknown_count=sum(1 for s in signal_items if s.status == "unknown"),
            )

            # Prevent positive signals from polluting defect findings & --fail-on gates
            completed_agent_names = set(state.completed_agents())
            other_agents = [
                name for name in completed_agent_names
                if name not in ("repository-analyst", "portfolio-hiring")
            ]
            is_isolated = len(other_agents) == 0

            if not is_isolated:
                # In multi-agent reviews, demonstrated & unknown signals are retained in
                # report.portfolio_hiring and excluded from defect findings
                filtered_final: list[SynthesizedFinding] = []
                for ff in final_findings:
                    is_ph = (
                        ff.category == FindingCategory.PORTFOLIO_HIRING
                        or any(
                            fid.startswith("portfolio-hiring") or fid.startswith("hiring")
                            for fid in ff.finding_ids
                        )
                    )
                    if is_ph:
                        title_upper = ff.title.upper()
                        is_demo_or_unknown = (
                            "[DEMONSTRATED]" in title_upper
                            or "[UNKNOWN]" in title_upper
                            or ff.severity == FindingSeverity.INFO
                        )
                        if is_demo_or_unknown:
                            continue
                    filtered_final.append(ff)
                final_findings = filtered_final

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
        synthesis_usage: LLMUsage | None = None
        if state.execution is not None:
            total_usage = state.execution.total_usage
            synthesis_usage = state.execution.synthesis_usage

        stats = ReviewStatistics(
            agents_executed=agents_executed,
            raw_findings=len(enriched_raw_findings),
            consolidated_findings=len(final_findings),
            themes=len(themes),
            total_tokens=total_usage.total_tokens if total_usage else None,
            prompt_tokens=total_usage.input_tokens if total_usage else None,
            completion_tokens=total_usage.output_tokens if total_usage else None,
        )

        agent_executions = build_agent_execution_reports(state)
        repo_overview = (
            extract_repository_overview(state.repository)
            if hasattr(state, "repository") and state.repository is not None
            else None
        )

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
            synthesis_usage=synthesis_usage,
            agent_executions=agent_executions,
            repository_overview=repo_overview,
            portfolio_hiring=portfolio_hiring_report,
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
