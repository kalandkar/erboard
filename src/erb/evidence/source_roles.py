from enum import StrEnum
from pathlib import Path


class SourceRole(StrEnum):
    ENTRYPOINT = "entrypoint"
    API = "api"
    SERVICE = "service"
    DATA = "data"
    WORKER = "worker"
    CONFIGURATION = "configuration"
    INFRASTRUCTURE = "infrastructure"
    TEST = "test"
    GENERIC = "generic"


ENTRYPOINT_NAMES = {
    "main.py",
    "app.py",
    "server.py",
    "index.js",
    "index.ts",
    "main.ts",
    "main.tsx",
    "server.ts",
    "server.js",
    "application.py",
    "application.ts",
    "application.js",
}

API_DIRECTORY_NAMES = {
    "api",
    "apis",
    "routes",
    "route",
    "controllers",
    "controller",
    "handlers",
    "handler",
    "endpoints",
}

SERVICE_DIRECTORY_NAMES = {
    "services",
    "service",
    "usecases",
    "use_cases",
    "domain",
}

DATA_DIRECTORY_NAMES = {
    "repositories",
    "repository",
    "models",
    "model",
    "entities",
    "entity",
    "dao",
    "database",
    "db",
    "persistence",
}

WORKER_DIRECTORY_NAMES = {
    "workers",
    "worker",
    "consumers",
    "consumer",
    "jobs",
    "job",
    "tasks",
    "task",
    "processors",
    "processor",
}


def classify_source_file(
    filename: str,
) -> SourceRole:
    path = Path(filename)

    if path.name in ENTRYPOINT_NAMES:
        return SourceRole.ENTRYPOINT

    parts_to_check = {part.lower() for part in path.parts[:-1]}
    parts_to_check.add(path.stem.lower())

    if parts_to_check & API_DIRECTORY_NAMES:
        return SourceRole.API

    if parts_to_check & SERVICE_DIRECTORY_NAMES:
        return SourceRole.SERVICE

    if parts_to_check & DATA_DIRECTORY_NAMES:
        return SourceRole.DATA

    if parts_to_check & WORKER_DIRECTORY_NAMES:
        return SourceRole.WORKER

    return SourceRole.GENERIC
