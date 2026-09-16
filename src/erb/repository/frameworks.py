import json
from pathlib import Path
from xml.etree import ElementTree

DEPENDENCY_FRAMEWORKS: dict[str, str] = {
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "express": "Express",
    "@nestjs/core": "NestJS",
    "react": "React",
    "react-dom": "React",
    "next": "Next.js",
    "vite": "Vite",
    "vue": "Vue",
    "angular": "Angular",
    "@angular/core": "Angular",
    "socket.io": "Socket.IO",
    "kafkajs": "KafkaJS",
    "ioredis": "Redis/Valkey",
    "redis": "Redis/Valkey",
}


def detect_frameworks(
    repository_path: Path,
    files: list[str],
) -> list[str]:
    frameworks: set[str] = set()

    file_set = {Path(file).name for file in files}

    _detect_marker_frameworks(
        file_set,
        frameworks,
    )

    _detect_node_frameworks(
        repository_path,
        files,
        frameworks,
    )

    _detect_python_frameworks(
        repository_path,
        files,
        frameworks,
    )

    _detect_maven_frameworks(
        repository_path,
        files,
        frameworks,
    )

    return sorted(frameworks)


def _detect_marker_frameworks(
    file_set: set[str],
    frameworks: set[str],
) -> None:
    markers = {
        "manage.py": "Django",
        "nest-cli.json": "NestJS",
        "angular.json": "Angular",
        "next.config.js": "Next.js",
        "next.config.mjs": "Next.js",
        "next.config.ts": "Next.js",
    }

    for marker, framework in markers.items():
        if marker in file_set:
            frameworks.add(framework)


def _detect_node_frameworks(
    repository_path: Path,
    files: list[str],
    frameworks: set[str],
) -> None:
    package_json_files = [file for file in files if Path(file).name == "package.json"]

    for filename in package_json_files:
        path = repository_path / filename

        try:
            package = json.loads(
                path.read_text(encoding="utf-8"),
            )
        except (
            OSError,
            json.JSONDecodeError,
        ):
            continue

        dependencies: dict[str, str] = {}

        for section in (
            "dependencies",
            "devDependencies",
            "peerDependencies",
        ):
            values = package.get(section, {})

            if isinstance(values, dict):
                dependencies.update(values)

        for dependency in dependencies:
            framework = DEPENDENCY_FRAMEWORKS.get(
                dependency.lower(),
            )

            if framework:
                frameworks.add(framework)


def _detect_python_frameworks(
    repository_path: Path,
    files: list[str],
    frameworks: set[str],
) -> None:
    python_manifests = [
        file
        for file in files
        if Path(file).name
        in {
            "requirements.txt",
            "pyproject.toml",
        }
    ]

    for filename in python_manifests:
        path = repository_path / filename

        try:
            content = path.read_text(
                encoding="utf-8",
            ).lower()
        except OSError:
            continue

        for dependency, framework in DEPENDENCY_FRAMEWORKS.items():
            if dependency in content:
                frameworks.add(framework)


def _detect_maven_frameworks(
    repository_path: Path,
    files: list[str],
    frameworks: set[str],
) -> None:
    pom_files = [file for file in files if Path(file).name == "pom.xml"]

    for filename in pom_files:
        path = repository_path / filename

        try:
            root = ElementTree.fromstring(
                path.read_text(encoding="utf-8"),
            )
        except (
            OSError,
            ElementTree.ParseError,
        ):
            continue

        for element in root.iter():
            if not element.text:
                continue

            text = element.text.lower()

            if "spring-boot" in text:
                frameworks.add("Spring Boot")

            if "kafka" in text:
                frameworks.add("Apache Kafka")

            if "postgresql" in text:
                frameworks.add("PostgreSQL")

            if "mongodb" in text:
                frameworks.add("MongoDB")
