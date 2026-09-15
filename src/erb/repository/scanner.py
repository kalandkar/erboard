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


class RepositoryScanner:
    def __init__(
        self,
        repository_path: Path,
        ignored_directories: set[str] | None = None,
    ) -> None:
        self.repository_path = repository_path.resolve()
        self.ignored_directories = ignored_directories or DEFAULT_IGNORED_DIRECTORIES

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

            files.append(path)

        return sorted(files)

    def relative_files(self) -> list[str]:
        return [str(path.relative_to(self.repository_path)) for path in self.scan_files()]
