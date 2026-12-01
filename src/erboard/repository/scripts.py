from __future__ import annotations

from pathlib import Path

SCRIPT_SUFFIXES: frozenset[str] = frozenset({".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd"})


def detect_scripts(files: list[str]) -> list[str]:
    """Detect installer, bootstrap, and automation script files."""
    return sorted(
        filename for filename in files if Path(filename).suffix.lower() in SCRIPT_SUFFIXES
    )
