from pathlib import Path

MANIFEST_TO_PACKAGE_MANAGER: dict[str, str] = {
    "package.json": "npm",
    "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "Yarn",
    "package-lock.json": "npm",
    "bun.lock": "bun",
    "bun.lockb": "bun",
    "pyproject.toml": "uv/pip",
    "uv.lock": "uv",
    "requirements.txt": "pip",
    "poetry.lock": "Poetry",
    "Pipfile": "Pipenv",
    "Pipfile.lock": "Pipenv",
    "pom.xml": "Maven",
    "build.gradle": "Gradle",
    "build.gradle.kts": "Gradle",
    "go.mod": "Go Modules",
    "go.sum": "Go Modules",
    "Cargo.toml": "Cargo",
    "Cargo.lock": "Cargo",
    "Gemfile": "Bundler",
    "Gemfile.lock": "Bundler",
    "composer.json": "Composer",
    "composer.lock": "Composer",
}


def detect_dependency_manifests(
    files: list[str],
) -> tuple[list[str], list[str]]:
    manifests: list[str] = []
    package_managers: set[str] = set()

    for filename in files:
        basename = Path(filename).name

        package_manager = MANIFEST_TO_PACKAGE_MANAGER.get(basename)

        if package_manager:
            manifests.append(filename)
            package_managers.add(package_manager)

    return sorted(manifests), sorted(package_managers)


def deduplicate_lockfile_names(lockfiles: list[str]) -> list[str]:
    """Deduplicate lockfile names deterministically while preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for lf in lockfiles:
        name = Path(lf).name if lf else ""
        if name and name not in seen:
            seen.add(name)
            result.append(name)
    return result

