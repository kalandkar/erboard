from pathlib import Path

from erb.evidence.models import (
    EvidenceContext,
    EvidenceItem,
    EvidenceType,
)
from erb.repository.intelligence import RepositoryIntelligence


class EvidenceSelector:
    """Select relevant repository evidence for engineering review agents."""

    DEFAULT_MAX_FILES = 40
    DEFAULT_MAX_FILE_SIZE = 100_000

    def __init__(
        self,
        repository_path: Path,
        max_files: int = DEFAULT_MAX_FILES,
        max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    ) -> None:
        self.repository_path = repository_path.resolve()
        self.max_files = max_files
        self.max_file_size = max_file_size

    def select(
        self,
        intelligence: RepositoryIntelligence,
    ) -> EvidenceContext:
        items: list[EvidenceItem] = []
        warnings: list[str] = []

        prioritized_files = self._prioritize_files(
            intelligence,
        )

        for filename, evidence_type, reason in prioritized_files[: self.max_files]:
            item = self._load_file(
                filename=filename,
                evidence_type=evidence_type,
                reason=reason,
            )

            if item is None:
                warnings.append(f"Unable to load evidence file: {filename}")
                continue

            items.append(item)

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
            if filename in dependency_set:
                candidates.append(
                    (
                        filename,
                        EvidenceType.DEPENDENCY,
                        "Dependency manifest used to identify "
                        "libraries, frameworks, and runtime components.",
                        100,
                    )
                )
                continue

            if filename in infrastructure_set:
                candidates.append(
                    (
                        filename,
                        EvidenceType.INFRASTRUCTURE,
                        "Infrastructure configuration reveals deployment and runtime architecture.",
                        95,
                    )
                )
                continue

            if filename in ci_set:
                candidates.append(
                    (
                        filename,
                        EvidenceType.CI,
                        "CI/CD configuration reveals build, "
                        "test, quality, and deployment practices.",
                        90,
                    )
                )
                continue

            if filename in documentation_set:
                candidates.append(
                    (
                        filename,
                        EvidenceType.DOCUMENTATION,
                        "Documentation provides architectural and operational context.",
                        85,
                    )
                )
                continue

            if filename in test_set:
                candidates.append(
                    (
                        filename,
                        EvidenceType.TEST,
                        "Tests reveal expected behavior and testing practices.",
                        75,
                    )
                )
                continue

            if self._looks_like_configuration(filename):
                candidates.append(
                    (
                        filename,
                        EvidenceType.CONFIGURATION,
                        "Configuration can reveal runtime, "
                        "architecture, and operational decisions.",
                        70,
                    )
                )
                continue

            if self._looks_like_source(filename):
                candidates.append(
                    (
                        filename,
                        EvidenceType.SOURCE,
                        "Source code provides implementation evidence for engineering review.",
                        50,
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
            if path.stat().st_size > self.max_file_size:
                return EvidenceItem(
                    path=filename,
                    evidence_type=evidence_type,
                    content=None,
                    relevance=0.5,
                    reason=(
                        f"{reason} File omitted because it exceeds "
                        f"the configured evidence size limit."
                    ),
                )

            content = path.read_text(
                encoding="utf-8",
            )

        except (
            OSError,
            UnicodeDecodeError,
        ):
            return None

        return EvidenceItem(
            path=filename,
            evidence_type=evidence_type,
            content=content,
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
