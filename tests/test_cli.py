from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from erb.cli import app
from erb.llm.config import LLMConfig, LLMProviderName
from erb.llm.configuration import build_llm_config
from erb.llm.defaults import DEFAULT_MODELS
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.execution import AgentExecutionStatus, ReviewExecution
from erb.review.state import ReviewState

runner = CliRunner()


def _mock_review_state(repository_path: Path) -> ReviewState:
    now = datetime.now(UTC)
    intelligence = RepositoryAnalyzer(repository_path).analyze()
    state = ReviewState(repository=intelligence)
    state.execution = ReviewExecution(
        repository_name=state.repository.repository_name,
        repository_path=str(repository_path),
        provider="gemini",
        model="gemini-3.1-flash-lite",
        started_at=now,
        completed_at=now,
        duration_ms=10.0,
        status=AgentExecutionStatus.COMPLETED,
    )
    return state


def test_hello() -> None:
    result = runner.invoke(app, ["hello"])

    assert result.exit_code == 0
    assert "Engineering Review Board is ready." in result.stdout


def test_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert "Engineering Review Board 0.1.0" in result.stdout


def test_cli_rejects_conflicting_providers(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["--gemini", "--openrouter", "review", str(tmp_path)],
    )

    assert result.exit_code != 0
    assert "Choose only one of --gemini, --openrouter, or --ollama." in result.output


def test_cli_selection_gemini(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["--gemini", "review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.provider == LLMProviderName.GEMINI


def test_cli_selection_openrouter(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["--openrouter", "review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.provider == LLMProviderName.OPENROUTER


def test_cli_selection_ollama(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["--ollama", "review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.provider == LLMProviderName.OLLAMA


def test_cli_model_override(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["--ollama", "--model", "qwen3.5:9b", "review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.provider == LLMProviderName.OLLAMA
        assert config.model == "qwen3.5:9b"


def test_cli_review_renders_report(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code == 0
        assert "Engineering Review Board" in result.stdout
        assert f"Repository: {tmp_path.name}" in result.stdout
        assert "Agents" in result.stdout
        assert "Executive Summary" in result.stdout
        assert "Review Statistics" in result.stdout


def test_cli_review_explicit_terminal_format(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "terminal"],
        )

        assert result.exit_code == 0
        assert "Engineering Review Board" in result.stdout
        assert f"Repository: {tmp_path.name}" in result.stdout
        assert "Agents" in result.stdout


def test_cli_review_explicit_text_format(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "text"],
        )

        assert result.exit_code == 0
        assert "Engineering Review Board" in result.stdout
        assert f"Repository: {tmp_path.name}" in result.stdout
        assert "Agents" in result.stdout


def test_cli_review_json_format(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "json"],
        )

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["repository"] == tmp_path.name
        assert "statistics" in payload
        assert payload["statistics"]["consolidated_findings"] == 0


def test_cli_review_json_file_output(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    output_file = tmp_path / "review.json"
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "json", "--output", str(output_file)],
        )

        assert result.exit_code == 0
        assert output_file.exists()
        payload = json.loads(output_file.read_text(encoding="utf-8"))
        assert payload["repository"] == tmp_path.name
        assert "statistics" in payload
        assert payload["statistics"]["consolidated_findings"] == 0


def test_cli_review_invalid_format(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--format", "xml"],
    )

    assert result.exit_code != 0
    assert "Invalid value for '--format'" in result.output or "xml" in result.output


def test_build_llm_config_precedence(monkeypatch) -> None:
    # 1. CLI model takes precedence over environment variable and default
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "env-model")
    config = build_llm_config(
        provider=LLMProviderName.OLLAMA,
        model="qwen3.5:9b",
    )
    assert config.model == "qwen3.5:9b"

    # 2. Environment variable takes precedence over default when CLI model is None
    config = build_llm_config(
        provider=LLMProviderName.OLLAMA,
        model=None,
    )
    assert config.model == "env-model"

    # 3. Default model is used when neither CLI nor environment is set
    monkeypatch.delenv("ERB_OLLAMA_MODEL")
    config = build_llm_config(
        provider=LLMProviderName.OLLAMA,
        model=None,
    )
    assert config.model == DEFAULT_MODELS[LLMProviderName.OLLAMA]


def test_cli_profile_quality(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "quality",
            ],
        )

        assert result.exit_code == 0


def test_cli_review_profile_quality(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--profile", "quality"],
        )

        assert result.exit_code == 0
        mock_runner_cls.assert_called_once()
        passed_agents = (
            mock_runner_cls.call_args[1].get("agents")
            if "agents" in mock_runner_cls.call_args[1]
            else mock_runner_cls.call_args[0][0]
        )
        passed_names = [a.name for a in passed_agents]
        assert passed_names == [
            "repository-analyst",
            "architecture",
            "code-quality",
            "maintainability",
            "api-design",
        ]
        assert mock_runner_cls.call_args[1].get("profile") == "quality"
        progress = mock_runner_cls.call_args[1].get("progress")
        assert progress is not None
        assert "performance" not in passed_names
        assert "scalability" not in passed_names
        assert "reliability" not in passed_names
        assert "distributed-systems" not in passed_names
        assert "event-driven-systems" not in passed_names


def test_cli_review_output_format_alias_json(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--output-format", "json"],
        )

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["repository"] == tmp_path.name


def test_cli_review_profile_full_default(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_runner_cls.assert_called_once()
        passed_agents = (
            mock_runner_cls.call_args[1].get("agents")
            if "agents" in mock_runner_cls.call_args[1]
            else mock_runner_cls.call_args[0][0]
        )
        passed_names = [a.name for a in passed_agents]
        assert len(passed_names) == 25
        assert "scalability" in passed_names
        assert "distributed-systems" in passed_names
        assert "event-driven-systems" in passed_names
        assert "code-quality" in passed_names
        assert "maintainability" in passed_names
        assert "api-design" in passed_names
        assert "architecture" in passed_names


def test_cli_review_profile_invalid(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--profile", "nonexistent"],
    )

    assert result.exit_code != 0
    assert "Invalid value for '--profile'" in result.output or "nonexistent" in result.output


def test_cli_review_cancellation_exits_nonzero(tmp_path: Path) -> None:
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", side_effect=KeyboardInterrupt),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code != 0


def test_cli_review_cancellation_json_clean_stdout(tmp_path: Path) -> None:
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", side_effect=KeyboardInterrupt),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "json"],
        )

        assert result.exit_code != 0
        assert result.stdout.strip() == ""
        assert "{" not in result.stdout


def test_cli_review_cancellation_no_output_file(tmp_path: Path) -> None:
    output_file = tmp_path / "review.json"
    with (
        patch("erb.cli.create_llm_provider"),
        patch("erb.cli.AgentRunner.run_review", side_effect=KeyboardInterrupt),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "json", "--output", str(output_file)],
        )

        assert result.exit_code != 0
        assert not output_file.exists()
