from pathlib import Path

DOCUMENTATION_NAMES = {
    "README",
    "README.md",
    "README.rst",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "ARCHITECTURE.md",
    "SECURITY.md",
}


def detect_documentation(files: list[str]) -> list[str]:
    documentation: list[str] = []

    for filename in files:
        basename = Path(filename).name

        if basename in DOCUMENTATION_NAMES:
            documentation.append(filename)
            continue

        if filename.startswith("docs/"):
            documentation.append(filename)

    return sorted(documentation)
