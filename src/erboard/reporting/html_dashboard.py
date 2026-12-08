from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from erboard.reporting.formatter import _finding_sort_key, _format_finding_json, _theme_sort_key

if TYPE_CHECKING:
    from erboard.reporting.models import FinalReviewReport


def compute_finding_fingerprint(finding: Any) -> str:
    """Compute a deterministic finding fingerprint matching JS computeFindingFingerprint."""
    if not finding:
        return ""
    if hasattr(finding, "category"):
        cat_val = getattr(finding.category, "value", str(finding.category))
    elif isinstance(finding, dict):
        cat_val = str(finding.get("category", "general"))
    else:
        cat_val = "general"
    cat = (cat_val or "general").lower().strip()

    if hasattr(finding, "title"):
        title_val = finding.title or ""
    elif isinstance(finding, dict):
        title_val = str(finding.get("title", ""))
    else:
        title_val = ""
    title = re.sub(r"[^\w\s]", "", title_val.lower())
    title = re.sub(r"\s+", " ", title).strip()

    primary_path = ""
    evidence_details = getattr(finding, "evidence_details", None)
    if evidence_details is None and isinstance(finding, dict):
        evidence_details = finding.get("evidence_details")
    if evidence_details and len(evidence_details) > 0:
        first_ed = evidence_details[0]
        if hasattr(first_ed, "path") or hasattr(first_ed, "location"):
            primary_path = (
                getattr(first_ed, "path", None) or getattr(first_ed, "location", None) or ""
            ).strip()
        elif isinstance(first_ed, dict):
            primary_path = (first_ed.get("path") or first_ed.get("location") or "").strip()
    elif hasattr(finding, "evidence") and finding.evidence:
        primary_path = str(finding.evidence[0]).strip()
    elif isinstance(finding, dict) and finding.get("evidence"):
        primary_path = str(finding["evidence"][0]).strip()

    clean_path = primary_path.lower().replace("\\", "/").split(":")[0].strip()
    return f"{cat}::{title}::{clean_path}"


@dataclass(frozen=True)
class ArchetypeProfile:
    project_type: str
    title: str
    subtitle: str
    accent_name: str
    primary_color: str
    primary_hover: str
    accent_color: str
    bg_gradient: str
    focus_categories: list[str]


ARCHETYPE_PROFILES: dict[str, ArchetypeProfile] = {
    "service": ArchetypeProfile(
        project_type="service",
        title="Backend Service & API Architecture View",
        subtitle="High-throughput service architecture, reliability, and API contract review",
        accent_name="indigo",
        primary_color="#6366f1",
        primary_hover="#4f46e5",
        accent_color="#06b6d4",
        bg_gradient=(
            "linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(6, 182, 212, 0.06) 100%)"
        ),
        focus_categories=[
            "API Design",
            "Reliability",
            "Scalability",
            "Observability",
            "Security",
            "Data Architecture",
        ],
    ),
    "cli": ArchetypeProfile(
        project_type="cli",
        title="CLI & Developer Tooling View",
        subtitle="Command-line ergonomics, speed, reliability, and developer experience review",
        accent_name="emerald",
        primary_color="#10b981",
        primary_hover="#059669",
        accent_color="#f59e0b",
        bg_gradient=(
            "linear-gradient(135deg, rgba(16, 185, 129, 0.12) 0%, rgba(245, 158, 11, 0.06) 100%)"
        ),
        focus_categories=[
            "Developer Experience",
            "Reliability",
            "Performance",
            "Code Quality",
            "Product Engineering",
        ],
    ),
    "worker": ArchetypeProfile(
        project_type="worker",
        title="Asynchronous Worker & Event Pipeline View",
        subtitle="Background queues, event stream pipelines, and distributed processing review",
        accent_name="violet",
        primary_color="#8b5cf6",
        primary_hover="#7c3aed",
        accent_color="#d946ef",
        bg_gradient=(
            "linear-gradient(135deg, rgba(139, 92, 246, 0.12) 0%, rgba(217, 70, 239, 0.06) 100%)"
        ),
        focus_categories=[
            "Event-Driven Systems",
            "Distributed Systems",
            "Reliability",
            "Concurrency/Scalability",
        ],
    ),
    "frontend": ArchetypeProfile(
        project_type="frontend",
        title="Frontend & UI Engineering View",
        subtitle=(
            "Client-side application performance, component architecture, and accessibility review"
        ),
        accent_name="sky",
        primary_color="#0284c7",
        primary_hover="#0369a1",
        accent_color="#f43f5e",
        bg_gradient=(
            "linear-gradient(135deg, rgba(2, 132, 199, 0.12) 0%, rgba(244, 63, 94, 0.06) 100%)"
        ),
        focus_categories=[
            "Frontend Engineering",
            "Rendering Performance",
            "Caching",
            "Maintainability",
        ],
    ),
    "library": ArchetypeProfile(
        project_type="library",
        title="SDK & Library Package View",
        subtitle="Reusable library public API surface, backward compatibility, and typing review",
        accent_name="blue",
        primary_color="#2563eb",
        primary_hover="#1d4ed8",
        accent_color="#6366f1",
        bg_gradient=(
            "linear-gradient(135deg, rgba(37, 99, 235, 0.12) 0%, rgba(99, 102, 241, 0.06) 100%)"
        ),
        focus_categories=[
            "API Design",
            "Maintainability",
            "Code Quality",
            "Testing",
            "Documentation",
        ],
    ),
    "tooling": ArchetypeProfile(
        project_type="tooling",
        title="Engineering Tooling & Analyzer View",
        subtitle="Static analysis, build automation, developer tooling, and test harness review",
        accent_name="teal",
        primary_color="#0d9488",
        primary_hover="#0f766e",
        accent_color="#f97316",
        bg_gradient=(
            "linear-gradient(135deg, rgba(13, 148, 136, 0.12) 0%, rgba(249, 115, 22, 0.06) 100%)"
        ),
        focus_categories=[
            "Code Quality",
            "Performance",
            "Developer Experience",
            "Testing",
        ],
    ),
    "unknown": ArchetypeProfile(
        project_type="unknown",
        title="General Software Engineering Review View",
        subtitle="Comprehensive review across architecture, code quality, and reliability",
        accent_name="slate",
        primary_color="#475569",
        primary_hover="#334155",
        accent_color="#3b82f6",
        bg_gradient=(
            "linear-gradient(135deg, rgba(71, 85, 105, 0.12) 0%, rgba(59, 130, 246, 0.06) 100%)"
        ),
        focus_categories=[
            "Architecture",
            "Code Quality",
            "Security",
            "Reliability",
            "Performance",
        ],
    ),
}

TEMPLATES_DIR = Path(__file__).parent / "templates"

DEFECT_REVIEW_HERO_TITLE = "Engineering Defect Review"
DEFECT_REVIEW_HERO_SUBTITLE = (
    "Evidence-grounded architecture, security, reliability, and code quality review across "
    "repository disciplines."
)


def resolve_primary_project_type(project_types: list[str] | None) -> str:
    """Resolve the primary project type from detected types list."""
    if not project_types:
        return "unknown"
    known_order = ("service", "worker", "frontend", "cli", "library", "tooling")
    type_set = {t.lower().strip() for t in project_types if isinstance(t, str)}
    for known in known_order:
        if known in type_set:
            return known
    for pt in project_types:
        cleaned = pt.lower().strip()
        if cleaned in ARCHETYPE_PROFILES:
            return cleaned
    return "unknown"


def get_archetype_profile(project_type: str) -> ArchetypeProfile:
    """Get the archetype profile for a project type, falling back to unknown."""
    return ARCHETYPE_PROFILES.get(project_type.lower().strip(), ARCHETYPE_PROFILES["unknown"])


def sanitize_project_name(name: str | None) -> str:
    """Sanitize project name for directory and filename paths."""
    if not name:
        return "engineering-review-board"
    candidate = Path(name)
    if candidate.is_dir():
        basename = candidate.resolve().name
    else:
        basename = candidate.name or name
    sanitized = re.sub(r"[^\w\-_.]", "_", basename).strip("._")
    return sanitized or "engineering-review-board"


def get_reports_root_dir(base_dir: Path | None = None) -> Path:
    """Get the root reports directory ~/.erboard/reports/."""
    if base_dir is not None:
        return base_dir
    from erboard.llm.settings import get_erb_home

    return get_erb_home() / "reports"


def get_project_reports_dir(project_name: str, base_dir: Path | None = None) -> Path:
    """Get the per-project report directory under ~/.erboard/reports/<project-name>/."""
    root = get_reports_root_dir(base_dir=base_dir)
    return root / sanitize_project_name(project_name)


def list_available_projects(base_dir: Path | None = None) -> list[dict[str, Any]]:
    """List all projects in ~/.erboard/reports/ that have review reports available."""
    root = get_reports_root_dir(base_dir=base_dir)
    if not root.is_dir():
        return []

    projects: list[dict[str, Any]] = []
    for item in root.iterdir():
        if not item.is_dir():
            continue
        # Skip temporary test folders if any
        if item.name.startswith(("test_cli_", "test_ci_", "test_runner_", "test_progress_")):
            continue

        has_manifest = (item / "manifest.json").is_file()
        report_files = [
            f for f in item.glob("*_report_*.json") if "_hiring-signals_report_" not in f.name
        ]
        has_port_manifest = (item / "hiring-signals_manifest.json").is_file() or (
            item / "portfolio_manifest.json"
        ).is_file()
        portfolio_files = list(item.glob("*_hiring-signals_report_*.json"))
        if not (has_manifest or report_files or has_port_manifest or portfolio_files):
            continue

        reports: list[dict[str, Any]] = []
        project_name = item.name
        latest_label = ""

        if has_manifest:
            try:
                manifest_data = json.loads((item / "manifest.json").read_text(encoding="utf-8"))
                reports = manifest_data.get("reports", [])
                project_name = manifest_data.get("project_name", item.name)
            except Exception:
                reports = []

        if not reports and report_files:
            data = scan_reports_dir(item, project_name=item.name)
            reports = data.get("reports", [])

        if not reports and has_port_manifest:
            try:
                p_path = item / "hiring-signals_manifest.json"
                if not p_path.is_file():
                    p_path = item / "portfolio_manifest.json"
                pdata = json.loads(p_path.read_text(encoding="utf-8"))
                reports = pdata.get("reports", [])
                project_name = pdata.get("project_name", item.name)
            except Exception:
                reports = []

        if not reports and portfolio_files:
            pdata = scan_hiring_signals_reports_dir(item, project_name=item.name)
            reports = pdata.get("reports", [])

        all_matching_files = report_files + portfolio_files
        if reports:
            latest_label = reports[0].get("label", "")
            try:
                newest_file = max(all_matching_files, key=lambda f: f.stat().st_mtime, default=item)
                sort_timestamp = newest_file.stat().st_mtime
            except OSError:
                sort_timestamp = item.stat().st_mtime
        else:
            try:
                sort_timestamp = item.stat().st_mtime
            except OSError:
                sort_timestamp = 0.0

        projects.append(
            {
                "project_name": project_name,
                "directory": item,
                "report_count": len(reports),
                "latest_label": latest_label,
                "sort_timestamp": sort_timestamp,
            }
        )

    projects.sort(key=lambda p: p["sort_timestamp"], reverse=True)
    return projects


REPORT_FILENAME_REGEX = re.compile(
    r"^(.*)_report_(\d{2})(\d{2})(\d{4})_(\d{2})(\d{2})(\d{2})\.json$"
)

HIRING_SIGNALS_REPORT_FILENAME_REGEX = re.compile(
    r"^(.*)_hiring-signals_report_(\d{2})(\d{2})(\d{4})_(\d{2})(\d{2})(\d{2})(?:_(\d+))?\.json$"
)


DASHBOARD_UI_VERSION = "2.0"


def scan_reports_dir(
    directory: Path,
    project_name: str | None = None,
    project_types: list[str] | None = None,
) -> dict[str, Any]:
    """Scan a project's report directory for all standard *_report_*.json files,
    sorted newest-first.
    """
    resolved_dir = Path(directory)
    name = project_name or resolved_dir.name or "engineering-review-board"
    types = list(project_types) if project_types else []

    report_entries: list[dict[str, Any]] = []

    if resolved_dir.is_dir():
        for file_path in resolved_dir.glob("*_report_*.json"):
            filename = file_path.name
            if "_hiring-signals_report_" in filename:
                continue
            match = REPORT_FILENAME_REGEX.match(filename)
            if match:
                _pname, dd, mm, yyyy, hh, minute, ss = match.groups()
                sort_key = (int(yyyy), int(mm), int(dd), int(hh), int(minute), int(ss))
                label = f"{dd}-{mm}-{yyyy} {hh}:{minute}:{ss}"
                timestamp_str = f"{dd}{mm}{yyyy}_{hh}{minute}{ss}"
            else:
                try:
                    mtime = datetime.fromtimestamp(file_path.stat().st_mtime)
                    sort_key = (
                        mtime.year,
                        mtime.month,
                        mtime.day,
                        mtime.hour,
                        mtime.minute,
                        mtime.second,
                    )
                    label = mtime.strftime("%d-%m-%Y %H:%M:%S")
                    timestamp_str = mtime.strftime("%d%m%Y_%H%M%S")
                except OSError:
                    sort_key = (0, 0, 0, 0, 0, 0)
                    label = filename
                    timestamp_str = ""

            report_entries.append(
                {
                    "filename": filename,
                    "label": label,
                    "timestamp": timestamp_str,
                    "_sort_key": sort_key,
                }
            )

    report_entries.sort(key=lambda r: r["_sort_key"], reverse=True)

    cleaned_reports = [
        {
            "filename": r["filename"],
            "label": r["label"],
            "timestamp": r["timestamp"],
        }
        for r in report_entries
    ]

    latest = cleaned_reports[0]["filename"] if cleaned_reports else None

    # Try reading project types from existing manifest if empty
    if not types and resolved_dir.is_dir():
        manifest_path = resolved_dir / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_data.get("project_types"):
                    types = manifest_data["project_types"]
            except Exception:
                pass

    primary_type = resolve_primary_project_type(types)
    archetype = get_archetype_profile(primary_type)
    archetype_data = {
        "project_type": archetype.project_type,
        "title": archetype.title,
        "subtitle": archetype.subtitle,
        "accent_name": archetype.accent_name,
        "primary_color": archetype.primary_color,
        "primary_hover": archetype.primary_hover,
        "accent_color": archetype.accent_color,
        "bg_gradient": archetype.bg_gradient,
        "focus_categories": archetype.focus_categories,
    }

    return {
        "ui_version": DASHBOARD_UI_VERSION,
        "project_name": name,
        "project_types": types,
        "archetype": archetype_data,
        "latest": latest,
        "reports": cleaned_reports,
    }


def scan_hiring_signals_reports_dir(
    directory: Path,
    project_name: str | None = None,
    project_types: list[str] | None = None,
) -> dict[str, Any]:
    """Scan a project's report directory for all *_hiring-signals_report_*.json files,
    sorted newest-first.
    """
    resolved_dir = Path(directory)
    name = project_name or resolved_dir.name or "engineering-review-board"
    types = list(project_types) if project_types else []

    report_entries: list[dict[str, Any]] = []

    if resolved_dir.is_dir():
        for file_path in resolved_dir.glob("*_hiring-signals_report_*.json"):
            filename = file_path.name
            match = HIRING_SIGNALS_REPORT_FILENAME_REGEX.match(filename)
            if match:
                _pname, dd, mm, yyyy, hh, minute, ss, seq = match.groups()
                seq_int = int(seq) if seq else 0
                sort_key = (int(yyyy), int(mm), int(dd), int(hh), int(minute), int(ss), seq_int)
                seq_suffix = f" ({seq_int})" if seq_int else ""
                label = f"{dd}-{mm}-{yyyy} {hh}:{minute}:{ss}{seq_suffix}"
                ts_suffix = f"_{seq_int}" if seq_int else ""
                timestamp_str = f"{dd}{mm}{yyyy}_{hh}{minute}{ss}{ts_suffix}"
            else:
                try:
                    mtime = datetime.fromtimestamp(file_path.stat().st_mtime)
                    sort_key = (
                        mtime.year,
                        mtime.month,
                        mtime.day,
                        mtime.hour,
                        mtime.minute,
                        mtime.second,
                        0,
                    )
                    label = mtime.strftime("%d-%m-%Y %H:%M:%S")
                    timestamp_str = mtime.strftime("%d%m%Y_%H%M%S")
                except OSError:
                    sort_key = (0, 0, 0, 0, 0, 0, 0)
                    label = filename
                    timestamp_str = ""

            report_entries.append(
                {
                    "filename": filename,
                    "label": label,
                    "timestamp": timestamp_str,
                    "_sort_key": sort_key,
                }
            )

    report_entries.sort(key=lambda r: r["_sort_key"], reverse=True)

    cleaned_reports = [
        {
            "filename": r["filename"],
            "label": r["label"],
            "timestamp": r["timestamp"],
        }
        for r in report_entries
    ]

    latest = cleaned_reports[0]["filename"] if cleaned_reports else None

    # Try reading project types from hiring signals manifest or standard manifest
    if not types and resolved_dir.is_dir():
        port_manifest = resolved_dir / "hiring-signals_manifest.json"
        if not port_manifest.is_file():
            port_manifest = resolved_dir / "portfolio_manifest.json"
        if port_manifest.is_file():
            try:
                m_data = json.loads(port_manifest.read_text(encoding="utf-8"))
                if m_data.get("project_types"):
                    types = m_data["project_types"]
            except Exception:
                pass
        if not types:
            std_manifest = resolved_dir / "manifest.json"
            if std_manifest.is_file():
                try:
                    m_data = json.loads(std_manifest.read_text(encoding="utf-8"))
                    if m_data.get("project_types"):
                        types = m_data["project_types"]
                except Exception:
                    pass

    return {
        "ui_version": DASHBOARD_UI_VERSION,
        "project_name": name,
        "project_types": types,
        "latest": latest,
        "reports": cleaned_reports,
    }


def update_hiring_signals_manifest(
    directory: Path,
    project_name: str,
    project_types: list[str],
) -> Path:
    """Generate or update hiring-signals_manifest.json in the project report directory."""
    manifest_data = scan_hiring_signals_reports_dir(
        directory=directory,
        project_name=project_name,
        project_types=project_types,
    )
    manifest_path = directory / "hiring-signals_manifest.json"
    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")
    legacy_manifest = directory / "portfolio_manifest.json"
    if legacy_manifest.is_file():
        try:
            legacy_manifest.unlink()
        except OSError:
            pass
    return manifest_path


def update_portfolio_manifest(
    directory: Path,
    project_name: str,
    project_types: list[str],
) -> Path:
    """Backward-compatible alias for update_hiring_signals_manifest."""
    return update_hiring_signals_manifest(
        directory=directory,
        project_name=project_name,
        project_types=project_types,
    )


def generate_portfolio_css() -> str:
    """Read the dedicated portfolio.css stylesheet bundle."""
    return (TEMPLATES_DIR / "portfolio.css").read_text(encoding="utf-8")


def generate_portfolio_js() -> str:
    """Read the dedicated portfolio.js client logic bundle."""
    return (TEMPLATES_DIR / "portfolio.js").read_text(encoding="utf-8")


def generate_hiring_signals_html(
    project_name: str,
    initial_report_json: str | None = None,
) -> str:
    """Generate self-contained HTML5 hiring signals dashboard markup."""
    clean_name = sanitize_project_name(project_name)
    embedded_json_tag = ""
    if initial_report_json:
        safe_json = initial_report_json.replace("</script>", "<\\/script>")
        embedded_json_tag = (
            f'<script id="initial-report-data" type="application/json">\n{safe_json}\n</script>'
        )

    html_template_file = TEMPLATES_DIR / "hiring-signals-report.html"
    content = html_template_file.read_text(encoding="utf-8")
    return content.replace("{{PROJECT_NAME}}", clean_name).replace(
        "{{EMBEDDED_INITIAL_DATA}}", embedded_json_tag
    )


def _ensure_project_docs_json(project_dir: Path, *, refresh_ui: bool = False) -> Path:
    """Ensure ~/.erboard/reports/<project-name>/docs.json exists or is refreshed from template."""
    docs_path = project_dir / "docs.json"
    template_docs = TEMPLATES_DIR / "docs.json"
    if refresh_ui or not docs_path.exists():
        if template_docs.is_file():
            content = template_docs.read_text(encoding="utf-8")
            docs_path.write_text(content, encoding="utf-8")
    return docs_path


def backfill_reports_contributors(
    project_dir: Path,
    repo_path: Path | None = None,
) -> int:
    """Enrich existing report JSON files with Git contributor attributions without LLM calls."""
    resolved_project_dir = Path(project_dir)
    if not resolved_project_dir.is_dir():
        return 0

    actual_repo: Path | None = None
    if repo_path is not None and (repo_path / ".git").exists():
        actual_repo = repo_path.resolve()
    elif (resolved_project_dir / ".git").exists():
        actual_repo = resolved_project_dir.resolve()
    elif (Path.cwd() / ".git").exists() and sanitize_project_name(
        Path.cwd().name
    ) == resolved_project_dir.name:
        actual_repo = Path.cwd().resolve()
    else:
        for jf in resolved_project_dir.glob("*.json"):
            if jf.name in (
                "manifest.json",
                "hiring-signals_manifest.json",
                "portfolio_manifest.json",
                "triage_state.json",
                "docs.json",
            ):
                continue
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
                rep_val = data.get("repository")
                if rep_val and Path(rep_val).is_dir() and (Path(rep_val) / ".git").exists():
                    actual_repo = Path(rep_val).resolve()
                    break
            except Exception:
                pass
        if actual_repo is None and (Path.cwd() / ".git").exists():
            if sanitize_project_name(Path.cwd().name).lower() in resolved_project_dir.name.lower():
                actual_repo = Path.cwd().resolve()

    if actual_repo is None or not (actual_repo / ".git").exists():
        return 0

    from erboard.repository.git import GitContributorResolver, collect_repository_contributors

    resolver = GitContributorResolver(actual_repo)
    repo_contributors = collect_repository_contributors(actual_repo)
    repo_fallback_contribs = [
        {
            "name": c["name"],
            "email": c.get("email", ""),
            "ownership_percentage": c.get("commit_percentage", 100.0),
            "lines_owned": 0,
            "commit_count": c.get("commits_count", 1),
            "latest_commit_sha": c.get("latest_commit_sha"),
            "latest_commit_date": c.get("latest_commit_date"),
        }
        for c in repo_contributors
    ]

    backfilled_count = 0
    report_files = sorted(
        list(resolved_project_dir.glob("*_report_*.json"))
        + list(resolved_project_dir.glob("*_hiring-signals_report_*.json"))
    )

    for report_file in report_files:
        try:
            report_data = json.loads(report_file.read_text(encoding="utf-8"))
        except Exception:
            continue

        updated = False

        # 1. Enrich repository_overview
        if "repository_overview" not in report_data or not isinstance(
            report_data.get("repository_overview"), dict
        ):
            report_data["repository_overview"] = {}
        if (
            repo_contributors
            and report_data["repository_overview"].get("contributors") != repo_contributors
        ):
            report_data["repository_overview"]["contributors"] = repo_contributors
            updated = True

        # Deduplicate lockfiles in repository_overview
        repo_ov = report_data.get("repository_overview")
        if (
            isinstance(repo_ov, dict)
            and "lockfiles" in repo_ov
            and isinstance(repo_ov["lockfiles"], list)
        ):
            deduped_lfs = list(dict.fromkeys([Path(x).name for x in repo_ov["lockfiles"] if x]))
            if deduped_lfs != repo_ov["lockfiles"]:
                repo_ov["lockfiles"] = deduped_lfs
                if deduped_lfs:
                    repo_ov["has_lockfile"] = True
                updated = True

        # 2. Enrich standard findings
        findings = report_data.get("findings")
        if isinstance(findings, list):
            for f in findings:
                if not isinstance(f, dict):
                    continue
                ev_details = f.get("evidence_details")
                if isinstance(ev_details, list):
                    for ed in ev_details:
                        if not isinstance(ed, dict):
                            continue
                        loc_p = ed.get("path")
                        if not loc_p and ed.get("location"):
                            loc_p = ed.get("location").split(":")[0]
                        if loc_p:
                            c_list = resolver.resolve_for_location(
                                loc_p, ed.get("line_start"), ed.get("line_end")
                            )
                            if c_list != ed.get("contributors"):
                                ed["contributors"] = c_list
                                updated = True

                agg_contribs = resolver.aggregate_for_evidence_list(f.get("evidence_details", []))
                if not agg_contribs and f.get("evidence"):
                    dummy_details = []
                    for ev in f["evidence"]:
                        parts = str(ev).split(":")
                        ev_p = parts[0]
                        ls, le = None, None
                        if len(parts) > 1:
                            rp = parts[1].split("-")
                            try:
                                ls = int(rp[0])
                                le = int(rp[1]) if len(rp) > 1 else ls
                            except ValueError:
                                pass
                        c_list = resolver.resolve_for_location(ev_p, ls, le)
                        dummy_details.append({"contributors": c_list})
                    agg_contribs = resolver.aggregate_for_evidence_list(dummy_details)

                if not agg_contribs and repo_fallback_contribs:
                    agg_contribs = list(repo_fallback_contribs)

                if agg_contribs != f.get("contributors"):
                    f["contributors"] = agg_contribs
                    updated = True
                primary = agg_contribs[0]["name"] if agg_contribs else None
                if primary != f.get("primary_contributor"):
                    f["primary_contributor"] = primary
                    updated = True

        # 3. Enrich hiring signals
        hiring_signals = report_data.get("hiring_signals")
        if isinstance(hiring_signals, dict):
            signals = hiring_signals.get("signals")
            if isinstance(signals, list):
                for s in signals:
                    if not isinstance(s, dict):
                        continue
                    ev_details = s.get("evidence_details")
                    if isinstance(ev_details, list):
                        for ed in ev_details:
                            if not isinstance(ed, dict):
                                continue
                            loc_p = ed.get("path")
                            if not loc_p and ed.get("location"):
                                loc_p = ed.get("location").split(":")[0]
                            if loc_p:
                                c_list = resolver.resolve_for_location(
                                    loc_p, ed.get("line_start"), ed.get("line_end")
                                )
                                if c_list != ed.get("contributors"):
                                    ed["contributors"] = c_list
                                    updated = True

                    agg_contribs = resolver.aggregate_for_evidence_list(
                        s.get("evidence_details", [])
                    )
                    if not agg_contribs and s.get("evidence"):
                        dummy_details = []
                        for ev in s["evidence"]:
                            parts = str(ev).split(":")
                            ev_p = parts[0]
                            ls, le = None, None
                            if len(parts) > 1:
                                rp = parts[1].split("-")
                                try:
                                    ls = int(rp[0])
                                    le = int(rp[1]) if len(rp) > 1 else ls
                                except ValueError:
                                    pass
                            c_list = resolver.resolve_for_location(ev_p, ls, le)
                            dummy_details.append({"contributors": c_list})
                        agg_contribs = resolver.aggregate_for_evidence_list(dummy_details)

                    if not agg_contribs and repo_fallback_contribs:
                        agg_contribs = list(repo_fallback_contribs)

                    if agg_contribs != s.get("contributors"):
                        s["contributors"] = agg_contribs
                        updated = True
                    primary = agg_contribs[0]["name"] if agg_contribs else None
                    if primary != s.get("primary_contributor"):
                        s["primary_contributor"] = primary
                        updated = True

        if updated:
            try:
                report_file.write_text(json.dumps(report_data, indent=2) + "\n", encoding="utf-8")
                backfilled_count += 1
            except Exception:
                pass

    return backfilled_count


def refresh_portfolio_dashboard_ui(
    directory: Path,
    project_name: str | None = None,
    project_types: list[str] | None = None,
    repo_path: Path | None = None,
) -> tuple[Path, Path, Path, Path]:
    """Regenerate hiring-signals-report.html, portfolio.css, portfolio.js, docs.json,
    and hiring-signals_manifest.json.
    """
    resolved_dir = Path(directory)
    resolved_dir.mkdir(parents=True, exist_ok=True)
    _ensure_project_docs_json(resolved_dir, refresh_ui=True)
    backfill_reports_contributors(resolved_dir, repo_path=repo_path)
    manifest_data = scan_hiring_signals_reports_dir(
        resolved_dir,
        project_name=project_name,
        project_types=project_types,
    )
    pname = manifest_data["project_name"]

    initial_json: str | None = None
    latest_file = manifest_data.get("latest")
    if latest_file and (resolved_dir / latest_file).is_file():
        try:
            initial_json = (resolved_dir / latest_file).read_text(encoding="utf-8")
        except Exception:
            initial_json = None

    html_path = resolved_dir / "hiring-signals-report.html"
    css_path = resolved_dir / "portfolio.css"
    js_path = resolved_dir / "portfolio.js"
    manifest_path = resolved_dir / "hiring-signals_manifest.json"

    html_path.write_text(
        generate_hiring_signals_html(project_name=pname, initial_report_json=initial_json),
        encoding="utf-8",
    )
    css_path.write_text(generate_portfolio_css(), encoding="utf-8")
    js_path.write_text(generate_portfolio_js(), encoding="utf-8")
    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")

    legacy_manifest = resolved_dir / "portfolio_manifest.json"
    if legacy_manifest.is_file():
        try:
            legacy_manifest.unlink()
        except OSError:
            pass

    return html_path, css_path, js_path, manifest_path


def refresh_dashboard_ui(
    directory: Path | str,
    project_name: str | None = None,
    project_types: list[str] | None = None,
    repo_path: Path | None = None,
) -> tuple[Path, Path, Path, Path]:
    """Regenerate report.html, style.css, main.js, docs.json, and manifest.json in directory.
    Also regenerates hiring-signals dashboard assets if hiring-signals reports exist.
    """
    is_str = isinstance(directory, str)
    if is_str and not Path(directory).is_dir() and not Path(directory).is_absolute():
        resolved_dir = get_project_reports_dir(directory)
        if project_name is None:
            project_name = directory
    else:
        resolved_dir = Path(directory)
    resolved_dir.mkdir(parents=True, exist_ok=True)
    _ensure_project_docs_json(resolved_dir, refresh_ui=True)
    backfill_reports_contributors(resolved_dir, repo_path=repo_path)

    has_std = (
        (resolved_dir / "report.html").is_file()
        or (resolved_dir / "manifest.json").is_file()
        or bool(
            [
                f
                for f in resolved_dir.glob("*_report_*.json")
                if "_hiring-signals_report_" not in f.name
            ]
        )
    )
    has_port = (
        (resolved_dir / "hiring-signals-report.html").is_file()
        or (resolved_dir / "hiring-signals_manifest.json").is_file()
        or (resolved_dir / "portfolio_manifest.json").is_file()
        or bool(list(resolved_dir.glob("*_hiring-signals_report_*.json")))
    )

    if has_port:
        refresh_portfolio_dashboard_ui(
            resolved_dir,
            project_name=project_name,
            project_types=project_types,
        )

    manifest_data = scan_reports_dir(
        resolved_dir,
        project_name=project_name,
        project_types=project_types,
    )
    pname = manifest_data["project_name"]
    ptypes = manifest_data["project_types"]
    primary_type = resolve_primary_project_type(ptypes)
    archetype = get_archetype_profile(primary_type)

    initial_json: str | None = None
    latest_file = manifest_data.get("latest")
    if latest_file and (resolved_dir / latest_file).is_file():
        try:
            initial_json = (resolved_dir / latest_file).read_text(encoding="utf-8")
        except Exception:
            initial_json = None

    html_path = resolved_dir / "report.html"
    css_path = resolved_dir / "style.css"
    js_path = resolved_dir / "main.js"
    manifest_path = resolved_dir / "manifest.json"

    if has_std or not has_port:
        html_path.write_text(
            generate_report_html(
                project_name=pname,
                archetype=archetype,
                initial_report_json=initial_json,
            ),
            encoding="utf-8",
        )
        css_path.write_text(generate_style_css(archetype), encoding="utf-8")
        js_path.write_text(generate_main_js(), encoding="utf-8")
        manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")

    return html_path, css_path, js_path, manifest_path


def refresh_all_dashboards_ui(base_dir: Path | None = None) -> list[Path]:
    """Iterate over existing project folders in ~/.erboard/reports/ and refresh docs.json and UI."""
    root = get_reports_root_dir(base_dir=base_dir)
    if not root.is_dir():
        return []
    refreshed: list[Path] = []
    for item in sorted(root.iterdir()):
        if not item.is_dir():
            continue
        if item.name.startswith(("test_cli_", "test_ci_", "test_runner_", "test_progress_")):
            continue
        has_std = (
            (item / "manifest.json").is_file()
            or (item / "report.html").is_file()
            or bool(
                [f for f in item.glob("*_report_*.json") if "_hiring-signals_report_" not in f.name]
            )
        )
        has_port = (
            (item / "hiring-signals_manifest.json").is_file()
            or (item / "portfolio_manifest.json").is_file()
            or (item / "hiring-signals-report.html").is_file()
            or bool(list(item.glob("*_hiring-signals_report_*.json")))
        )
        if not (has_std or has_port or (item / "docs.json").is_file()):
            continue
        refresh_dashboard_ui(item)
        refreshed.append(item)
    return refreshed


def update_manifest(
    directory: Path,
    project_name: str,
    project_types: list[str],
) -> Path:
    """Generate or update manifest.json in the project report directory."""
    manifest_data = scan_reports_dir(
        directory=directory,
        project_name=project_name,
        project_types=project_types,
    )
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def generate_style_css(archetype: ArchetypeProfile) -> str:
    """Generate self-contained production Tailwind CSS bundle with theme and print styling."""
    css_template_file = TEMPLATES_DIR / "style.css"
    content = css_template_file.read_text(encoding="utf-8")
    return (
        content.replace("{{PRIMARY_COLOR}}", archetype.primary_color)
        .replace("{{PRIMARY_HOVER}}", archetype.primary_hover)
        .replace("{{ACCENT_COLOR}}", archetype.accent_color)
        .replace("{{BG_GRADIENT}}", archetype.bg_gradient)
    )


def generate_main_js() -> str:
    """Generate the interactive dashboard client JavaScript."""
    js_template_file = TEMPLATES_DIR / "main.js"
    return js_template_file.read_text(encoding="utf-8")


def generate_report_html(
    project_name: str,
    archetype: ArchetypeProfile,
    initial_report_json: str | None = None,
) -> str:
    """Generate self-contained HTML5 dashboard markup."""
    clean_name = sanitize_project_name(project_name)
    focus_badges = "".join(
        f'<span class="px-2.5 py-1 rounded-full text-xs font-semibold archetype-pill">{cat}</span>'
        for cat in archetype.focus_categories
    )

    embedded_json_tag = ""
    if initial_report_json:
        safe_json = initial_report_json.replace("</script>", "<\\/script>")
        embedded_json_tag = (
            f'<script id="initial-report-data" type="application/json">\n{safe_json}\n</script>'
        )

    html_template_file = TEMPLATES_DIR / "report.html"
    content = html_template_file.read_text(encoding="utf-8")
    return (
        content.replace("{{PROJECT_NAME}}", clean_name)
        .replace("{{ARCHETYPE_TITLE}}", DEFECT_REVIEW_HERO_TITLE)
        .replace("{{ARCHETYPE_SUBTITLE}}", DEFECT_REVIEW_HERO_SUBTITLE)
        .replace("{{FOCUS_BADGES}}", focus_badges)
        .replace("{{EMBEDDED_INITIAL_DATA}}", embedded_json_tag)
    )


def persist_html_dashboard(
    report: FinalReviewReport,
    review_config: Any,
    base_dir: Path | None = None,
    timestamp: datetime | None = None,
    refresh_ui: bool = False,
) -> tuple[Path | None, Path | None]:
    """Persist generated report JSON, UI template assets, and manifest into per-project directory.

    Contract:
    1. <project_name>_report_<ddmmyyyy_hhmmss>.json written on EVERY run with enriched metadata.
    2. report.html, style.css, main.js created ONCE if missing; refreshed if refresh_ui=True.
    3. manifest.json updated on every run, indexed newest-first.
    4. Catches OSError / PermissionError gracefully for read-only environments.
    """
    try:
        project_name = sanitize_project_name(report.repository)
        target_dir = get_project_reports_dir(project_name, base_dir=base_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        now = timestamp or datetime.now()
        timestamp_str = now.strftime("%d%m%Y_%H%M%S")
        json_filename = f"{project_name}_report_{timestamp_str}.json"
        json_path = target_dir / json_filename

        detected_types = list(report.project_types) if report.project_types else ["unknown"]
        primary_type = resolve_primary_project_type(detected_types)
        archetype = get_archetype_profile(primary_type)

        # 1. Prepare enriched report JSON
        sorted_findings = sorted(report.findings, key=_finding_sort_key)
        sorted_themes = sorted(report.themes, key=_theme_sort_key)
        summary_text = report.summary or report.executive_summary or ""

        # Pre-populate triage status from triage_state.json if available
        triage_state_path = target_dir / "triage_state.json"
        triage_map: dict[str, str] = {}
        if triage_state_path.is_file():
            try:
                triage_map = json.loads(triage_state_path.read_text(encoding="utf-8"))
            except Exception:
                triage_map = {}

        formatted_findings: list[dict[str, Any]] = []
        for f in sorted_findings:
            f_json = _format_finding_json(f)
            if triage_map:
                f_id = f_json.get("id") or (getattr(f, "id", None) or "")
                f_fp = compute_finding_fingerprint(f_json)
                saved_status = triage_map.get(f_fp) or (triage_map.get(f_id) if f_id else None)
                if saved_status and saved_status.lower() in {
                    "open",
                    "in_progress",
                    "acknowledged",
                    "false_positive",
                }:
                    norm_saved = saved_status.lower()
                    f_json["triage_status"] = norm_saved
                    if hasattr(f, "triage_status"):
                        f.triage_status = norm_saved
            formatted_findings.append(f_json)

        stats_payload = {
            "agents_executed": report.statistics.agents_executed,
            "raw_findings": report.statistics.raw_findings,
            "consolidated_findings": report.statistics.consolidated_findings,
            "themes": report.statistics.themes,
        }
        if report.statistics.total_tokens is not None:
            stats_payload["total_tokens"] = report.statistics.total_tokens
        if report.statistics.prompt_tokens is not None:
            stats_payload["prompt_tokens"] = report.statistics.prompt_tokens
        if report.statistics.completion_tokens is not None:
            stats_payload["completion_tokens"] = report.statistics.completion_tokens

        provider_val = getattr(review_config, "provider", "gemini")
        provider_str = str(getattr(provider_val, "value", provider_val))
        profile_str = getattr(review_config, "profile_str", "auto")
        model_str = getattr(review_config, "model", None)
        report_providers = list(getattr(report, "providers", None) or [])
        if not report_providers and provider_str:
            report_providers = [provider_str]
        report_models = list(getattr(report, "models", None) or [])
        if not report_models and model_str:
            report_models = [model_str]

        report_payload: dict[str, Any] = {
            "repository": report.repository,
            "project_types": detected_types,
            "detected_project_types": detected_types,
            "archetype": {
                "project_type": archetype.project_type,
                "title": archetype.title,
                "subtitle": archetype.subtitle,
                "accent_name": archetype.accent_name,
                "primary_color": archetype.primary_color,
                "primary_hover": archetype.primary_hover,
                "accent_color": archetype.accent_color,
                "bg_gradient": archetype.bg_gradient,
                "focus_categories": archetype.focus_categories,
            },
            "summary": summary_text,
            "executive_summary": report.executive_summary or summary_text,
            "themes": [t.model_dump(mode="json") for t in sorted_themes],
            "findings": formatted_findings,
            "statistics": stats_payload,
            "generated_at": now.isoformat(),
            "report_filename": json_filename,
            "profile": profile_str,
            "provider": provider_str,
            "model": model_str,
            "providers": report_providers,
            "models": report_models,
        }

        if report.duration_seconds is not None:
            report_payload["duration_seconds"] = report.duration_seconds
        if report.total_usage is not None:
            report_payload["total_usage"] = report.total_usage.model_dump(mode="json")
        if getattr(report, "synthesis_usage", None) is not None:
            report_payload["synthesis_usage"] = report.synthesis_usage.model_dump(mode="json")
        if getattr(report, "synthesis_provider", None):
            report_payload["synthesis_provider"] = report.synthesis_provider
        if getattr(report, "synthesis_model", None):
            report_payload["synthesis_model"] = report.synthesis_model
        if report.policy is not None:
            report_payload["policy"] = {
                "fail_on": report.policy.threshold.value,
                "matching_finding_ids": report.policy.matching_finding_ids,
                "passed": report.policy.passed,
            }
        if report.raw_findings:
            report_payload["raw_findings"] = [
                rf.model_dump(mode="json") for rf in report.raw_findings
            ]
        if getattr(report, "agent_executions", None):
            report_payload["agent_executions"] = [
                ae.model_dump(mode="json") for ae in report.agent_executions
            ]
        if getattr(report, "repository_overview", None) is not None:
            ov_dict = report.repository_overview.model_dump(mode="json")
            if "lockfiles" in ov_dict and isinstance(ov_dict["lockfiles"], list):
                ov_dict["lockfiles"] = list(
                    dict.fromkeys([Path(x).name for x in ov_dict["lockfiles"] if x])
                )
                if ov_dict["lockfiles"]:
                    ov_dict["has_lockfile"] = True
            report_payload["repository_overview"] = ov_dict
        if getattr(report, "hiring_signals", None) is not None:
            report_payload["hiring_signals"] = report.hiring_signals.model_dump(mode="json")
        if hasattr(report, "partial_metadata_dict"):
            report_payload.update(report.partial_metadata_dict())

        # Write current report JSON
        serialized_json = json.dumps(report_payload, indent=2) + "\n"
        json_path.write_text(serialized_json, encoding="utf-8")

        # 2. Generate report.html, main.js, style.css ONCE if not already all present
        # (or refresh if requested)
        html_path = target_dir / "report.html"
        css_path = target_dir / "style.css"
        js_path = target_dir / "main.js"

        should_refresh = refresh_ui or getattr(review_config, "refresh_ui", False)
        _ensure_project_docs_json(target_dir, refresh_ui=should_refresh)
        all_ui_exist = html_path.exists() and css_path.exists() and js_path.exists()

        if should_refresh or not all_ui_exist:
            if should_refresh or not html_path.exists():
                html_path.write_text(
                    generate_report_html(
                        project_name=project_name,
                        archetype=archetype,
                        initial_report_json=serialized_json,
                    ),
                    encoding="utf-8",
                )
            if should_refresh or not css_path.exists():
                css_path.write_text(generate_style_css(archetype), encoding="utf-8")
            if should_refresh or not js_path.exists():
                js_path.write_text(generate_main_js(), encoding="utf-8")

        # 3. Update manifest.json
        update_manifest(
            directory=target_dir,
            project_name=project_name,
            project_types=detected_types,
        )

        return target_dir, json_path

    except (OSError, PermissionError):
        # Read-only home guard: gracefully ignore errors in read-only environments
        return None, None


def persist_hiring_signals_dashboard(
    report: FinalReviewReport,
    review_config: Any,
    base_dir: Path | None = None,
    timestamp: datetime | None = None,
    refresh_ui: bool = False,
) -> tuple[Path | None, Path | None]:
    """Persist dedicated hiring-signals JSON report, UI assets, and hiring-signals_manifest.json.

    Contract:
    1. <project_name>_hiring-signals_report_<ddmmyyyy_hhmmss>.json written on EVERY run.
       If duplicate second occurs, appends sequence suffix (_2, etc.) to guarantee distinct file.
    2. hiring-signals-report.html, portfolio.css, portfolio.js created ONCE; refreshed on demand.
    3. hiring-signals_manifest.json updated on every run, indexed newest-first.
    4. Does NOT create or overwrite report.html, style.css, main.js, or manifest.json.
    5. Gracefully handles read-only filesystems returning (None, None).
    """
    try:
        project_name = sanitize_project_name(report.repository)
        target_dir = get_project_reports_dir(project_name, base_dir=base_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        now = timestamp or datetime.now()
        base_ts = now.strftime("%d%m%Y_%H%M%S")
        json_filename = f"{project_name}_hiring-signals_report_{base_ts}.json"
        json_path = target_dir / json_filename

        # If file already exists in same second, increment with sequence suffix
        seq = 1
        while json_path.exists():
            seq += 1
            json_filename = f"{project_name}_hiring-signals_report_{base_ts}_{seq}.json"
            json_path = target_dir / json_filename

        detected_types = list(report.project_types) if report.project_types else ["unknown"]
        primary_type = resolve_primary_project_type(detected_types)
        archetype = get_archetype_profile(primary_type)

        provider_val = getattr(review_config, "provider", "gemini")
        provider_str = str(getattr(provider_val, "value", provider_val))
        profile_str = getattr(review_config, "profile_str", "hiring-signals")
        model_str = getattr(review_config, "model", None)
        report_providers = list(getattr(report, "providers", None) or [])
        if not report_providers and getattr(report, "hiring_signals", None) is not None:
            for sig in report.hiring_signals.signals:
                for sp in getattr(sig, "providers", None) or []:
                    if sp and sp not in report_providers:
                        report_providers.append(sp)
        if not report_providers and provider_str:
            report_providers = [provider_str]
        report_models = list(getattr(report, "models", None) or [])
        if not report_models and getattr(report, "hiring_signals", None) is not None:
            for sig in report.hiring_signals.signals:
                for sm in getattr(sig, "models", None) or []:
                    if sm and sm not in report_models:
                        report_models.append(sm)
        if not report_models and model_str:
            report_models = [model_str]

        ph_data = (
            report.hiring_signals.model_dump(mode="json")
            if getattr(report, "hiring_signals", None) is not None
            else None
        )

        stats_payload: dict[str, Any] = {
            "agents_executed": getattr(report.statistics, "agents_executed", 1),
            "raw_findings": getattr(report.statistics, "raw_findings", 0),
            "consolidated_findings": getattr(report.statistics, "consolidated_findings", 0),
            "themes": getattr(report.statistics, "themes", 0),
        }
        if report.statistics.total_tokens is not None:
            stats_payload["total_tokens"] = report.statistics.total_tokens
        if report.statistics.prompt_tokens is not None:
            stats_payload["prompt_tokens"] = report.statistics.prompt_tokens
        if report.statistics.completion_tokens is not None:
            stats_payload["completion_tokens"] = report.statistics.completion_tokens

        report_payload: dict[str, Any] = {
            "repository": report.repository,
            "project_name": project_name,
            "project_types": detected_types,
            "detected_project_types": detected_types,
            "archetype": {
                "project_type": archetype.project_type,
                "title": archetype.title,
                "subtitle": archetype.subtitle,
                "accent_name": archetype.accent_name,
                "primary_color": archetype.primary_color,
                "primary_hover": archetype.primary_hover,
                "accent_color": archetype.accent_color,
                "bg_gradient": archetype.bg_gradient,
                "focus_categories": archetype.focus_categories,
            },
            "summary": report.summary or report.executive_summary or "",
            "executive_summary": report.executive_summary or report.summary or "",
            "hiring_signals": ph_data,
            "statistics": stats_payload,
            "generated_at": now.isoformat(),
            "report_filename": json_filename,
            "profile": profile_str,
            "provider": provider_str,
            "model": model_str,
            "providers": report_providers,
            "models": report_models,
        }

        if report.duration_seconds is not None:
            report_payload["duration_seconds"] = report.duration_seconds
        if report.total_usage is not None:
            report_payload["total_usage"] = report.total_usage.model_dump(mode="json")
        if getattr(report, "repository_overview", None) is not None:
            ov_dict = report.repository_overview.model_dump(mode="json")
            if "lockfiles" in ov_dict and isinstance(ov_dict["lockfiles"], list):
                ov_dict["lockfiles"] = list(
                    dict.fromkeys([Path(x).name for x in ov_dict["lockfiles"] if x])
                )
                if ov_dict["lockfiles"]:
                    ov_dict["has_lockfile"] = True
            report_payload["repository_overview"] = ov_dict
        if getattr(report, "hiring_signals", None) is not None:
            if report.hiring_signals.context_tokens is not None:
                report_payload["context_tokens"] = report.hiring_signals.context_tokens
            if report.hiring_signals.total_files_analyzed is not None:
                report_payload["total_files_analyzed"] = report.hiring_signals.total_files_analyzed

        serialized_json = json.dumps(report_payload, indent=2) + "\n"
        json_path.write_text(serialized_json, encoding="utf-8")

        # 2. UI Assets: hiring-signals-report.html, portfolio.css, portfolio.js
        html_path = target_dir / "hiring-signals-report.html"
        css_path = target_dir / "portfolio.css"
        js_path = target_dir / "portfolio.js"

        should_refresh = refresh_ui or getattr(review_config, "refresh_ui", False)
        _ensure_project_docs_json(target_dir, refresh_ui=should_refresh)
        all_ui_exist = html_path.exists() and css_path.exists() and js_path.exists()

        if should_refresh or not all_ui_exist:
            if should_refresh or not html_path.exists():
                html_path.write_text(
                    generate_hiring_signals_html(
                        project_name=project_name,
                        initial_report_json=serialized_json,
                    ),
                    encoding="utf-8",
                )
            if should_refresh or not css_path.exists():
                css_path.write_text(generate_portfolio_css(), encoding="utf-8")
            if should_refresh or not js_path.exists():
                js_path.write_text(generate_portfolio_js(), encoding="utf-8")

        # 3. Update hiring-signals_manifest.json
        update_hiring_signals_manifest(
            directory=target_dir,
            project_name=project_name,
            project_types=detected_types,
        )

        return target_dir, json_path

    except (OSError, PermissionError):
        return None, None
