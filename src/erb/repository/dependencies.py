from pathlib import Path

MANIFEST_TO_PACKAGE_MANAGER: dict[str, str] = {
    "package.json": "npm",
    "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "Yarn",
    "package-lock.json": "npm",
    "pyproject.toml": "uv/pip",
    "requirements.txt": "pip",
    "poetry.lock": "Poetry",
    "Pipfile": "Pipenv",
    "Pipfile.lock": "Pipenv",
    "pom.xml": "Maven",
    "build.gradle": "Gradle",
    "build.gradle.kts": "Gradle",
    "go.mod": "Go Modules",
    "Cargo.toml": "Cargo",
    "Gemfile": "Bundler",
    "composer.json": "Composer",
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
