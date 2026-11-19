from pathlib import Path

from erboard.context.agent_context import build_agent_context
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.repository.application_context import (
    ApplicationContextDetector,
    ApplicationType,
    detect_application_context,
)


def test_erb_self_classification() -> None:
    intelligence = RepositoryAnalyzer(Path(".")).analyze()
    context = intelligence.application_context

    assert ApplicationType.CLI.value in context.application_types
    assert ApplicationType.TOOLING.value in context.application_types
    assert context.signals[ApplicationType.CLI.value]
    assert context.signals[ApplicationType.TOOLING.value]


def test_cli_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "my-cli"\n\n[project.scripts]\nmy-cli = "app.cli:main"\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "src" / "app" / "cli.py").write_text(
        "import typer\napp = typer.Typer()\n@app.command()\ndef main(): pass\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert context.types == [ApplicationType.CLI.value]
    assert ApplicationType.CLI.value in context.signals
    assert len(context.signals[ApplicationType.CLI.value]) >= 1


def test_service_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"name": "my-service", "dependencies": {"express": "^4.18.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "server.ts").write_text(
        'import express from "express";\nconst app = express();\napp.listen(3000);\n',
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert ApplicationType.SERVICE.value in context.types
    assert context.signals[ApplicationType.SERVICE.value]


def test_worker_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "worker.py").write_text(
        "import queue\nq = queue.Queue()\nwhile True:\n    item = q.get()\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert context.types == [ApplicationType.WORKER.value]
    assert context.signals[ApplicationType.WORKER.value]


def test_frontend_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"name": "my-frontend", "dependencies": {"react": "^18.0.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "src" / "components").mkdir(parents=True)
    (tmp_path / "src" / "main.tsx").write_text(
        'import React from "react";\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "components" / "App.tsx").write_text(
        "export const App = () => <div>Hello</div>;\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert context.types == [ApplicationType.FRONTEND.value]
    assert context.signals[ApplicationType.FRONTEND.value]


def test_library_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "my-library"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "example").mkdir(parents=True)
    (tmp_path / "src" / "example" / "__init__.py").write_text(
        '__version__ = "0.1.0"\n',
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert context.types == [ApplicationType.LIBRARY.value]
    assert context.signals[ApplicationType.LIBRARY.value]


def test_tooling_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "my-tool"\ndescription = "A code linter and review tool"\n',
        encoding="utf-8",
    )
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "lint.py").write_text(
        "def run_lint(): pass\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert ApplicationType.TOOLING.value in context.types
    assert context.signals[ApplicationType.TOOLING.value]


def test_unknown_fixture_detection(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text(
        "# Just a document\nNo code here.\n",
        encoding="utf-8",
    )
    (tmp_path / "data.txt").write_text(
        "some arbitrary notes\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert context.types == [ApplicationType.UNKNOWN.value]
    assert ApplicationType.UNKNOWN.value in context.signals


def test_multi_characteristic_fullstack(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"name": "full-stack-app", "dependencies": {"express": "^4.18.0", "react": "^18.0.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "src" / "components").mkdir(parents=True)
    (tmp_path / "src" / "server.ts").write_text(
        'import express from "express";\nconst app = express();\napp.listen(8080);\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "main.tsx").write_text(
        'import React from "react";\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "components" / "App.tsx").write_text(
        "export const App = () => <h1>Fullstack</h1>;\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert ApplicationType.SERVICE.value in context.types
    assert ApplicationType.FRONTEND.value in context.types
    assert context.signals[ApplicationType.SERVICE.value]
    assert context.signals[ApplicationType.FRONTEND.value]


def test_negative_signals_react_dependency_without_frontend_structure(
    tmp_path: Path,
) -> None:
    (tmp_path / "package.json").write_text(
        '{"name": "backend-util", "dependencies": {"react": "^18.0.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "index.js").write_text(
        "console.log('not a frontend');\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert ApplicationType.FRONTEND.value not in context.types


def test_negative_signals_kafka_dependency_without_worker_implementation(
    tmp_path: Path,
) -> None:
    (tmp_path / "requirements.txt").write_text(
        "kafka-python==2.0.2\n",
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text(
        "print('hello world')\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    context = intelligence.application_context

    assert ApplicationType.WORKER.value not in context.types


def test_evidence_traceability(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "tool"\n\n[project.scripts]\ntool = "tool.cli:run"\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "tool").mkdir(parents=True)
    (tmp_path / "src" / "tool" / "cli.py").write_text("def run(): pass\n", encoding="utf-8")

    context = detect_application_context(
        tmp_path,
        files=["pyproject.toml", "src/tool/cli.py"],
    )

    for app_type in context.types:
        assert app_type in context.signals
        assert len(context.signals[app_type]) > 0
        for signal_desc in context.signals[app_type]:
            assert isinstance(signal_desc, str)
            assert len(signal_desc) > 0


def test_agent_context_propagation(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "erboard-like"\n\n[project.scripts]\nerboard-like = "cli:app"\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "cli.py").write_text(
        "import typer\napp = typer.Typer()\n",
        encoding="utf-8",
    )
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "audit.py").write_text("def audit(): pass\n", encoding="utf-8")

    agent_context = build_agent_context(tmp_path)

    assert "application_context" in agent_context.metadata
    app_ctx = agent_context.metadata["application_context"]
    assert isinstance(app_ctx, dict)
    assert ApplicationType.CLI.value in app_ctx["types"]
    assert ApplicationType.TOOLING.value in app_ctx["types"]
    assert app_ctx["signals"][ApplicationType.CLI.value]
    assert app_ctx["signals"][ApplicationType.TOOLING.value]


def test_application_context_detector_class_contract(tmp_path: Path) -> None:
    detector = ApplicationContextDetector()
    context = detector.detect(
        tmp_path,
        files=[],
    )
    assert context.types == [ApplicationType.UNKNOWN.value]
