import subprocess
from pathlib import Path


def _run_git(
    repository_path: Path,
    *arguments: str,
) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repository_path), *arguments],
            capture_output=True,
            text=True,
            check=True,
        )
    except (
        subprocess.CalledProcessError,
        FileNotFoundError,
    ):
        return None

    return result.stdout.strip()


def collect_git_metadata(
    repository_path: Path,
) -> dict[str, object]:
    is_git = (repository_path / ".git").exists()
    status_output = _run_git(repository_path, "status", "--porcelain") if is_git else None
    is_dirty = bool(status_output.strip()) if status_output is not None else None
    return {
        "is_git_repository": is_git,
        "branch": (
            _run_git(
                repository_path,
                "branch",
                "--show-current",
            )
            if is_git
            else None
        ),
        "commit": (
            _run_git(
                repository_path,
                "rev-parse",
                "HEAD",
            )
            if is_git
            else None
        ),
        "is_dirty": is_dirty,
    }

