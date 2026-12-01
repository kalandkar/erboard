from __future__ import annotations

from pathlib import Path

DOC_SUFFIXES: frozenset[str] = frozenset({".md", ".mdx", ".rst", ".adoc"})
DOC_DIR_SUFFIXES: frozenset[str] = DOC_SUFFIXES | {".txt"}
DOC_DIRS: frozenset[str] = frozenset({"docs", "doc", "documentation"})

DOCUMENTATION_NAMES: frozenset[str] = frozenset(
    {
        "README",
        "LICENSE",
        "NOTICE",
        "CODEOWNERS",
        "CHANGELOG",
        "CONTRIBUTING",
        "HACKING",
        "SECURITY",
    }
)

_NAMED_DOC_SUFFIXES: frozenset[str] = frozenset({"", ".md", ".mdx", ".rst", ".adoc", ".txt"})


def detect_documentation(files: list[str]) -> list[str]:
    """Detect repository documentation files across root, doc directories, and .github."""
    documentation: list[str] = []

    for filename in files:
        path = Path(filename)
        parts = path.parts
        if not parts:
            continue

        suffix = path.suffix.lower()
        name_upper = path.name.upper()
        stem_upper = path.stem.upper()

        if (
            path.name in DOCUMENTATION_NAMES
            or (name_upper.startswith("README") and suffix in _NAMED_DOC_SUFFIXES)
            or (stem_upper in DOCUMENTATION_NAMES and suffix in _NAMED_DOC_SUFFIXES)
        ):
            documentation.append(filename)
            continue

        if len(parts) == 1 and suffix in DOC_SUFFIXES:
            documentation.append(filename)
            continue

        if any(part.lower() in DOC_DIRS for part in parts[:-1]) and suffix in DOC_DIR_SUFFIXES:
            documentation.append(filename)
            continue

        if parts[0] == ".github" and suffix == ".md":
            documentation.append(filename)

    return sorted(documentation)
