from __future__ import annotations

import re
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from erboard.core.evidence_coercion import extract_evidence_line_bounds
from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.evidence.models import (
    ContributorAttribution,
    EvidenceCitation,
    EvidenceType,
    ResolvedEvidence,
)
from erboard.evidence.source_roles import SourceRole, classify_source_file
from erboard.llm.models import LLMUsage
from erboard.policy.models import PolicyResult
from erboard.reporting.formatter import _finding_sort_key
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.execution import AgentExecutionStatus
from erboard.review.state import ReviewState
from erboard.synthesis.models import ReviewTheme, SourceFinding, SynthesizedFinding

ReportFinding = SynthesizedFinding
ReportEvidenceDetail = ResolvedEvidence

MAX_EVIDENCE_EXCERPT_LINES: int = 40
MAX_EVIDENCE_EXCERPT_CHARS: int = 3000
CONTEXT_PADDING_LINES: int = 2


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
    "hiring_signals": "hiring",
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
    existing_ids = {str(f.id).strip() for f in findings if f.id is not None and str(f.id).strip()}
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
    "hiring-signals": "hiring-signals",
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
    provider: str | None = None
    model: str | None = None


class RepositoryContributorSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    email: str = ""
    commits_count: int = 0
    commit_percentage: float = 0.0
    files_touched_count: int = 0
    latest_commit_sha: str | None = None
    latest_commit_date: str | None = None
    first_commit_date: str | None = None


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
    contributors: list[RepositoryContributorSummary] = Field(default_factory=list)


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
    lockfiles_raw: list[str] = []
    for f in candidate_files:
        basename = Path(f).name
        if (
            basename in KNOWN_LOCKFILE_NAMES
            or basename.endswith(".lock")
            or basename.endswith(".lockb")
            or basename.endswith("-lock.yaml")
        ):
            lockfiles_raw.append(basename)

    if not lockfiles_raw and files:
        for f in files:
            basename = Path(f).name
            if (
                basename in KNOWN_LOCKFILE_NAMES
                or basename.endswith(".lock")
                or basename.endswith(".lockb")
                or basename.endswith("-lock.yaml")
            ):
                lockfiles_raw.append(basename)

    lockfiles = list(dict.fromkeys(lockfiles_raw))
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

    repo_contributors: list[RepositoryContributorSummary] = []
    repo_path_val = getattr(repository, "repository_path", None)
    if repo_path_val:
        rp = Path(repo_path_val)
        if (rp / ".git").exists():
            from erboard.repository.git import collect_repository_contributors

            raw_c = collect_repository_contributors(rp)
            repo_contributors = [RepositoryContributorSummary(**c) for c in raw_c]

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
        contributors=repo_contributors,
    )


def build_agent_execution_reports(state: ReviewState) -> list[AgentExecutionReport]:
    """Build deterministic telemetry and coverage report across all disciplines."""
    reports_by_name: dict[str, AgentExecutionReport] = {}
    ordered_names: list[str] = []

    meta = getattr(state, "metadata", None) or {}
    provenance_map = meta.get("checkpoint_agent_provenance") if isinstance(meta, dict) else None
    exec_provider = (
        getattr(state.execution, "provider", None) or None if state.execution is not None else None
    )
    exec_model = (
        getattr(state.execution, "model", None) or None if state.execution is not None else None
    )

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
                status_enum.value if hasattr(status_enum, "value") else str(status_enum).lower()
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

            duration_s = round(a.duration_ms / 1000.0, 3) if a.duration_ms is not None else None

            usage = (
                a.usage
                or (a.result.usage if a.result else None)
                or (state.agent_results[name].usage if name in state.agent_results else None)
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
            if status == "skipped":
                agent_provider = None
                agent_model = None
            else:
                prov_entry = provenance_map.get(name) if isinstance(provenance_map, dict) else None
                agent_provider = (
                    getattr(a, "provider", None)
                    or (prov_entry.get("provider") if isinstance(prov_entry, dict) else None)
                    or exec_provider
                    or None
                )
                agent_model = (
                    getattr(a, "model", None)
                    or (prov_entry.get("model") if isinstance(prov_entry, dict) else None)
                    or exec_model
                    or None
                )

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
                provider=agent_provider,
                model=agent_model,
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
            prov_entry = provenance_map.get(name) if isinstance(provenance_map, dict) else None
            res_data = getattr(res, "data", None) or {}
            res_provs = res_data.get("providers") if isinstance(res_data, dict) else None
            res_mods = res_data.get("models") if isinstance(res_data, dict) else None
            agent_provider = (
                (prov_entry.get("provider") if isinstance(prov_entry, dict) else None)
                or (res_provs[0] if isinstance(res_provs, list) and len(res_provs) == 1 else None)
                or exec_provider
                or None
            )
            agent_model = (
                (prov_entry.get("model") if isinstance(prov_entry, dict) else None)
                or (res_mods[0] if isinstance(res_mods, list) and len(res_mods) == 1 else None)
                or exec_model
                or None
            )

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
                provider=agent_provider,
                model=agent_model,
            )
            reports_by_name[name] = report_entry
            if name not in ordered_names:
                ordered_names.append(name)

    # 3. Explicitly skipped agents
    for name in state.skipped_agents:
        if name in ("hiring-signals", "portfolio-hiring"):
            continue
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

    # 4. Fill in all remaining default disciplines (excluding hiring-signals when not executed)
    for default_name in DEFAULT_AGENT_NAMES:
        if default_name in ("hiring-signals", "portfolio-hiring"):
            continue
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

    # Only include hiring-signals if it actually ran in this execution
    filtered_reports: list[AgentExecutionReport] = []
    for name in ordered_names:
        entry = reports_by_name[name]
        if entry.name in ("hiring-signals", "portfolio-hiring") and entry.status in (
            "skipped",
            "not_executed",
        ):
            continue
        filtered_reports.append(entry)

    return filtered_reports


Severity = FindingSeverity


class HiringSignalItem(BaseModel):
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
    contributors: list[ContributorAttribution] = Field(default_factory=list)
    primary_contributor: str | None = None
    providers: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)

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


class ChunkExecutionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_index: int = 1
    total_chunks: int = 1
    files_count: int = 0
    estimated_tokens: int = 0
    duration_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    raw_signals_count: int = 0
    added_signals_count: int = 0
    deduplicated_signals_count: int = 0
    resumed: bool = False
    provider: str | None = None
    model: str | None = None


class HiringSignalsReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = False
    project_types: list[str] = Field(default_factory=list)
    executive_summary: str = ""
    executive_brief: str = ""
    technical_perspective: str = ""
    engineer_lens: str = ""
    nontechnical_perspective: str = ""
    recruiter_lens: str = ""
    limitations: str = ""
    context_tokens: int | None = None
    total_files_analyzed: int | None = None
    chunks_analyzed: int | None = None
    chunk_executions: list[ChunkExecutionReport] = Field(default_factory=list)
    signals: list[HiringSignalItem] = Field(default_factory=list)
    demonstrated_count: int = 0
    potential_count: int = 0
    gap_count: int = 0
    unknown_count: int = 0


def _parse_hiring_signals_summary(summary_text: str) -> tuple[str, str, str, str]:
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


SIGNAL_STOP_WORDS: set[str] = {
    "rigorous",
    "comprehensive",
    "exceptional",
    "advanced",
    "robust",
    "proactive",
    "clean",
    "discipline",
    "verification",
    "verified",
    "handling",
    "pattern",
    "patterns",
    "practice",
    "practices",
    "system",
    "systems",
    "engine",
    "layer",
    "layered",
    "boundaries",
    "boundary",
    "isolation",
    "signal",
    "signals",
    "chunk",
    "chunks",
    "repo",
    "repository",
    "codebase",
    "project",
    "module",
    "modules",
    "file",
    "files",
    "item",
    "items",
    "of",
    "and",
    "in",
    "for",
    "with",
    "the",
    "a",
    "an",
    "at",
    "by",
    "from",
    "to",
    "on",
    "using",
    "via",
    "across",
    "over",
    "high",
    "deep",
    "strong",
    "solid",
    "thorough",
    "explicit",
    "consistent",
    "standard",
}


def _stem_signal_word(word: str) -> str:
    """Strip common morphological suffixes for robust token-stem similarity."""
    w = word.lower().strip()
    w = re.sub(r"[^\w]", "", w)
    for suffix in ("tion", "sion", "ment", "ing", "ies", "ed", "es", "s", "al"):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            w = w[: -len(suffix)]
            break
    return w


def extract_signal_title_stems(title: str) -> set[str]:
    """Extract significant lowercase word stems from a signal title."""
    clean = re.sub(
        r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
        "",
        title,
        flags=re.IGNORECASE,
    )
    words = re.findall(r"[a-zA-Z0-9]+", clean.lower())
    stems: set[str] = set()
    for w in words:
        if len(w) <= 2 or w in SIGNAL_STOP_WORDS:
            continue
        stem = _stem_signal_word(w)
        if len(stem) >= 3 and stem not in SIGNAL_STOP_WORDS:
            stems.add(stem)
    return stems


def are_similar_signals(title_a: str, title_b: str) -> bool:
    """Determine if two signal titles describe the same underlying capability."""
    clean_a = (
        re.sub(
            r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
            "",
            title_a,
            flags=re.IGNORECASE,
        )
        .strip()
        .lower()
    )
    clean_b = (
        re.sub(
            r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
            "",
            title_b,
            flags=re.IGNORECASE,
        )
        .strip()
        .lower()
    )

    if clean_a == clean_b:
        return True

    stems_a = extract_signal_title_stems(clean_a)
    stems_b = extract_signal_title_stems(clean_b)
    if not stems_a or not stems_b:
        return False

    intersection = stems_a & stems_b
    union = stems_a | stems_b
    if not union:
        return False

    jaccard = len(intersection) / len(union)
    if jaccard >= 0.45:
        return True

    if len(intersection) >= 2 and (intersection == stems_a or intersection == stems_b):
        return True

    if len(intersection) >= 3:
        return True

    return False


def _classify_signal_dimension(
    title: str,
    description: str,
    impact: str,
    evidence_paths: list[str] | None = None,
) -> str:
    """Classify a signal into one of ERBoard's hiring taxonomy dimensions deterministically."""
    text = f"{title} {description} {impact}".lower()
    paths_str = " ".join(evidence_paths or []).lower()
    full_context = f"{text} {paths_str}"

    # Guardrail 1: Frontend components, DOM normalizers, and key factories -> Engineering Craft
    if any(
        k in full_context
        for k in (
            "applicationkeys.ts",
            "docxdomnormalizer.ts",
            "domnormalizer",
            "dom normalization",
            "react query",
            "query key factory",
            "react component",
            "tailwind",
            "frontend component",
        )
    ):
        return "Engineering Craft"

    # Guardrail 2: ADRs and architecture specifications -> Documentation or Architecture
    if any(
        k in full_context
        for k in (
            "specs/",
            "/specs",
            "adr/",
            "adrs/",
            "architecture decision",
            "decision record",
        )
    ):
        if any(k in full_context for k in ("architecture", "boundary", "isolation", "tradeoff")):
            return "Architecture"
        return "Documentation"

    if any(k in paths_str for k in ("readme.md", "docs/", "/docs/")) and any(
        k in text for k in ("readme", "documentation", "guide")
    ):
        return "Documentation"

    # Guardrail 3: Strict CI/CD check (disallow bare "workflow" if related to DTO/app flow)
    is_true_cicd = any(
        k in full_context
        for k in (
            "ci/cd",
            "github actions",
            ".github/workflows",
            ".circleci",
            ".gitlab-ci",
            "workflow_dispatch",
            "dockerfile",
            "docker-compose",
            "containerization",
            "release pipeline",
            "build pipeline",
            "semantic-release",
            "package publishing",
            "continuous integration",
            "continuous delivery",
        )
    )
    if is_true_cicd:
        return "CI/CD & Delivery"

    # AI / LLM Engineering
    if any(
        k in full_context
        for k in (
            "anti-hallucination",
            "antihallucination",
            "grounding validation",
            "langgraph",
            "langchain",
            "prompt engineering",
            "embeddings",
            "vector database",
            "llm orchestration",
        )
    ):
        if any(k in text for k in ("architecture", "boundary", "isolation")):
            return "Architecture"
        return "Engineering Craft"

    # Testing Discipline
    if any(
        k in text for k in ("test", "coverage", "mock", "fixture", "assertion", "e2e", "unit test")
    ):
        return "Testing Discipline"

    # Security & Privacy
    if any(
        k in text
        for k in (
            "security",
            "secret",
            "token",
            "auth",
            "permission",
            "vulnerability",
            "encryption",
            "sanitiz",
        )
    ):
        return "Security & Privacy"

    # Architecture (including DTO, repository isolation, boundaries)
    if any(
        k in text
        for k in (
            "architecture",
            "boundary",
            "isolation",
            "layer",
            "dto",
            "repository pattern",
            "tradeoff",
            "decision",
            "state machine",
        )
    ):
        return "Architecture"

    # Performance
    if any(
        k in text for k in ("performance", "benchmark", "throughput", "latency", "rps", "cache")
    ):
        return "Performance"

    # Reliability & Operations
    if any(
        k in text
        for k in (
            "reliability",
            "resilience",
            "timeout",
            "retry",
            "graceful",
            "shutdown",
            "observability",
            "metrics",
        )
    ):
        return "Reliability & Operations"

    # Documentation
    if any(k in text for k in ("doc", "readme", "explanation", "guide", "diagram")):
        return "Documentation"

    # API Quality
    if any(
        k in text
        for k in ("api contract", "rest api", "endpoint", "status code", "payload validation")
    ):
        return "API Quality"

    # Data Architecture
    if any(
        k in text for k in ("database", "sql", "migration", "persistence", "schema", "transaction")
    ):
        return "Data Architecture"

    # Tooling & DevEx
    if any(
        k in text
        for k in (
            "tooling",
            "devex",
            "linter",
            "formatter",
            "lockfile",
            "environment",
            "setup",
            "pre-commit",
        )
    ):
        return "Tooling & DevEx"

    # Repository Organization
    if any(k in text for k in ("organization", "layout", "directory", "clean", "hygiene")):
        return "Repository Organization"

    # Product Thinking
    if any(
        k in text
        for k in (
            "product thinking",
            "user persona",
            "problem statement",
            "cli ergonomics",
            "user workflow",
        )
    ):
        return "Product Thinking"

    # Team Readiness
    if any(k in text for k in ("collaboration", "onboarding", "contribution", "team")):
        return "Team Readiness"

    # Engineering Judgment
    if any(k in text for k in ("ownership", "initiative", "judgment", "anticipation")):
        return "Engineering Judgment"

    # Portfolio Presentation
    if any(k in text for k in ("portfolio", "presentation", "demo", "sample", "entrypoint")):
        return "Portfolio Presentation"

    # Evidence Credibility
    if any(k in text for k in ("evidence", "credibility", "traceable", "discrepancy")):
        return "Evidence Credibility"

    # Domain & Project Type
    if any(k in text for k in ("cli tool", "service", "frontend app", "worker", "library")):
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
    provider: str | None = None
    model: str | None = None
    providers: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    synthesis_provider: str | None = None
    synthesis_model: str | None = None
    agent_executions: list[AgentExecutionReport] = Field(default_factory=list)
    repository_overview: ReportRepositoryOverview | None = None
    hiring_signals: HiringSignalsReport | None = None
    incomplete_review: bool = False
    failed_agent_names: list[str] = Field(default_factory=list)
    synthesis_fallback: bool = False
    synthesis_fallback_reason: str | None = None
    checkpoint_retained: bool = False
    recovery_command: str | None = None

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

    def partial_metadata_dict(self) -> dict[str, Any]:
        """Serialize partial/incomplete review warning metadata when applicable."""
        if not self.incomplete_review:
            return {}
        data: dict[str, Any] = {
            "incomplete_review": True,
            "failed_agent_names": list(self.failed_agent_names),
            "synthesis_fallback": self.synthesis_fallback,
            "checkpoint_retained": self.checkpoint_retained,
        }
        if self.synthesis_fallback_reason:
            data["synthesis_fallback_reason"] = self.synthesis_fallback_reason
        if self.recovery_command:
            data["recovery_command"] = self.recovery_command
        return data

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
            agent_dur_sum_ms = sum(
                a.duration_ms
                for a in state.execution.agents
                if a.duration_ms is not None and a.status != AgentExecutionStatus.SKIPPED
            )
            if state.execution.duration_ms is not None:
                duration_s = max(state.execution.duration_ms, agent_dur_sum_ms) / 1000.0
            elif agent_dur_sum_ms > 0:
                duration_s = agent_dur_sum_ms / 1000.0
            completed_agents = [
                a for a in state.execution.agents if a.status == AgentExecutionStatus.COMPLETED
            ]
            agents_executed = (
                len(completed_agents) if completed_agents else len(state.execution.agents)
            )
        else:
            agents_executed = len(state.completed_agents())

        agent_executions = build_agent_execution_reports(state)

        raw_findings = state.source_findings or state.collect_source_findings()
        synthesis = state.synthesis

        if synthesis is not None:
            findings = list(synthesis.findings)
            themes = list(synthesis.themes)
            exec_summary = synthesis.executive_summary
        elif raw_findings:
            from erboard.synthesis.deduplication import synthesize_deterministically

            fallback_synthesis = synthesize_deterministically(raw_findings)
            findings = list(fallback_synthesis.findings)
            themes = list(fallback_synthesis.themes)
            exec_summary = fallback_synthesis.executive_summary
        else:
            findings = []
            themes = []
            exec_summary = ""

        # Enrich findings with resolved evidence
        repo_path_val = None
        if hasattr(state, "repository") and state.repository is not None:
            repo_path_val = getattr(state.repository, "repository_path", None)
        if not repo_path_val and hasattr(state, "repository_path"):
            repo_path_val = getattr(state, "repository_path", None)

        resolver = None
        repo_fallback_contribs: list[ContributorAttribution] = []
        if repo_path_val:
            rp = Path(repo_path_val)
            if (rp / ".git").exists():
                from erboard.repository.git import (
                    GitContributorResolver,
                    collect_repository_contributors,
                )

                resolver = GitContributorResolver(rp)
                raw_repo_contribs = collect_repository_contributors(rp)
                repo_fallback_contribs = [
                    ContributorAttribution(
                        name=c["name"],
                        email=c.get("email", ""),
                        ownership_percentage=c.get("commit_percentage", 100.0),
                        lines_owned=0,
                        commit_count=c.get("commits_count", 1),
                        latest_commit_sha=c.get("latest_commit_sha"),
                        latest_commit_date=c.get("latest_commit_date"),
                    )
                    for c in raw_repo_contribs
                ]

        enriched_findings: list[SynthesizedFinding] = []
        for finding in findings:
            details, combined_ev = resolve_evidence_for_finding(finding, state, resolver=resolver)
            f_contribs = (
                [ContributorAttribution(**c) for c in resolver.aggregate_for_evidence_list(details)]
                if resolver is not None
                else []
            )
            if not f_contribs and repo_fallback_contribs:
                f_contribs = list(repo_fallback_contribs)
            f_primary = f_contribs[0].name if f_contribs else None
            enriched_findings.append(
                finding.model_copy(
                    update={
                        "evidence": combined_ev,
                        "evidence_details": details,
                        "contributors": f_contribs,
                        "primary_contributor": f_primary,
                    }
                )
            )

        # 1. Sort in canonical report order
        sorted_findings = sorted(enriched_findings, key=_finding_sort_key)

        # 2. Preserve explicit IDs, auto-assign deterministic category-prefixed IDs
        assigned_findings = assign_consolidated_finding_ids(sorted_findings)

        # 3. Extract multi-agent consensus metadata and provider/model provenance
        consensus_findings: list[SynthesizedFinding] = []
        for f in assigned_findings:
            sources: list[str] = []
            for fid in f.finding_ids:
                agent = fid.split(":")[0] if ":" in fid else fid
                if agent and agent not in sources:
                    sources.append(agent)
            source_agents = sorted(sources)
            corroboration_count = max(1, len(source_agents))

            # Trace finding_ids back to executing agents in execution order
            candidate_agents = set(sources) or set(getattr(f, "source_agents", []) or [])
            traced_models: list[str] = list(getattr(f, "models", []) or [])
            traced_providers: list[str] = list(getattr(f, "providers", []) or [])
            for ae in agent_executions:
                if ae.name in candidate_agents and ae.status != "skipped":
                    if ae.model and ae.model not in traced_models:
                        traced_models.append(ae.model)
                    if ae.provider and ae.provider not in traced_providers:
                        traced_providers.append(ae.provider)

            consensus_findings.append(
                f.model_copy(
                    update={
                        "source_agents": source_agents,
                        "corroboration_count": corroboration_count,
                        "models": traced_models,
                        "providers": traced_providers,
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

        # 5. Extract Hiring Signals Report when hiring-signals ran
        hiring_signals_report: HiringSignalsReport | None = None
        port_result = None
        if hasattr(state, "agent_results") and "hiring-signals" in state.agent_results:
            port_result = state.agent_results["hiring-signals"]
        elif getattr(state, "execution", None) and getattr(state.execution, "agents", None):
            for a in state.execution.agents:
                if a.agent_name == "hiring-signals" and a.result:
                    port_result = a.result
                    break

        hiring_providers: list[str] = []
        hiring_models: list[str] = []
        if port_result is not None:
            port_data = getattr(port_result, "data", None) or {}
            data_provs = (
                list(port_data.get("providers", []) or []) if isinstance(port_data, dict) else []
            )
            data_mods = (
                list(port_data.get("models", []) or []) if isinstance(port_data, dict) else []
            )
            for p in data_provs:
                if p and p not in hiring_providers:
                    hiring_providers.append(str(p))
            for m in data_mods:
                if m and m not in hiring_models:
                    hiring_models.append(str(m))
            if duration_s is None and isinstance(port_data, dict):
                chunk_dur = port_data.get("chunk_duration_seconds")
                if isinstance(chunk_dur, (int, float)) and chunk_dur > 0:
                    duration_s = float(chunk_dur)

            exec_s, tech_s, nontech_s, limit_s = _parse_hiring_signals_summary(
                port_result.summary or ""
            )
            signal_items: list[HiringSignalItem] = []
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

                details, combined_ev = resolve_evidence_for_finding(f, state, resolver=resolver)
                dim = _classify_signal_dimension(
                    clean_title,
                    getattr(f, "description", "") or "",
                    getattr(f, "impact", "") or "",
                    evidence_paths=combined_ev,
                )

                f_providers = [str(p) for p in (getattr(f, "providers", None) or []) if p]
                f_models = [str(m) for m in (getattr(f, "models", None) or []) if m]
                if not f_providers and len(hiring_providers) == 1:
                    f_providers = list(hiring_providers)
                if not f_models and len(hiring_models) == 1:
                    f_models = list(hiring_models)
                for p in f_providers:
                    if p not in hiring_providers:
                        hiring_providers.append(p)
                for m in f_models:
                    if m not in hiring_models:
                        hiring_models.append(m)

                matched_sig_idx: int | None = None
                for s_idx, existing_sig in enumerate(signal_items):
                    if existing_sig.status == status and are_similar_signals(
                        existing_sig.title, clean_title
                    ):
                        matched_sig_idx = s_idx
                        break

                if matched_sig_idx is not None:
                    existing_sig = signal_items[matched_sig_idx]
                    merged_ev_ids = list(
                        dict.fromkeys(
                            existing_sig.evidence_ids + list(getattr(f, "evidence_ids", []))
                        )
                    )[:6]
                    merged_ev = list(dict.fromkeys(existing_sig.evidence + combined_ev))[:6]
                    det_map = {d.evidence_id: d for d in existing_sig.evidence_details}
                    for d in details:
                        det_map[d.evidence_id] = d
                    merged_details = list(det_map.values())[:6]
                    max_c = max(existing_sig.confidence, float(getattr(f, "confidence", 1.0)))
                    f_desc = getattr(f, "description", None) or getattr(f, "summary", None) or ""
                    rich_sum = (
                        f_desc
                        if len(f_desc) > len(existing_sig.summary or "")
                        else existing_sig.summary
                    )
                    f_imp = getattr(f, "impact", "") or ""
                    rich_rel = (
                        f_imp
                        if len(f_imp) > len(existing_sig.hiring_relevance or "")
                        else existing_sig.hiring_relevance
                    )
                    f_rec = getattr(f, "recommendation", "") or ""
                    rich_rec = (
                        f_rec
                        if len(f_rec) > len(existing_sig.recommendation or "")
                        else existing_sig.recommendation
                    )

                    merged_sig_contribs = (
                        [
                            ContributorAttribution(**c)
                            for c in resolver.aggregate_for_evidence_list(merged_details)
                        ]
                        if resolver is not None
                        else []
                    )
                    if not merged_sig_contribs and repo_fallback_contribs:
                        merged_sig_contribs = list(repo_fallback_contribs)
                    merged_sig_primary = (
                        merged_sig_contribs[0].name if merged_sig_contribs else None
                    )
                    merged_sig_providers = list(
                        dict.fromkeys(list(existing_sig.providers) + f_providers)
                    )
                    merged_sig_models = list(dict.fromkeys(list(existing_sig.models) + f_models))

                    signal_items[matched_sig_idx] = existing_sig.model_copy(
                        update={
                            "evidence_ids": merged_ev_ids,
                            "evidence": merged_ev,
                            "evidence_details": merged_details,
                            "confidence": max_c,
                            "summary": rich_sum,
                            "hiring_relevance": rich_rel,
                            "recommendation": rich_rec,
                            "contributors": merged_sig_contribs,
                            "primary_contributor": merged_sig_primary,
                            "providers": merged_sig_providers,
                            "models": merged_sig_models,
                        }
                    )
                else:
                    sig_contribs = (
                        [
                            ContributorAttribution(**c)
                            for c in resolver.aggregate_for_evidence_list(details)
                        ]
                        if resolver is not None
                        else []
                    )
                    if not sig_contribs and repo_fallback_contribs:
                        sig_contribs = list(repo_fallback_contribs)
                    sig_primary = sig_contribs[0].name if sig_contribs else None
                    signal_items.append(
                        HiringSignalItem(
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
                            recommendation=getattr(f, "recommendation", None)
                            or (
                                "Highlight this demonstrated strength in technical interviews."
                                if status == "demonstrated"
                                else "Address this gap to strengthen portfolio credibility."
                            ),
                            evidence_ids=list(getattr(f, "evidence_ids", [])),
                            evidence=combined_ev,
                            evidence_details=details,
                            contributors=sig_contribs,
                            primary_contributor=sig_primary,
                            providers=f_providers,
                            models=f_models,
                        )
                    )

            detected_ptypes = project_types or ["unknown"]
            ph_agent_res = state.agent_results.get("hiring-signals")
            ctx_toks = (
                ph_agent_res.data.get("context_tokens")
                if (ph_agent_res and ph_agent_res.data)
                else None
            )
            files_analyzed = (
                ph_agent_res.data.get("total_files_analyzed")
                if (ph_agent_res and ph_agent_res.data)
                else None
            )
            chunks_cnt = (
                ph_agent_res.data.get("chunks_analyzed")
                if (ph_agent_res and ph_agent_res.data)
                else None
            )
            raw_chunk_execs = (
                port_data.get("chunk_executions", []) if isinstance(port_data, dict) else []
            )
            chunk_executions: list[ChunkExecutionReport] = []
            if isinstance(raw_chunk_execs, list):
                for raw_ce in raw_chunk_execs:
                    if not isinstance(raw_ce, dict):
                        continue
                    try:
                        chunk_executions.append(ChunkExecutionReport.model_validate(raw_ce))
                    except Exception:
                        continue

            hiring_signals_report = HiringSignalsReport(
                enabled=True,
                project_types=detected_ptypes,
                executive_summary=exec_s,
                executive_brief=exec_s,
                technical_perspective=tech_s,
                engineer_lens=tech_s,
                nontechnical_perspective=nontech_s,
                recruiter_lens=nontech_s,
                limitations=limit_s,
                context_tokens=ctx_toks,
                total_files_analyzed=files_analyzed,
                chunks_analyzed=chunks_cnt,
                chunk_executions=chunk_executions,
                signals=signal_items,
                demonstrated_count=sum(1 for s in signal_items if s.status == "demonstrated"),
                potential_count=sum(1 for s in signal_items if s.status == "potential"),
                gap_count=sum(1 for s in signal_items if s.status == "gap"),
                unknown_count=sum(1 for s in signal_items if s.status == "unknown"),
            )

            # Prevent positive signals from polluting defect findings & --fail-on gates
            completed_agent_names = set(state.completed_agents())
            other_agents = [
                name
                for name in completed_agent_names
                if name not in ("repository-analyst", "hiring-signals")
            ]
            is_isolated = len(other_agents) == 0

            if not is_isolated:
                # In multi-agent reviews, demonstrated & unknown signals are retained in
                # report.hiring_signals and excluded from defect findings
                filtered_final: list[SynthesizedFinding] = []
                for ff in final_findings:
                    is_ph = ff.category == FindingCategory.HIRING_SIGNALS or any(
                        fid.startswith("hiring-signals") or fid.startswith("hiring")
                        for fid in ff.finding_ids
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
            rf_details, rf_combined_ev = resolve_evidence_for_finding(rf, state, resolver=resolver)
            rf_contribs = (
                [
                    ContributorAttribution(**c)
                    for c in resolver.aggregate_for_evidence_list(rf_details)
                ]
                if resolver is not None
                else []
            )
            rf_primary = rf_contribs[0].name if rf_contribs else None
            enriched_raw_findings.append(
                rf.model_copy(
                    update={
                        "evidence": rf_combined_ev,
                        "evidence_details": rf_details,
                        "contributors": rf_contribs,
                        "primary_contributor": rf_primary,
                    }
                )
            )

        total_usage: LLMUsage | None = None
        synthesis_usage: LLMUsage | None = None
        synthesis_provider: str | None = None
        synthesis_model: str | None = None
        if state.execution is not None:
            total_usage = state.execution.total_usage
            synthesis_usage = state.execution.synthesis_usage
            synthesis_provider = getattr(state.execution, "synthesis_provider", None)
            synthesis_model = getattr(state.execution, "synthesis_model", None)
        elif total_usage is None and port_result is not None:
            port_usage = getattr(port_result, "usage", None)
            if port_usage is not None:
                total_usage = port_usage
            elif hiring_signals_report is not None and hiring_signals_report.chunk_executions:
                sum_in = sum(ce.input_tokens for ce in hiring_signals_report.chunk_executions)
                sum_out = sum(ce.output_tokens for ce in hiring_signals_report.chunk_executions)
                sum_tot = sum(ce.total_tokens for ce in hiring_signals_report.chunk_executions)
                if sum_tot > 0 or sum_in > 0 or sum_out > 0:
                    total_usage = LLMUsage(
                        input_tokens=sum_in,
                        output_tokens=sum_out,
                        total_tokens=sum_tot or (sum_in + sum_out),
                    )

        stats = ReviewStatistics(
            agents_executed=agents_executed,
            raw_findings=len(enriched_raw_findings),
            consolidated_findings=len(final_findings),
            themes=len(themes),
            total_tokens=total_usage.total_tokens if total_usage else None,
            prompt_tokens=total_usage.input_tokens if total_usage else None,
            completion_tokens=total_usage.output_tokens if total_usage else None,
        )

        # Collect order-preserving unique providers and models across executed agents & synthesis
        providers_list: list[str] = []
        models_list: list[str] = []
        for ae in agent_executions:
            if ae.status == "skipped":
                continue
            if ae.provider and ae.provider not in providers_list:
                providers_list.append(ae.provider)
            if ae.model and ae.model not in models_list:
                models_list.append(ae.model)
        if synthesis_provider and synthesis_provider not in providers_list:
            providers_list.append(synthesis_provider)
        if synthesis_model and synthesis_model not in models_list:
            models_list.append(synthesis_model)
        for hp in hiring_providers:
            if hp and hp not in providers_list:
                providers_list.append(hp)
        for hm in hiring_models:
            if hm and hm not in models_list:
                models_list.append(hm)
        if state.execution is not None:
            if state.execution.provider and not providers_list:
                providers_list.append(state.execution.provider)
            if state.execution.model and not models_list:
                models_list.append(state.execution.model)

        top_provider = (
            state.execution.provider
            if state.execution is not None and state.execution.provider
            else (providers_list[0] if providers_list else None)
        )
        top_model = (
            state.execution.model
            if state.execution is not None and state.execution.model
            else (models_list[0] if models_list else None)
        )

        meta = getattr(state, "metadata", None) or {}
        failed_agent_names = list(
            meta.get("failed_agent_names")
            or [ae.agent_name for ae in agent_executions if ae.status == "failed"]
        )
        synthesis_fallback = bool(
            meta.get("synthesis_fallback")
            or getattr(getattr(state, "synthesis", None), "used_deterministic_fallback", False)
        )
        raw_reason = meta.get("synthesis_fallback_reason") or getattr(
            getattr(state, "synthesis", None), "fallback_reason", None
        )
        synthesis_fallback_reason = str(raw_reason) if raw_reason else None
        incomplete_review = bool(
            meta.get("incomplete_review") or failed_agent_names or synthesis_fallback
        )
        checkpoint_retained = bool(meta.get("checkpoint_retained", False))
        recovery_command = str(meta["recovery_command"]) if meta.get("recovery_command") else None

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
            provider=top_provider,
            model=top_model,
            providers=providers_list,
            models=models_list,
            synthesis_provider=synthesis_provider,
            synthesis_model=synthesis_model,
            agent_executions=agent_executions,
            repository_overview=repo_overview,
            hiring_signals=hiring_signals_report,
            incomplete_review=incomplete_review,
            failed_agent_names=failed_agent_names,
            synthesis_fallback=synthesis_fallback,
            synthesis_fallback_reason=synthesis_fallback_reason,
            checkpoint_retained=checkpoint_retained,
            recovery_command=recovery_command,
        )


ReviewReport = FinalReviewReport


def extract_keyword_anchors(finding: Any) -> list[str]:
    """Extract distinctive identifiers, config keys, job names, or uppercase tokens."""
    title = str(getattr(finding, "title", "") or "")
    summary = str(getattr(finding, "summary", "") or getattr(finding, "description", "") or "")
    text = f"{title} {summary}"

    anchors: list[str] = []

    # 1. Backticked tokens: `foo_bar`
    backticked = re.findall(r"`([^`]+)`", text)
    for b in backticked:
        cleaned = b.strip()
        if len(cleaned) >= 3 and cleaned not in anchors:
            anchors.append(cleaned)

    # 2. Specific compound tokens (e.g. windows-install, continue-on-error)
    special_tokens = re.findall(r"\b[a-zA-Z0-9_]+(?:[-/.][a-zA-Z0-9_:]+)+\b", text)
    for s in special_tokens:
        if len(s) >= 4 and s not in anchors:
            anchors.append(s)

    # 3. Uppercase / screaming snake tokens: ERB_OPENROUTER_ZDR
    upper_tokens = re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", text)
    stop_upper = {
        "THE",
        "AND",
        "FOR",
        "NOT",
        "YES",
        "NONE",
        "TRUE",
        "FALSE",
        "NULL",
        "WARN",
        "INFO",
        "CRITICAL",
        "HIGH",
        "MEDIUM",
        "LOW",
        "LINE",
        "FILE",
    }
    for u in upper_tokens:
        if u not in stop_upper and len(u) >= 4 and u not in anchors:
            anchors.append(u)

    # 4. Quoted tokens: "foo" or 'foo'
    quoted = re.findall(r'["\']([^"\']{3,40})["\']', text)
    for q in quoted:
        cleaned = q.strip()
        if cleaned not in anchors and not any(c in cleaned for c in "\n\r\t"):
            anchors.append(cleaned)

    # 5. Distinctive identifiers (camelCase or snake_case >= 4 chars)
    identifiers = re.findall(r"\b[a-zA-Z][a-zA-Z0-9_]{3,}\b", text)
    stop_words = {
        "should",
        "ensure",
        "review",
        "remediate",
        "finding",
        "because",
        "default",
        "without",
        "against",
        "across",
        "missing",
        "failed",
    }
    for ident in identifiers:
        if ident.lower() not in stop_words and ident not in anchors:
            if "_" in ident or any(c.isupper() for c in ident[1:]):
                anchors.append(ident)

    return anchors


def resolve_evidence_for_finding(
    finding: Any,
    state: ReviewState,
    resolver: Any = None,
) -> tuple[list[ResolvedEvidence], list[str]]:
    """Resolve opaque evidence IDs into file paths, line ranges, roles, and excerpts."""
    resolved_details: list[ResolvedEvidence] = []
    seen_detail_keys: set[tuple[str, int | None, int | None, str]] = set()

    # Gather citations: from evidence_citations or evidence_ids
    raw_citations = list(getattr(finding, "evidence_citations", []) or [])
    evidence_ids = list(getattr(finding, "evidence_ids", []) or [])

    citations: list[EvidenceCitation] = []
    for c in raw_citations:
        if isinstance(c, EvidenceCitation):
            citations.append(c)
        elif isinstance(c, dict) and "evidence_id" in c:
            citations.append(EvidenceCitation(**c))

    covered_ids = {c.evidence_id for c in citations}
    for eid in evidence_ids:
        if eid not in covered_ids:
            citations.append(EvidenceCitation(evidence_id=eid))
            covered_ids.add(eid)

    # If no citations or evidence_ids, check finding.evidence as fallback
    if not citations and getattr(finding, "evidence", None):
        for e in finding.evidence:
            e_str = str(e).strip()
            l_start, l_end = extract_evidence_line_bounds(e_str)
            citations.append(
                EvidenceCitation(evidence_id=e_str, line_start=l_start, line_end=l_end)
            )

    keyword_anchors = extract_keyword_anchors(finding)

    for cit in citations:
        ev_id = cit.evidence_id
        item = state.get_evidence_item(ev_id) if hasattr(state, "get_evidence_item") else None
        if item is None and hasattr(state, "evidence_catalog"):
            item = state.evidence_catalog.get(ev_id)
        if item is None and hasattr(state, "_evidence_catalog"):
            item = state._evidence_catalog.get(ev_id)

        if item is None:
            # Backward Compatibility Guard: unregistered ID in synthetic fixtures
            continue

        # Role (from source_role / kind / evidence_type)
        role: str | None = None
        if hasattr(item, "source_role") and item.source_role:
            role = str(
                item.source_role.value if hasattr(item.source_role, "value") else item.source_role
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

        # Slicing logic
        if item.content is None:
            slice_start = cit.line_start or item.line_start
            slice_end = cit.line_end or item.line_end
            if item.path:
                if slice_start is not None and slice_end is not None:
                    loc = (
                        f"{item.path}:{slice_start}"
                        if slice_start == slice_end
                        else f"{item.path}:{slice_start}-{slice_end}"
                    )
                elif slice_start is not None:
                    loc = f"{item.path}:{slice_start}"
                else:
                    loc = str(item.path)
            else:
                loc = (
                    getattr(item, "title", None) or getattr(item, "kind", None) or item.evidence_id
                )

            contribs: list[ContributorAttribution] = []
            if resolver is not None and item.path:
                raw_c = resolver.resolve_for_location(item.path, slice_start, slice_end)
                contribs = [ContributorAttribution(**c) for c in raw_c]

            detail_key = (item.evidence_id, slice_start, slice_end, loc)
            if detail_key not in seen_detail_keys:
                seen_detail_keys.add(detail_key)
                resolved_details.append(
                    ResolvedEvidence(
                        evidence_id=item.evidence_id,
                        path=item.path if item.path else None,
                        line_start=slice_start,
                        line_end=slice_end,
                        location=loc,
                        role=role,
                        excerpt=None,
                        is_excerpt=item.is_excerpt,
                        contributors=contribs,
                    )
                )
            continue

        all_lines = item.content.splitlines()
        total_lines = len(all_lines)
        item_base_start = item.line_start or 1
        max_file_line = item_base_start + total_lines - 1 if total_lines > 0 else item_base_start

        # Determine effective line bounds
        has_explicit_citation_lines = cit.line_start is not None or cit.line_end is not None
        effective_start = cit.line_start if cit.line_start is not None else item.line_start
        effective_end = cit.line_end if cit.line_end is not None else item.line_end

        # Check if full-file/unscoped citation on a large file
        is_blind_full_file = total_lines > MAX_EVIDENCE_EXCERPT_LINES and (
            effective_start is None
            or (
                effective_start <= item_base_start
                and (effective_end is None or effective_end >= max_file_line)
            )
        )

        if not is_blind_full_file and has_explicit_citation_lines:
            # 1. Exact line-range slicing
            req_start = cit.line_start or cit.line_end or item_base_start
            req_end = cit.line_end or cit.line_start or req_start
            if req_start > req_end:
                req_start, req_end = req_end, req_start

            padded_start = req_start - CONTEXT_PADDING_LINES
            padded_end = req_end + CONTEXT_PADDING_LINES

            slice_start = max(item_base_start, min(padded_start, max_file_line))
            slice_end = max(slice_start, min(padded_end, max_file_line))

            if (slice_end - slice_start + 1) > MAX_EVIDENCE_EXCERPT_LINES:
                slice_end = slice_start + MAX_EVIDENCE_EXCERPT_LINES - 1

            idx_start = slice_start - item_base_start
            idx_end = slice_end - item_base_start + 1
            sliced_lines = all_lines[idx_start:idx_end]
            excerpt = "\n".join(sliced_lines)
            if len(excerpt) > MAX_EVIDENCE_EXCERPT_CHARS:
                excerpt = excerpt[:MAX_EVIDENCE_EXCERPT_CHARS]

            is_excerpt = (
                slice_start > 1
                or slice_end < (item_base_start + total_lines - 1)
                or item.is_excerpt
            )
            loc = (
                f"{item.path}:{slice_start}"
                if slice_start == slice_end
                else f"{item.path}:{slice_start}-{slice_end}"
            )
        elif total_lines <= MAX_EVIDENCE_EXCERPT_LINES:
            # Fits within MAX_EVIDENCE_EXCERPT_LINES and no explicit citation line bounds
            if item.line_start is not None or item.line_end is not None:
                slice_start = item.line_start or item_base_start
                slice_end = item.line_end or max_file_line
                sliced_lines = all_lines
                excerpt = "\n".join(sliced_lines)
                is_excerpt = (
                    slice_start > 1
                    or slice_end < (item_base_start + total_lines - 1)
                    or item.is_excerpt
                )
                loc = (
                    f"{item.path}:{slice_start}"
                    if slice_start == slice_end
                    else f"{item.path}:{slice_start}-{slice_end}"
                )
            else:
                slice_start = None
                slice_end = None
                excerpt = item.content
                is_excerpt = item.is_excerpt
                loc = str(item.path)
        else:
            # 2. Hardcoded fallback guard for un-scoped or full-file citations on large files
            # Step A: Keyword-anchor window
            match_idx: int | None = None
            for anchor in keyword_anchors:
                for idx, line in enumerate(all_lines):
                    if anchor in line or (len(anchor) >= 4 and anchor.lower() in line.lower()):
                        match_idx = idx
                        break
                if match_idx is not None:
                    break

            if match_idx is not None:
                window_start_idx = max(0, match_idx - 8)
                window_end_idx = min(total_lines - 1, match_idx + 24)
                if (window_end_idx - window_start_idx + 1) > MAX_EVIDENCE_EXCERPT_LINES:
                    window_end_idx = window_start_idx + MAX_EVIDENCE_EXCERPT_LINES - 1
            else:
                # Step B: Bounded head cap
                lock_exts = (
                    ".lock",
                    "lock",
                    "package-lock.json",
                    "poetry.lock",
                    "pnpm-lock.yaml",
                    "uv.lock",
                )
                is_dep = (
                    role in ("dependency", "lockfile")
                    or (
                        item.path
                        and (
                            item.path.endswith(lock_exts) or "lock" in Path(item.path).name.lower()
                        )
                    )
                    or getattr(item, "evidence_type", None) == EvidenceType.DEPENDENCY
                )
                head_cap = 25 if is_dep else MAX_EVIDENCE_EXCERPT_LINES
                window_start_idx = 0
                window_end_idx = min(total_lines, head_cap) - 1

            slice_start = item_base_start + window_start_idx
            slice_end = item_base_start + window_end_idx
            sliced_lines = all_lines[window_start_idx : window_end_idx + 1]
            excerpt = "\n".join(sliced_lines)
            if len(excerpt) > MAX_EVIDENCE_EXCERPT_CHARS:
                excerpt = excerpt[:MAX_EVIDENCE_EXCERPT_CHARS]
            is_excerpt = True
            loc = (
                f"{item.path}:{slice_start}"
                if slice_start == slice_end
                else f"{item.path}:{slice_start}-{slice_end}"
            )

        contribs = []
        if resolver is not None and item.path:
            raw_c = resolver.resolve_for_location(item.path, slice_start, slice_end)
            contribs = [ContributorAttribution(**c) for c in raw_c]

        detail_key = (item.evidence_id, slice_start, slice_end, loc)
        if detail_key not in seen_detail_keys:
            seen_detail_keys.add(detail_key)
            resolved_details.append(
                ResolvedEvidence(
                    evidence_id=item.evidence_id,
                    path=item.path if item.path else None,
                    line_start=slice_start,
                    line_end=slice_end,
                    location=loc,
                    role=role,
                    excerpt=excerpt,
                    is_excerpt=is_excerpt,
                    contributors=contribs,
                )
            )

    if resolved_details:
        combined_evidence = list(dict.fromkeys(d.location for d in resolved_details))
    else:
        combined_evidence = list(dict.fromkeys(getattr(finding, "evidence", []) or []))

    return resolved_details, combined_evidence
