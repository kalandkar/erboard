from __future__ import annotations

import logging
import os
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from erboard.evidence.budget import (
    NON_SOURCE_CHAR_SHARE,
    Candidate,
    EvidenceProfile,
    plan_selection,
)
from erboard.evidence.excerpts import (
    extract_relevant_excerpt_with_redaction,
)
from erboard.evidence.models import (
    EvidenceContext,
    EvidenceItem,
    EvidenceType,
)
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.provenance import build_evidence_id
from erboard.evidence.scoring import normalize_relevance, score_candidate
from erboard.evidence.source_roles import (
    SourceRole,
    classify_source_file,
)
from erboard.logging import get_logger, is_cli_debug_enabled, log_event
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.repository.secret_redactor import redact_secrets

_logger = get_logger(__name__)

_STRATEGY_ENV_VAR = "ERB_EVIDENCE_STRATEGY"
_VALID_STRATEGIES = frozenset({"budgeted", "legacy"})

_SOURCE_ROLE_REASONS: dict[SourceRole, str] = {
    SourceRole.ENTRYPOINT: (
        "Entry point provides evidence about application startup "
        "and top-level composition. A representative excerpt is "
        "included rather than the full file."
    ),
    SourceRole.API: (
        "API-layer source provides evidence about external "
        "interfaces and request handling. A representative excerpt "
        "is included rather than the full file."
    ),
    SourceRole.SERVICE: (
        "Service-layer source provides evidence about business "
        "logic and application orchestration. A representative "
        "excerpt is included rather than the full file."
    ),
    SourceRole.DATA: (
        "Data-layer source provides evidence about persistence "
        "and data access. A representative excerpt is included "
        "rather than the full file."
    ),
    SourceRole.WORKER: (
        "Worker or consumer source provides evidence about "
        "background and asynchronous processing. A representative "
        "excerpt is included rather than the full file."
    ),
    SourceRole.CONFIGURATION: (
        "Configuration-oriented source provides evidence about settings "
        "and runtime wiring. A representative excerpt is included rather "
        "than the full file."
    ),
    SourceRole.INFRASTRUCTURE: (
        "Infrastructure-oriented source provides evidence about deployment "
        "or runtime setup. A representative excerpt is included rather than "
        "the full file."
    ),
    SourceRole.TEST: (
        "Test-support source provides evidence about test harnesses and "
        "fixtures. A representative excerpt is included rather than the "
        "full file."
    ),
    SourceRole.GENERIC: (
        "Representative source code provides implementation "
        "evidence for engineering review. A representative "
        "excerpt is included rather than the full file."
    ),
}

_DEBUG_TYPE_LABELS: tuple[tuple[EvidenceType, str], ...] = (
    (EvidenceType.TEST, "test"),
    (EvidenceType.DOCUMENTATION, "doc"),
    (EvidenceType.CONFIGURATION, "config"),
    (EvidenceType.CI, "ci"),
    (EvidenceType.INFRASTRUCTURE, "infra"),
    (EvidenceType.DEPENDENCY, "dep"),
)


@dataclass(frozen=True, slots=True)
class _ClassificationSets:
    dependency: frozenset[str]
    infra: frozenset[str]
    scripts: frozenset[str]
    ci: frozenset[str]
    docs: frozenset[str]
    tests: frozenset[str]


def _resolve_strategy() -> str:
    raw = os.environ.get(_STRATEGY_ENV_VAR, "budgeted").strip().lower()
    if not raw:
        return "budgeted"
    if raw in _VALID_STRATEGIES:
        return raw
    log_event(
        _logger,
        logging.WARNING,
        "unknown_evidence_strategy",
        f"Unknown {_STRATEGY_ENV_VAR}={raw!r}; falling back to 'budgeted'.",
        data={"configured_strategy": raw},
    )
    return "budgeted"


def _decode_bounded_utf8(raw_bytes: bytes, *, was_truncated: bool) -> str | None:
    if b"\x00" in raw_bytes:
        return None
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        if was_truncated and exc.start >= max(0, len(raw_bytes) - 3):
            for trim in range(1, 4):
                if len(raw_bytes) <= trim:
                    break
                try:
                    return raw_bytes[:-trim].decode("utf-8")
                except UnicodeDecodeError:
                    continue
        return None


def _truncate_to_line_boundary(content: str, max_chars: int) -> tuple[str, int, bool]:
    if max_chars <= 0:
        return "", 0, True
    if len(content) <= max_chars:
        return content, len(content.splitlines()), False

    lines = content.splitlines()
    kept: list[str] = []
    used = 0
    for line in lines:
        addition = len(line) if not kept else len(line) + 1
        if used + addition > max_chars:
            break
        kept.append(line)
        used += addition

    if not kept and lines:
        kept.append(lines[0][:max_chars])

    return "\n".join(kept), len(kept), True


class EvidenceSelector:
    """Select relevant repository evidence for engineering review agents."""

    DEFAULT_MAX_FILES = 40
    DEFAULT_MAX_FILE_SIZE = 100_000
    SOURCE_ROLE_LIMITS = {
        SourceRole.ENTRYPOINT: 4,
        SourceRole.API: 5,
        SourceRole.SERVICE: 5,
        SourceRole.DATA: 5,
        SourceRole.WORKER: 5,
        SourceRole.GENERIC: 8,
    }

    def __init__(
        self,
        repository_path: Path,
        policy: EvidencePolicy | None = None,
        max_files: int | None = None,
        max_file_size: int | None = None,
        *,
        agent_name: str | None = None,
        debug: bool | None = None,
    ) -> None:
        self.repository_path = repository_path.resolve()
        self.redacted_files: dict[str, int] = {}
        self.agent_name = agent_name
        self.debug = debug

        self.policy = policy or EvidencePolicy()

        if max_files is not None:
            self.policy = self.policy.model_copy(
                update={
                    "max_files": max_files,
                },
            )

        if max_file_size is not None:
            self.policy = self.policy.model_copy(
                update={
                    "max_file_size": max_file_size,
                },
            )

    def select(
        self,
        intelligence: RepositoryIntelligence,
        *,
        agent_name: str | None = None,
        debug: bool | None = None,
    ) -> EvidenceContext:
        self.redacted_files = {}
        resolved_agent = agent_name if agent_name is not None else self.agent_name
        resolved_debug = debug if debug is not None else self.debug
        strategy = _resolve_strategy()
        profile = self.policy.resolved_profile()
        limit = (
            self.policy.max_items if self.policy.max_items is not None else self.policy.max_files
        )

        if strategy == "legacy":
            context, skipped_count = self._select_legacy(intelligence, limit)
        else:
            context, skipped_count = self._select_budgeted(
                intelligence,
                limit=limit,
                profile=profile,
            )

        self._emit_telemetry(
            context=context,
            agent_name=resolved_agent,
            profile=profile,
            strategy=strategy,
            skipped_count=skipped_count,
            debug=resolved_debug,
        )
        return context

    def _select_budgeted(
        self,
        intelligence: RepositoryIntelligence,
        *,
        limit: int,
        profile: EvidenceProfile,
    ) -> tuple[EvidenceContext, int]:
        items: list[EvidenceItem] = []
        warnings: list[str] = []
        skipped_count = 0

        sets = _ClassificationSets(
            dependency=frozenset(intelligence.dependency_manifests),
            infra=frozenset(intelligence.infrastructure_files),
            scripts=frozenset(intelligence.script_files),
            ci=frozenset(intelligence.ci_files),
            docs=frozenset(intelligence.documentation_files),
            tests=frozenset(intelligence.test_files),
        )

        candidates: list[Candidate] = []
        seen_paths: set[str] = set()
        for filename in intelligence.files:
            if filename in seen_paths:
                continue
            seen_paths.add(filename)

            classified = self._classify_file(filename, sets)
            if classified is None:
                continue
            evidence_type, reason = classified

            if not self._is_type_enabled(evidence_type):
                continue

            source_role: SourceRole | None = None
            if evidence_type == EvidenceType.SOURCE:
                source_role = classify_source_file(filename)
                if self.policy.source_roles and source_role not in self.policy.source_roles:
                    continue
                reason = _SOURCE_ROLE_REASONS.get(
                    source_role,
                    _SOURCE_ROLE_REASONS[SourceRole.GENERIC],
                )

            score = score_candidate(
                filename,
                evidence_type,
                source_role=source_role,
                allowed_source_roles=self.policy.source_roles,
                focus_terms=self.policy.focus_terms,
            )
            candidates.append(
                Candidate(
                    path=filename,
                    evidence_type=evidence_type,
                    score=score,
                    reason=reason,
                    source_role=source_role,
                )
            )

        planned = plan_selection(
            candidates,
            profile=profile,
            max_files=limit,
            reserve=max(12, limit),
        )

        total_chars = 0
        non_source_chars = 0
        cap = self.policy.max_context_chars
        non_source_cap = int(cap * NON_SOURCE_CHAR_SHARE[profile]) if cap is not None else None

        for candidate in planned:
            if len(items) >= limit:
                break

            item = self._load_file_budgeted(candidate)
            if item is None:
                warnings.append(f"Unable to load evidence file: {candidate.path}")
                skipped_count += 1
                continue

            size = len(item.content or "")
            if (
                non_source_cap is not None
                and candidate.evidence_type is not EvidenceType.SOURCE
                and non_source_chars + size > non_source_cap
            ):
                warnings.append(f"Non-source char budget reached; skipped {candidate.path}")
                skipped_count += 1
                continue

            if cap is not None and total_chars + size > cap:
                warnings.append(f"Total context char budget reached; skipped {candidate.path}")
                skipped_count += 1
                if cap - total_chars < 500:
                    break
                continue

            items.append(item)
            total_chars += size
            if candidate.evidence_type is not EvidenceType.SOURCE:
                non_source_chars += size

        return (
            EvidenceContext(
                repository_name=intelligence.repository_name,
                repository_path=intelligence.repository_path,
                items=items,
                total_items=len(items),
                total_characters=total_chars,
                warnings=warnings,
            ),
            skipped_count,
        )

    def _classify_file(
        self,
        filename: str,
        sets: _ClassificationSets,
    ) -> tuple[EvidenceType, str] | None:
        if filename in sets.dependency:
            return (
                EvidenceType.DEPENDENCY,
                (
                    "Dependency manifest used to identify "
                    "libraries, frameworks, and runtime components."
                ),
            )
        if filename in sets.infra:
            return (
                EvidenceType.INFRASTRUCTURE,
                ("Infrastructure configuration reveals deployment and runtime architecture."),
            )
        if filename in sets.ci:
            return (
                EvidenceType.CI,
                ("CI/CD configuration reveals build, test, quality, and deployment practices."),
            )
        if filename in sets.docs:
            return (
                EvidenceType.DOCUMENTATION,
                "Documentation provides architectural and operational context.",
            )
        if filename in sets.tests:
            return (
                EvidenceType.TEST,
                "Tests reveal expected behavior and testing practices.",
            )
        if filename in sets.scripts:
            return (
                EvidenceType.INFRASTRUCTURE,
                "Installer, bootstrap, or automation script",
            )
        if self._looks_like_configuration(filename):
            return (
                EvidenceType.CONFIGURATION,
                ("Configuration can reveal runtime, architecture, and operational decisions."),
            )
        if self._looks_like_source(filename):
            return (
                EvidenceType.SOURCE,
                _SOURCE_ROLE_REASONS[SourceRole.GENERIC],
            )
        return None

    def _is_type_enabled(self, evidence_type: EvidenceType) -> bool:
        if (
            self.policy.evidence_types is not None
            and evidence_type not in self.policy.evidence_types
        ):
            return False

        flag_map = {
            EvidenceType.DEPENDENCY: self.policy.include_dependencies,
            EvidenceType.INFRASTRUCTURE: self.policy.include_infrastructure,
            EvidenceType.CI: self.policy.include_ci,
            EvidenceType.DOCUMENTATION: self.policy.include_documentation,
            EvidenceType.TEST: self.policy.include_tests,
            EvidenceType.CONFIGURATION: self.policy.include_configuration,
        }
        return flag_map.get(evidence_type, True)

    def _load_file_budgeted(self, candidate: Candidate) -> EvidenceItem | None:
        path = self.repository_path / candidate.path
        filename = candidate.path
        evidence_type = candidate.evidence_type
        reason = candidate.reason

        try:
            file_size = path.stat().st_size
            if file_size <= 0:
                return None

            if file_size > self.policy.max_file_size:
                with path.open("rb") as fh:
                    raw_bytes = fh.read(self.policy.max_file_size)
                raw_text = _decode_bounded_utf8(raw_bytes, was_truncated=True)
                if raw_text is None:
                    return None
                redaction = redact_secrets(raw_text, file_path=path)
                lines = redaction.text.splitlines()
                if not lines or not redaction.text.strip():
                    return None
                excerpt_lines = lines[: self.policy.max_source_lines]
                content = "\n".join(excerpt_lines)
                line_start = 1
                line_end = len(excerpt_lines)
                is_excerpt = True
            elif evidence_type == EvidenceType.SOURCE:
                with path.open("rb") as fh:
                    sample = fh.read(min(file_size, 8192))
                if b"\x00" in sample:
                    return None
                (
                    content,
                    line_start,
                    line_end,
                    is_excerpt,
                    redaction,
                ) = extract_relevant_excerpt_with_redaction(
                    path,
                    max_lines=self.policy.max_source_lines,
                    context_lines=self.policy.source_context_lines,
                )
                if "\x00" in content or not content.strip():
                    return None
            else:
                raw_bytes = path.read_bytes()
                if b"\x00" in raw_bytes:
                    return None
                raw_content = raw_bytes.decode("utf-8")
                redaction = redact_secrets(raw_content, file_path=path)
                content = redaction.text
                if not content.strip():
                    return None
                line_start = 1
                line_end = len(content.splitlines())
                is_excerpt = False

            if (
                evidence_type is not EvidenceType.SOURCE
                and self.policy.max_non_source_chars_per_file > 0
                and len(content) > self.policy.max_non_source_chars_per_file
            ):
                content, line_end, truncated = _truncate_to_line_boundary(
                    content,
                    self.policy.max_non_source_chars_per_file,
                )
                if not content.strip():
                    return None
                is_excerpt = is_excerpt or truncated

            if redaction.redaction_count > 0:
                self.redacted_files[filename] = redaction.redaction_count

        except (OSError, UnicodeDecodeError):
            return None

        return EvidenceItem(
            evidence_id=build_evidence_id(
                source=filename,
                line_start=line_start,
                line_end=line_end,
                content=content,
            ),
            path=filename,
            evidence_type=evidence_type,
            content=content,
            line_start=line_start,
            line_end=line_end,
            is_excerpt=is_excerpt,
            relevance=normalize_relevance(candidate.score),
            reason=reason,
        )

    def _emit_telemetry(
        self,
        *,
        context: EvidenceContext,
        agent_name: str | None,
        profile: EvidenceProfile,
        strategy: str,
        skipped_count: int,
        debug: bool | None,
    ) -> None:
        counts: Counter[EvidenceType] = Counter(item.evidence_type for item in context.items)
        counts_by_type = {ev_type.value: count for ev_type, count in counts.items() if count > 0}
        selected_total = context.total_items
        source_count = counts.get(EvidenceType.SOURCE, 0)
        source_coverage_pct = round((source_count / selected_total) * 100) if selected_total else 0
        non_source_chars = sum(
            len(item.content or "")
            for item in context.items
            if item.evidence_type is not EvidenceType.SOURCE
        )

        log_event(
            _logger,
            logging.DEBUG,
            "evidence_selection_summary",
            f"Evidence selection summary for {agent_name or 'default'}: "
            f"{selected_total} items ({source_coverage_pct}% source)",
            data={
                "agent_name": agent_name,
                "profile": profile.value,
                "strategy": strategy,
                "selected_total": selected_total,
                "counts_by_type": counts_by_type,
                "source_coverage_pct": source_coverage_pct,
                "total_chars": context.total_characters,
                "non_source_chars": non_source_chars,
                "skipped_count": skipped_count,
            },
            agent=agent_name,
        )

        from erboard.progress import CLIProgressReporter

        active_reporter = CLIProgressReporter.get_active()
        cli_debug = (
            bool(debug)
            if debug is not None
            else (
                is_cli_debug_enabled()
                or (active_reporter is not None and bool(active_reporter.debug))
            )
        )
        if not cli_debug:
            return

        parts = [
            f"[debug] evidence({agent_name or 'default'}):",
            f"profile={profile.value}",
            f"total={selected_total}",
            f"source={source_count} ({source_coverage_pct}%)",
        ]
        for ev_type, label in _DEBUG_TYPE_LABELS:
            count = counts.get(ev_type, 0)
            if count > 0:
                parts.append(f"{label}={count}")
        parts.append(f"chars={context.total_characters:,}")
        summary_line = " ".join(parts)

        if active_reporter is not None and active_reporter.debug:
            active_reporter.console.print(summary_line, markup=False, highlight=False)
        else:
            sys.stderr.write(summary_line + "\n")
            sys.stderr.flush()

    def _select_legacy(
        self,
        intelligence: RepositoryIntelligence,
        limit: int,
    ) -> tuple[EvidenceContext, int]:
        items: list[EvidenceItem] = []
        warnings: list[str] = []
        selected_paths: set[str] = set()
        skipped_count = 0

        prioritized_files = self._prioritize_files(intelligence)

        for filename, evidence_type, reason in prioritized_files:
            if (
                self.policy.evidence_types is not None
                and evidence_type not in self.policy.evidence_types
            ):
                continue

            if filename in selected_paths:
                continue

            if len(items) >= limit:
                break

            item = self._load_file(
                filename=filename,
                evidence_type=evidence_type,
                reason=reason,
            )

            if item is None:
                warnings.append(f"Unable to load evidence file: {filename}")
                skipped_count += 1
                continue

            items.append(item)
            selected_paths.add(filename)

        total_characters = sum(len(item.content or "") for item in items)

        return (
            EvidenceContext(
                repository_name=intelligence.repository_name,
                repository_path=intelligence.repository_path,
                items=items,
                total_items=len(items),
                total_characters=total_characters,
                warnings=warnings,
            ),
            skipped_count,
        )

    def _prioritize_files(
        self,
        intelligence: RepositoryIntelligence,
    ) -> list[tuple[str, EvidenceType, str]]:
        candidates: list[tuple[str, EvidenceType, str, int]] = []

        documentation_set = set(intelligence.documentation_files)
        dependency_set = set(intelligence.dependency_manifests)
        infrastructure_set = set(intelligence.infrastructure_files)
        ci_set = set(intelligence.ci_files)
        test_set = set(intelligence.test_files)

        for filename in intelligence.files:
            if filename in dependency_set and self.policy.include_dependencies:
                candidates.append(
                    (
                        filename,
                        EvidenceType.DEPENDENCY,
                        (
                            "Dependency manifest used to identify "
                            "libraries, frameworks, and runtime components."
                        ),
                        100,
                    )
                )
                continue

            if filename in infrastructure_set and self.policy.include_infrastructure:
                candidates.append(
                    (
                        filename,
                        EvidenceType.INFRASTRUCTURE,
                        (
                            "Infrastructure configuration reveals "
                            "deployment and runtime architecture."
                        ),
                        95,
                    )
                )
                continue

            if filename in ci_set and self.policy.include_ci:
                candidates.append(
                    (
                        filename,
                        EvidenceType.CI,
                        (
                            "CI/CD configuration reveals build, test, "
                            "quality, and deployment practices."
                        ),
                        90,
                    )
                )
                continue

            if filename in documentation_set and self.policy.include_documentation:
                candidates.append(
                    (
                        filename,
                        EvidenceType.DOCUMENTATION,
                        ("Documentation provides architectural and operational context."),
                        85,
                    )
                )
                continue

            if filename in test_set and self.policy.include_tests:
                candidates.append(
                    (
                        filename,
                        EvidenceType.TEST,
                        ("Tests reveal expected behavior and testing practices."),
                        75,
                    )
                )
                continue

            if self._looks_like_configuration(filename) and self.policy.include_configuration:
                candidates.append(
                    (
                        filename,
                        EvidenceType.CONFIGURATION,
                        (
                            "Configuration can reveal runtime, "
                            "architecture, and operational decisions."
                        ),
                        70,
                    )
                )

        candidates.extend(
            self._select_representative_source_files(
                intelligence,
            )
        )

        candidates.sort(
            key=lambda candidate: (
                -candidate[3],
                candidate[0],
            )
        )

        return [
            (
                filename,
                evidence_type,
                reason,
            )
            for filename, evidence_type, reason, _ in candidates
        ]

    def _load_file(
        self,
        filename: str,
        evidence_type: EvidenceType,
        reason: str,
    ) -> EvidenceItem | None:
        path = self.repository_path / filename

        try:
            if path.stat().st_size > self.policy.max_file_size:
                return EvidenceItem(
                    evidence_id=build_evidence_id(
                        source=filename,
                        line_start=None,
                        line_end=None,
                        content="",
                    ),
                    path=filename,
                    evidence_type=evidence_type,
                    content=None,
                    relevance=0.5,
                    reason=(
                        f"{reason} File omitted because it exceeds "
                        f"the configured evidence size limit."
                    ),
                )

            if evidence_type == EvidenceType.SOURCE:
                (
                    content,
                    line_start,
                    line_end,
                    is_excerpt,
                    redaction,
                ) = extract_relevant_excerpt_with_redaction(
                    path,
                    max_lines=self.policy.max_source_lines,
                    context_lines=self.policy.source_context_lines,
                )
            else:
                raw_content = path.read_text(
                    encoding="utf-8",
                )
                redaction = redact_secrets(raw_content, file_path=path)
                content = redaction.text

                line_start = 1
                line_end = len(content.splitlines())
                is_excerpt = False

            if redaction.redaction_count > 0:
                self.redacted_files[filename] = redaction.redaction_count

        except (OSError, UnicodeDecodeError):
            return None

        return EvidenceItem(
            evidence_id=build_evidence_id(
                source=filename,
                line_start=line_start,
                line_end=line_end,
                content=content,
            ),
            path=filename,
            evidence_type=evidence_type,
            content=content,
            line_start=line_start,
            line_end=line_end,
            is_excerpt=is_excerpt,
            relevance=self._relevance_for_type(
                evidence_type,
            ),
            reason=reason,
        )

    @staticmethod
    def _relevance_for_type(
        evidence_type: EvidenceType,
    ) -> float:
        relevance = {
            EvidenceType.DEPENDENCY: 1.0,
            EvidenceType.INFRASTRUCTURE: 0.95,
            EvidenceType.CI: 0.9,
            EvidenceType.DOCUMENTATION: 0.85,
            EvidenceType.CONFIGURATION: 0.8,
            EvidenceType.TEST: 0.75,
            EvidenceType.SOURCE: 0.6,
            EvidenceType.GIT: 0.5,
            EvidenceType.METADATA: 0.5,
        }

        return relevance[evidence_type]

    @staticmethod
    def _looks_like_configuration(
        filename: str,
    ) -> bool:
        path = Path(filename)

        configuration_names = {
            ".env.example",
            ".editorconfig",
            "tsconfig.json",
            "vite.config.ts",
            "vite.config.js",
            "webpack.config.js",
            "webpack.config.ts",
            "eslint.config.js",
            "eslint.config.mjs",
            "ruff.toml",
            "mypy.ini",
            "pytest.ini",
            "tox.ini",
        }

        return path.name in configuration_names or path.suffix.lower() in {
            ".yaml",
            ".yml",
            ".toml",
            ".ini",
        }

    @staticmethod
    def _looks_like_source(
        filename: str,
    ) -> bool:
        return Path(filename).suffix.lower() in {
            ".py",
            ".js",
            ".jsx",
            ".ts",
            ".tsx",
            ".java",
            ".go",
            ".rs",
            ".cpp",
            ".cc",
            ".cxx",
            ".c",
            ".cs",
            ".rb",
            ".php",
            ".kt",
            ".swift",
            ".scala",
        }

    def _select_representative_source_files(
        self,
        intelligence: RepositoryIntelligence,
    ) -> list[tuple[str, EvidenceType, str, int]]:
        source_files = [
            filename for filename in intelligence.files if self._looks_like_source(filename)
        ]

        by_role: dict[
            SourceRole,
            list[str],
        ] = {role: [] for role in SourceRole}

        for filename in source_files:
            role = classify_source_file(filename)
            by_role[role].append(filename)

        selected: list[tuple[str, EvidenceType, str, int]] = []

        role_priority = {
            SourceRole.ENTRYPOINT: 65,
            SourceRole.API: 60,
            SourceRole.SERVICE: 55,
            SourceRole.DATA: 50,
            SourceRole.WORKER: 45,
            SourceRole.GENERIC: 40,
        }

        for role in (
            SourceRole.ENTRYPOINT,
            SourceRole.API,
            SourceRole.SERVICE,
            SourceRole.DATA,
            SourceRole.WORKER,
            SourceRole.GENERIC,
        ):
            if role not in self.policy.source_roles:
                continue

            files_for_role = sorted(
                by_role[role],
            )

            limit = self.SOURCE_ROLE_LIMITS[role]

            for filename in files_for_role[:limit]:
                selected.append(
                    (
                        filename,
                        EvidenceType.SOURCE,
                        _SOURCE_ROLE_REASONS[role],
                        role_priority[role],
                    )
                )

        return selected
