from pathlib import Path

FRAMEWORK_MARKERS: dict[str, set[str]] = {
    "FastAPI": {"requirements.txt", "pyproject.toml"},
    "Django": {"manage.py"},
    "Flask": {"requirements.txt", "pyproject.toml"},
    "Spring Boot": {"pom.xml", "build.gradle", "build.gradle.kts"},
    "Express": {"package.json"},
    "NestJS": {"nest-cli.json"},
    "React": {"package.json"},
    "Next.js": {"next.config.js", "next.config.mjs", "next.config.ts"},
    "Vite": {"vite.config.js", "vite.config.ts"},
    "Angular": {"angular.json"},
    "Vue": {"vue.config.js", "vite.config.js"},
    "Gradle": {"build.gradle", "build.gradle.kts"},
    "Maven": {"pom.xml"},
}


def detect_frameworks(files: list[str]) -> list[str]:
    file_set = {Path(file).name for file in files}

    frameworks: set[str] = set()

    for framework, markers in FRAMEWORK_MARKERS.items():
        if file_set.intersection(markers):
            frameworks.add(framework)

    return sorted(frameworks)
