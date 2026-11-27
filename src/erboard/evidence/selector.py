from pathlib import Path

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
from erboard.evidence.source_roles import (
    SourceRole,
    classify_source_file,
)
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.repository.secret_redactor import redact_secrets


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
    ) -> None:
        self.repository_path = repository_path.resolve()
        self.redacted_files: dict[str, int] = {}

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
    ) -> EvidenceContext:
        items: list[EvidenceItem] = []
        warnings: list[str] = []
        selected_paths: set[str] = set()
        self.redacted_files = {}

        prioritized_files = self._prioritize_files(
            intelligence,
        )

        for filename, evidence_type, reason in prioritized_files:
            if (
                self.policy.evidence_types is not None
                and evidence_type not in self.policy.evidence_types
            ):
                continue

            if filename in selected_paths:
                continue

            limit = (
                self.policy.max_items
                if self.policy.max_items is not None
                else self.policy.max_files
            )
            if len(items) >= limit:
                break

            item = self._load_file(
                filename=filename,
                evidence_type=evidence_type,
                reason=reason,
            )

            if item is None:
                warnings.append(f"Unable to load evidence file: {filename}")
                continue

            items.append(item)
            selected_paths.add(filename)

        total_characters = sum(len(item.content or "") for item in items)

        return EvidenceContext(
            repository_name=intelligence.repository_name,
            repository_path=intelligence.repository_path,
            items=items,
            total_items=len(items),
            total_characters=total_characters,
            warnings=warnings,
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

        role_reasons = {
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
            SourceRole.GENERIC: (
                "Representative source code provides implementation "
                "evidence for engineering review. A representative "
                "excerpt is included rather than the full file."
            ),
        }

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
                        role_reasons[role],
                        role_priority[role],
                    )
                )

        return selected
