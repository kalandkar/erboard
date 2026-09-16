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
    return {
        "is_git_repository": (repository_path / ".git").exists(),
        "branch": _run_git(
            repository_path,
            "branch",
            "--show-current",
        ),
        "commit": _run_git(
            repository_path,
            "rev-parse",
            "HEAD",
        ),
    }
