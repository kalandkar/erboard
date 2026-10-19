import json
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class ApplicationType(StrEnum):
    CLI = "cli"
    SERVICE = "service"
    WORKER = "worker"
    LIBRARY = "library"
    FRONTEND = "frontend"
    TOOLING = "tooling"
    UNKNOWN = "unknown"


class ApplicationContext(BaseModel):
    types: list[str] = Field(default_factory=list)
    signals: dict[str, list[str]] = Field(default_factory=dict)

    def __init__(
        self,
        types: list[str] | None = None,
        application_types: list[str] | None = None,
        signals: dict[str, list[str]] | None = None,
        **data: Any,
    ) -> None:
        resolved_types = types if types is not None else (application_types or [])
        super().__init__(
            types=resolved_types,
            signals=signals or {},
            **data,
        )

    @property
    def application_types(self) -> list[str]:
        return self.types

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        data = super().model_dump(*args, **kwargs)
        data["application_types"] = list(self.types)
        return data


def _read_file_safe(path: Path, max_bytes: int = 65536) -> str:
    try:
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="replace")[:max_bytes]
    except OSError:
        return ""


def _detect_cli(
    repository_path: Path,
    files: list[str],
    signals: dict[str, list[str]],
) -> bool:
    detected = False
    file_set = set(files)

    if "pyproject.toml" in file_set:
        content = _read_file_safe(repository_path / "pyproject.toml")
        if (
            "[project.scripts]" in content
            or "[project.gui-scripts]" in content
            or "[tool.poetry.scripts]" in content
        ):
            signals.setdefault(ApplicationType.CLI.value, []).append(
                "pyproject.toml: [project.scripts]"
            )
            detected = True

    if "setup.py" in file_set or "setup.cfg" in file_set:
        for setup_file in ("setup.py", "setup.cfg"):
            if setup_file in file_set:
                content = _read_file_safe(repository_path / setup_file)
                if "console_scripts" in content or "entry_points" in content:
                    signals.setdefault(ApplicationType.CLI.value, []).append(
                        f"{setup_file}: console_scripts entrypoint"
                    )
                    detected = True

    for file in files:
        if Path(file).name == "package.json":
            content = _read_file_safe(repository_path / file)
            try:
                data = json.loads(content)
                if isinstance(data, dict) and data.get("bin"):
                    signals.setdefault(ApplicationType.CLI.value, []).append(
                        f"{file}: bin entrypoint"
                    )
                    detected = True
            except json.JSONDecodeError:
                pass

    cli_files = [
        f
        for f in files
        if (
            f.endswith("/cli.py")
            or f == "cli.py"
            or f.endswith("/cli.ts")
            or f == "cli.ts"
            or f.endswith("/cli.js")
            or f == "cli.js"
            or (f.startswith("cmd/") and f.endswith("/main.go"))
            or (f.startswith("bin/") and not f.endswith((".md", ".txt")))
        )
    ]
    for cli_file in cli_files:
        signals.setdefault(ApplicationType.CLI.value, []).append(f"{cli_file}: CLI entrypoint")
        detected = True

    for f in files:
        if f.endswith((".py", ".ts", ".js")) and ("cli" in f.lower() or "main" in f.lower()):
            content = _read_file_safe(repository_path / f, max_bytes=8192)
            if any(
                term in content
                for term in (
                    "typer.Typer",
                    "@click.command",
                    "argparse.ArgumentParser",
                    "Commander",
                )
            ):
                sig = f"{f}: CLI command interface"
                if sig not in signals.get(ApplicationType.CLI.value, []):
                    signals.setdefault(ApplicationType.CLI.value, []).append(sig)
                    detected = True

    return detected


def _detect_tooling(
    repository_path: Path,
    files: list[str],
    signals: dict[str, list[str]],
) -> bool:
    detected = False

    eval_files = [f for f in files if f.startswith("evals/")]
    if eval_files:
        signals.setdefault(ApplicationType.TOOLING.value, []).append("evals: evaluation harness")
        detected = True

    file_set = set(files)
    if "pyproject.toml" in file_set:
        content = _read_file_safe(repository_path / "pyproject.toml")
        tooling_terms = ("review", "linter", "analyz", "tooling", "formatter", "codegen", "audit")
        for line in content.splitlines():
            line_lower = line.lower()
            if line_lower.startswith(("description", "name")):
                if any(term in line_lower for term in tooling_terms):
                    signals.setdefault(ApplicationType.TOOLING.value, []).append(
                        f"pyproject.toml: developer tooling metadata ({line.strip()})"
                    )
                    detected = True
                    break

    tooling_files = [
        f
        for f in files
        if (
            f.endswith((".py", ".ts", ".js", ".sh"))
            and any(
                part in Path(f).parts
                for part in ("tools", "tooling", "linter", "linters", "analyzers")
            )
            or Path(f).name in ("tool.py", "analyze.py", "lint.py", "audit.py", "codegen.py")
        )
    ]
    for tf in tooling_files[:3]:
        signals.setdefault(ApplicationType.TOOLING.value, []).append(
            f"{tf}: developer tool entrypoint"
        )
        detected = True

    review_files = [
        f
        for f in files
        if f.endswith(".py")
        and any(keyword in f for keyword in ("analyzer", "scanner", "review"))
        and not f.startswith("tests/")
    ]
    if review_files:
        for rf in review_files[:2]:
            sig = f"{rf}: repository analysis and review tooling"
            if sig not in signals.get(ApplicationType.TOOLING.value, []):
                signals.setdefault(ApplicationType.TOOLING.value, []).append(sig)
                detected = True

    return detected


def _detect_service(
    repository_path: Path,
    files: list[str],
    frameworks: list[str],
    signals: dict[str, list[str]],
) -> bool:
    detected = False

    server_patterns = (
        "app.listen(",
        "server.listen(",
        "createServer(",
        "FastAPI(",
        "Flask(__name__)",
        "uvicorn.run(",
        "SpringApplication.run",
        "@app.get(",
        "@app.post(",
        "@app.route(",
        "@router.get(",
        "@router.post(",
        "router.get(",
        "router.post(",
    )

    candidate_files = [
        f
        for f in files
        if f.endswith((".py", ".ts", ".js", ".java", ".go"))
        and not f.startswith("tests/")
        and not f.endswith("application_context.py")
        and (
            Path(f).stem.lower()
            in (
                "server",
                "app",
                "main",
                "router",
                "routes",
                "api",
                "controller",
                "service",
            )
            or any(part in Path(f).parts for part in ("routes", "controllers", "api", "handlers"))
        )
    ]

    for cf in candidate_files:
        content = _read_file_safe(repository_path / cf, max_bytes=16384)
        for pattern in server_patterns:
            if pattern in content:
                signals.setdefault(ApplicationType.SERVICE.value, []).append(
                    f"{cf}: server startup / HTTP routing ({pattern})"
                )
                detected = True
                break

    service_frameworks = {"FastAPI", "Flask", "Django", "Express", "NestJS", "Spring Boot"}
    matching_frameworks = [fw for fw in frameworks if fw in service_frameworks]
    if matching_frameworks and not detected:
        server_files = [
            f for f in candidate_files if Path(f).stem.lower() in ("server", "main", "app")
        ]
        if server_files:
            signals.setdefault(ApplicationType.SERVICE.value, []).append(
                f"{server_files[0]}: service framework ({matching_frameworks[0]}) entrypoint"
            )
            detected = True

    return detected


def _detect_worker(
    repository_path: Path,
    files: list[str],
    signals: dict[str, list[str]],
) -> bool:
    detected = False

    worker_patterns = (
        "@celery.task",
        "@app.task",
        "Celery(",
        "Worker(",
        "consume(",
        "channel.basic_consume",
        "KafkaConsumer(",
        "Consumer(",
        "queue.get",
        "Queue(",
        "while True:",
    )

    candidate_files = [
        f
        for f in files
        if f.endswith((".py", ".ts", ".js", ".go", ".java"))
        and not f.startswith("tests/")
        and not f.endswith("application_context.py")
        and (
            Path(f).stem.lower()
            in (
                "worker",
                "consumer",
                "tasks",
                "celery",
                "jobs",
                "queue",
            )
            or any(part in Path(f).parts for part in ("workers", "consumers", "tasks", "jobs"))
        )
    ]

    for cf in candidate_files:
        content = _read_file_safe(repository_path / cf, max_bytes=16384)
        for pattern in worker_patterns:
            if pattern in content:
                signals.setdefault(ApplicationType.WORKER.value, []).append(
                    f"{cf}: background worker / consumer ({pattern})"
                )
                detected = True
                break

    for f in ("Procfile", "docker-compose.yml", "docker-compose.yaml"):
        if f in files:
            content = _read_file_safe(repository_path / f, max_bytes=8192)
            if "worker:" in content:
                signals.setdefault(ApplicationType.WORKER.value, []).append(
                    f"{f}: worker process definition"
                )
                detected = True

    return detected


def _detect_frontend(
    repository_path: Path,
    files: list[str],
    signals: dict[str, list[str]],
) -> bool:
    detected = False

    ui_files = [
        f
        for f in files
        if f.endswith((".tsx", ".jsx", ".vue", ".svelte")) and not f.startswith("tests/")
    ]
    if ui_files:
        for uf in ui_files[:3]:
            signals.setdefault(ApplicationType.FRONTEND.value, []).append(
                f"{uf}: browser UI component / entrypoint"
            )
        detected = True

    frontend_dirs = ("components", "views", "pages")
    for f in files:
        if not f.startswith("tests/"):
            parts = Path(f).parts
            if any(d in parts for d in frontend_dirs) and f.endswith(
                (".ts", ".js", ".css", ".html")
            ):
                signals.setdefault(ApplicationType.FRONTEND.value, []).append(
                    f"{f}: frontend component directory"
                )
                detected = True
                break

    if any(f in ("public/index.html", "index.html") for f in files):
        if any(f.endswith((".ts", ".tsx", ".js", ".jsx", ".vue")) for f in files):
            signals.setdefault(ApplicationType.FRONTEND.value, []).append(
                "index.html: frontend entrypoint"
            )
            detected = True

    for file in files:
        if Path(file).name == "package.json":
            content = _read_file_safe(repository_path / file)
            try:
                data = json.loads(content)
                if isinstance(data, dict):
                    scripts = data.get("scripts", {})
                    if isinstance(scripts, dict):
                        for script_val in scripts.values():
                            if isinstance(script_val, str) and any(
                                builder in script_val
                                for builder in (
                                    "vite build",
                                    "next build",
                                    "vue-cli-service",
                                    "react-scripts build",
                                    "ng build",
                                )
                            ):
                                signals.setdefault(ApplicationType.FRONTEND.value, []).append(
                                    f"{file}: frontend build script"
                                )
                                detected = True
                                break
            except json.JSONDecodeError:
                pass

    return detected


def _detect_library(
    repository_path: Path,
    files: list[str],
    detected_types: set[str],
    signals: dict[str, list[str]],
) -> bool:
    if any(
        t in detected_types
        for t in (
            ApplicationType.SERVICE.value,
            ApplicationType.WORKER.value,
            ApplicationType.FRONTEND.value,
            ApplicationType.CLI.value,
        )
    ):
        return False

    detected = False
    file_set = set(files)

    if "pyproject.toml" in file_set:
        content = _read_file_safe(repository_path / "pyproject.toml")
        if (
            "[project]" in content or "[build-system]" in content or "[tool.poetry]" in content
        ) and ("[project.scripts]" not in content and "[tool.poetry.scripts]" not in content):
            pkg_inits = [
                f for f in files if f.endswith("/__init__.py") and not f.startswith("tests/")
            ]
            if pkg_inits:
                signals.setdefault(ApplicationType.LIBRARY.value, []).append(
                    "pyproject.toml: package manifest without application entrypoints"
                )
                signals.setdefault(ApplicationType.LIBRARY.value, []).append(
                    f"{pkg_inits[0]}: library package root"
                )
                detected = True

    if not detected and ("setup.py" in file_set or "setup.cfg" in file_set):
        content = _read_file_safe(
            repository_path / ("setup.py" if "setup.py" in file_set else "setup.cfg")
        )
        if "console_scripts" not in content:
            pkg_inits = [
                f for f in files if f.endswith("/__init__.py") and not f.startswith("tests/")
            ]
            if pkg_inits:
                signals.setdefault(ApplicationType.LIBRARY.value, []).append(
                    "setup: package manifest without CLI entrypoint"
                )
                signals.setdefault(ApplicationType.LIBRARY.value, []).append(
                    f"{pkg_inits[0]}: library package root"
                )
                detected = True

    if not detected:
        for file in files:
            if Path(file).name == "package.json":
                content = _read_file_safe(repository_path / file)
                try:
                    data = json.loads(content)
                    if isinstance(data, dict):
                        has_entry = data.get("main") or data.get("exports") or data.get("types")
                        if has_entry and not data.get("bin"):
                            signals.setdefault(ApplicationType.LIBRARY.value, []).append(
                                f"{file}: library package manifest (main/exports)"
                            )
                            detected = True
                            break
                except json.JSONDecodeError:
                    pass

    return detected


def detect_application_context(
    repository_path: Path,
    files: list[str],
    frameworks: list[str] | None = None,
    dependency_manifests: list[str] | None = None,
) -> ApplicationContext:
    detected_types: set[str] = set()
    signals: dict[str, list[str]] = {}
    known_frameworks = frameworks or []

    if _detect_cli(repository_path, files, signals):
        detected_types.add(ApplicationType.CLI.value)

    if _detect_tooling(repository_path, files, signals):
        detected_types.add(ApplicationType.TOOLING.value)

    if _detect_service(repository_path, files, known_frameworks, signals):
        detected_types.add(ApplicationType.SERVICE.value)

    if _detect_worker(repository_path, files, signals):
        detected_types.add(ApplicationType.WORKER.value)

    if _detect_frontend(repository_path, files, signals):
        detected_types.add(ApplicationType.FRONTEND.value)

    if _detect_library(repository_path, files, detected_types, signals):
        detected_types.add(ApplicationType.LIBRARY.value)

    if not detected_types:
        return ApplicationContext(
            types=[ApplicationType.UNKNOWN.value],
            signals={
                ApplicationType.UNKNOWN.value: [
                    "insufficient evidence to determine application type"
                ]
            },
        )

    final_types = sorted(detected_types)
    filtered_signals = {t: signals[t] for t in final_types if t in signals}

    return ApplicationContext(
        types=final_types,
        signals=filtered_signals,
    )


class ApplicationContextDetector:
    def detect(
        self,
        repository_path: Path,
        files: list[str],
        frameworks: list[str] | None = None,
        dependency_manifests: list[str] | None = None,
    ) -> ApplicationContext:
        return detect_application_context(
            repository_path=repository_path,
            files=files,
            frameworks=frameworks,
            dependency_manifests=dependency_manifests,
        )
