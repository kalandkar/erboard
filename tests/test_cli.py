from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from erb.cli import app
from erb.llm.config import LLMConfig, LLMProviderName
from erb.llm.configuration import build_llm_config
from erb.llm.defaults import DEFAULT_MODELS

runner = CliRunner()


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
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run", return_value=[]),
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
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run", return_value=[]),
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
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run", return_value=[]),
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
    with (
        patch("erb.cli.create_llm_provider") as mock_factory,
        patch("erb.cli.AgentRunner.run", return_value=[]),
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
