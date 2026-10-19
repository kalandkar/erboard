import fnmatch
from pathlib import Path

DEFAULT_IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".idea",
    ".vscode",
}

DEFAULT_IGNORED_PATH_PATTERNS = {
    "evals/fixtures/**",
    "evals/results/**",
}


class RepositoryScanner:
    def __init__(
        self,
        repository_path: Path,
        ignored_directories: set[str] | None = None,
        ignored_path_patterns: set[str] | None = None,
    ) -> None:
        self.repository_path = repository_path.resolve()
        if ignored_directories is None:
            self.ignored_directories = DEFAULT_IGNORED_DIRECTORIES
        else:
            self.ignored_directories = ignored_directories

        if ignored_path_patterns is None:
            self.ignored_path_patterns = DEFAULT_IGNORED_PATH_PATTERNS
        else:
            self.ignored_path_patterns = ignored_path_patterns

    @staticmethod
    def _matches_path_pattern(path_posix: str, pattern: str) -> bool:
        normalized_pattern = pattern.replace("\\", "/").lstrip("/")
        if normalized_pattern.endswith("/**"):
            prefix = normalized_pattern[:-3].rstrip("/")
            return path_posix == prefix or path_posix.startswith(f"{prefix}/")
        return fnmatch.fnmatchcase(path_posix, normalized_pattern)

    def scan_files(self) -> list[Path]:
        if not self.repository_path.exists():
            raise FileNotFoundError(self.repository_path)

        if not self.repository_path.is_dir():
            raise NotADirectoryError(self.repository_path)

        files: list[Path] = []

        for path in self.repository_path.rglob("*"):
            if not path.is_file():
                continue

            relative_path = path.relative_to(self.repository_path)

            if any(part in self.ignored_directories for part in relative_path.parts):
                continue

            relative_posix = relative_path.as_posix()
            if any(
                self._matches_path_pattern(relative_posix, pattern)
                for pattern in self.ignored_path_patterns
            ):
                continue

            files.append(path)

        return sorted(files)

    def relative_files(self) -> list[str]:
        return [path.relative_to(self.repository_path).as_posix() for path in self.scan_files()]
