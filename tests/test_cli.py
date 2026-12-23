from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

import erboard
from erboard.cli import app
from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.llm.config import LLMConfig, LLMProviderName
from erboard.llm.configuration import build_llm_config
from erboard.llm.defaults import DEFAULT_MODELS
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.execution import AgentExecutionStatus, ReviewExecution
from erboard.review.state import ReviewState
from erboard.synthesis.models import ReviewSynthesis, SynthesizedFinding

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


def _mock_review_state_with_findings(
    repository_path: Path,
    findings: list[SynthesizedFinding],
) -> ReviewState:
    state = _mock_review_state(repository_path)
    state.synthesis = ReviewSynthesis(
        findings=findings,
        themes=[],
        executive_summary="Review completed with findings",
    )
    return state


_ERB_ENV_KEYS = (
    "ERB_LLM_PROVIDER",
    "ERB_LLM_MODEL",
    "ERB_GEMINI_API_KEY",
    "ERB_GEMINI_MODEL",
    "ERB_VERTEX_PROJECT",
    "ERB_VERTEX_LOCATION",
    "ERB_VERTEX_API_KEY",
    "ERB_VERTEX_MODEL",
    "ERB_OPENROUTER_API_KEY",
    "ERB_OPENROUTER_MODEL",
    "ERB_OPENROUTER_ZDR",
    "ERB_OLLAMA_MODEL",
    "ERB_OLLAMA_BASE_URL",
    "GOOGLE_CLOUD_PROJECT",
    "GOOGLE_CLOUD_LOCATION",
)


def _clear_erb_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _ERB_ENV_KEYS:
        # Ensure monkeypatch tracks the original state even when load_layered_env() sets keys later
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key, raising=False)


_UNIFIED_TAGLINE = (
    "Multi-agent AI engineering review & hiring-signals assessment CLI for software repositories."
)


def test_hello_command_removed() -> None:
    result = runner.invoke(app, ["hello"])

    assert result.exit_code == 2
    assert "No such command" in result.output


def test_cli_doctor_unconfigured_exits_1(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.check_adc_available", lambda: False)
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.get_gcloud_project_hint", lambda: None)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "ERBoard v" in result.stdout
    assert "Doctor" in result.stdout
    assert "erboard setup" in result.stdout


def test_cli_doctor_configured_gemini_never_leaks_api_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.check_adc_available", lambda: False)
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.get_gcloud_project_hint", lambda: None)

    secret = "super-secret-gemini-api-key-98765"
    env_file = tmp_path / ".erboard" / ".env"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(
        f"ERB_GEMINI_API_KEY={secret}\nERB_LLM_MODEL=gemini-custom-test\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "gemini-custom-test" in result.stdout
    assert "…8765" in result.stdout
    assert secret not in result.output
    assert "super-secret-gemini-api-key" not in result.output

    json_result = runner.invoke(app, ["doctor", "--json"])
    assert json_result.exit_code == 0
    assert secret not in json_result.stdout
    assert "super-secret-gemini-api-key" not in json_result.stdout
    payload = json.loads(json_result.stdout)
    assert payload["ok"] is True
    assert payload["active_provider"] == "gemini"
    assert payload["active_model"] == "gemini-custom-test"


def test_cli_doctor_configured_openrouter_vertex_ollama_and_format_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.check_adc_available", lambda: False)
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.get_gcloud_project_hint", lambda: None)

    or_secret = "sk-or-v1-secret-openrouter-token-4321"
    vertex_secret = "AQ.vertex-express-secret-token-7788"
    monkeypatch.setenv("ERB_OPENROUTER_API_KEY", or_secret)
    monkeypatch.setenv("ERB_VERTEX_API_KEY", vertex_secret)

    # OpenRouter via root --format json
    res_or = runner.invoke(app, ["--format", "json", "doctor", "--openrouter"])
    assert res_or.exit_code == 0
    assert or_secret not in res_or.stdout
    assert "secret-openrouter-token" not in res_or.stdout
    or_data = json.loads(res_or.stdout)
    assert or_data["active_provider"] == "openrouter"
    assert or_data["ok"] is True
    for key_field in (
        "erboard_version",
        "platform",
        "python_version",
        "checks",
        "passed",
        "warnings",
        "failed",
        "info",
    ):
        assert key_field in or_data

    # Vertex AI Express Key
    res_vx = runner.invoke(app, ["doctor", "--vertex-ai", "--json"])
    assert res_vx.exit_code == 0
    assert vertex_secret not in res_vx.stdout
    assert "vertex-express-secret-token" not in res_vx.stdout
    vx_data = json.loads(res_vx.stdout)
    assert vx_data["active_provider"] == "vertex-ai"
    assert vx_data["ok"] is True

    # Ollama
    res_ol = runner.invoke(app, ["doctor", "--ollama", "--json"])
    assert res_ol.exit_code == 0
    ol_data = json.loads(res_ol.stdout)
    assert ol_data["active_provider"] == "ollama"
    assert ol_data["ok"] is True


def test_cli_doctor_invalid_flags_and_zdr_exit_codes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.check_adc_available", lambda: False)
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.get_gcloud_project_hint", lambda: None)

    conflict = runner.invoke(app, ["doctor", "--gemini", "--openrouter"])
    assert conflict.exit_code == 2

    zdr_ollama = runner.invoke(app, ["doctor", "--ollama", "--zdr"])
    assert zdr_ollama.exit_code == 2

    zdr_root_gemini = runner.invoke(app, ["--gemini", "doctor", "--zdr"])
    assert zdr_root_gemini.exit_code == 2

    monkeypatch.setenv("ERB_OPENROUTER_API_KEY", "sk-or-v1-test-key-9999")
    zdr_free = runner.invoke(
        app,
        ["doctor", "--openrouter", "--zdr", "--model", "google/gemini-2.0-flash-exp:free"],
    )
    assert zdr_free.exit_code == 1
    assert "ZDR" in zdr_free.stdout


def test_cli_bare_invocation_shows_intro_and_help() -> None:
    wide_runner = CliRunner(env={"COLUMNS": "140"})
    result = wide_runner.invoke(app, [])
    help_result = wide_runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert result.output == help_result.output
    assert "Missing command." not in result.output
    assert "ERBoard (Engineering Review Board)" in result.stdout
    assert _UNIFIED_TAGLINE in result.stdout
    assert "Defect Review" in result.stdout
    assert "Hiring Signals" in result.stdout
    assert "Interactive Dashboards" in result.stdout
    assert "erboard dashboard [repo]" in result.stdout
    assert "Quick Start:" in result.stdout
    assert "erboard setup" in result.stdout
    assert "erboard review ." in result.stdout
    assert "erboard review . --hiring-signals" in result.stdout
    assert "erboard dashboard ." in result.stdout
    for cmd_name in ("review", "dashboard", "setup", "doctor", "version"):
        assert cmd_name in result.stdout
    assert "hello" not in result.stdout


def test_cli_root_help_displays_intro_and_quick_start() -> None:
    wide_runner = CliRunner(env={"COLUMNS": "140"})
    result = wide_runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "ERBoard (Engineering Review Board)" in result.stdout
    assert _UNIFIED_TAGLINE in result.stdout
    assert "erboard dashboard [repo]" in result.stdout
    assert "Quick Start:" in result.stdout
    assert "erboard setup" in result.stdout
    assert "erboard review . --hiring-signals" in result.stdout
    assert "erboard dashboard ." in result.stdout


def test_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert f"ERBoard (Engineering Review Board) {erboard.__version__}" in result.stdout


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
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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


def test_cli_review_refresh_ui_flag(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
        patch("erboard.reporting.html_dashboard.persist_html_dashboard") as mock_persist,
    ):
        mock_persist.return_value = (tmp_path, tmp_path / "report.json")
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--refresh-ui"],
        )

        assert result.exit_code == 0
        assert mock_persist.called
        assert mock_persist.call_args.kwargs.get("refresh_ui") is True


def test_cli_review_explicit_terminal_format(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--output-format", "json"],
        )

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["repository"] == tmp_path.name


def test_cli_review_profile_auto_default(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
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
        # Auto profile on empty directory resolves always_include (9) + unknown (3) = 12 agents
        # (hiring-signals is optional opt-in)
        assert len(passed_names) == 12
        assert "hiring-signals" not in passed_names
        assert mock_runner_cls.call_args[1].get("profile") == "auto"
        assert "architecture" in passed_names
        assert "code-quality" in passed_names
        assert "maintainability" in passed_names
        assert "security" in passed_names
        assert "performance" in passed_names
        assert "reliability" in passed_names
        assert "product-engineering" in passed_names
        assert "scalability" not in passed_names
        assert "distributed-systems" not in passed_names
        assert "observability" not in passed_names
        assert "event-driven-systems" not in passed_names


def test_cli_review_profile_full_explicit(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--profile", "full"],
        )

        assert result.exit_code == 0
        mock_runner_cls.assert_called_once()
        passed_agents = (
            mock_runner_cls.call_args[1].get("agents")
            if "agents" in mock_runner_cls.call_args[1]
            else mock_runner_cls.call_args[0][0]
        )
        passed_names = [a.name for a in passed_agents]
        assert len(passed_names) == 24
        assert "hiring-signals" not in passed_names
        assert mock_runner_cls.call_args[1].get("profile") == "full"
        assert "scalability" in passed_names
        assert "distributed-systems" in passed_names
        assert "event-driven-systems" in passed_names
        assert "code-quality" in passed_names
        assert "maintainability" in passed_names
        assert "api-design" in passed_names
        assert "architecture" in passed_names


def test_cli_review_hiring_signals_explicit_enable(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli._run_hiring_signals_workflow") as mock_ph_workflow,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--hiring-signals"],
        )

        assert result.exit_code == 0
        mock_ph_workflow.assert_called_once()
        # Defect specialist AgentRunner must NOT be invoked
        mock_runner_cls.assert_not_called()


def test_cli_review_hiring_signals_generates_dedicated_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "main.py").write_text("print('hello world')\n", encoding="utf-8")
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    from erboard.llm.mock import MockLLMProvider

    mock_provider = MockLLMProvider()
    with patch("erboard.cli.create_llm_provider", return_value=mock_provider):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--hiring-signals", "--no-serve"],
        )
        assert result.exit_code == 0
        project_dir = tmp_path / ".erboard" / "reports" / tmp_path.name
        assert project_dir.is_dir()
        assert (project_dir / "hiring-signals-report.html").is_file()
        assert (project_dir / "portfolio.js").is_file()
        assert (project_dir / "portfolio.css").is_file()
        assert (project_dir / "hiring-signals_manifest.json").is_file()
        assert not (project_dir / "portfolio_manifest.json").exists()
        assert len(list(project_dir.glob("*_hiring-signals_report_*.json"))) >= 1
        # Ensure standard defect files are not created
        assert not (project_dir / "manifest.json").exists()
        assert not (project_dir / "report.html").exists()


def test_cli_review_hiring_signals_explicit_disable(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        # Even with --profile full, hiring-signals is excluded by default
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--profile", "full"],
        )

        assert result.exit_code == 0
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        assert "hiring-signals" not in passed_names


def test_cli_review_never_prompts_interactive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_state = _mock_review_state(tmp_path)
    monkeypatch.setenv("ERB_TEST_INTERACTIVE_PROMPT", "1")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        # Standard erboard review never asks and never runs hiring-signals
        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
            input="y\n",
        )

        assert result.exit_code == 0
        assert "Include Portfolio & Hiring Signals assessment?" not in result.output
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        assert "hiring-signals" not in passed_names


def test_cli_review_hiring_signals_non_interactive_never_prompts(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code == 0
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        assert "hiring-signals" not in passed_names


def test_cli_dashboard_hiring_signals_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    project_dir = tmp_path / ".erboard" / "reports" / "sample-repo"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "sample-repo_hiring-signals_report_24102026_165314.json").write_text(
        "{}", encoding="utf-8"
    )
    (project_dir / "portfolio_manifest.json").write_text(
        '{"reports": [{"filename": "sample-repo_hiring-signals_report_24102026_165314.json"}]}',
        encoding="utf-8",
    )

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            ["dashboard", "sample-repo", "--hiring-signals", "--serve"],
        )
        assert result.exit_code == 0
        mock_server.assert_called_once()
        assert mock_server.call_args[1].get("entry_page") == "hiring-signals-report.html"


def test_cli_review_profile_invalid(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--profile", "nonexistent"],
    )

    assert result.exit_code != 0
    assert "Invalid value for '--profile'" in result.output or "nonexistent" in result.output


def test_cli_review_cancellation_exits_nonzero(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", side_effect=KeyboardInterrupt),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code != 0


def test_cli_review_cancellation_json_clean_stdout(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", side_effect=KeyboardInterrupt),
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
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", side_effect=KeyboardInterrupt),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "json", "--output", str(output_file)],
        )

        assert result.exit_code != 0
        assert not output_file.exists()


def test_cli_default_review_exits_zero_regardless_of_findings(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="crit:1",
        finding_ids=["crit:1"],
        title="Critical vulnerability",
        summary="Remote code execution vulnerability",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code == 0
        assert "Review Policy" not in result.stdout


def test_cli_review_passing_gate(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "critical"],
        )

        assert result.exit_code == 0
        assert "Threshold: CRITICAL" in result.stdout
        assert "Status:    PASSED" in result.stdout
        assert "0 findings meet the configured threshold." in result.stdout


def test_cli_review_failing_gate(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high"],
        )

        assert result.exit_code == 1
        assert "Threshold: HIGH" in result.stdout
        assert "Status:    FAILED" in result.stdout
        assert "1 finding meets the configured threshold." in result.stdout
        assert "- [HIGH] High severity issue (high:1)" in result.stdout


def test_cli_review_failing_gate_valid_json(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high", "--format", "json"],
        )

        assert result.exit_code == 1
        payload = json.loads(result.stdout)
        assert "policy" in payload
        assert payload["policy"]["fail_on"] == "high"
        assert payload["policy"]["passed"] is False
        assert payload["policy"]["matching_finding_ids"] == ["high:1"]
        assert len(payload["findings"]) == 1


def test_cli_review_passing_gate_valid_json(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "critical", "--format", "json"],
        )

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert "policy" in payload
        assert payload["policy"]["fail_on"] == "critical"
        assert payload["policy"]["passed"] is True
        assert payload["policy"]["matching_finding_ids"] == []


def test_cli_review_multi_profile_combined_execution(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "architecture",
                "--profile",
                "security",
            ],
        )

        assert result.exit_code == 0
        mock_runner_cls.assert_called_once()
        passed_agents = (
            mock_runner_cls.call_args[1].get("agents")
            if "agents" in mock_runner_cls.call_args[1]
            else mock_runner_cls.call_args[0][0]
        )
        passed_names = [a.name for a in passed_agents]
        assert "architecture" in passed_names
        assert "security" in passed_names
        assert "repository-analyst" in passed_names
        assert "performance" not in passed_names
        assert mock_runner_cls.call_args[1].get("profile") == "architecture,security"


def test_cli_review_multi_profile_order_independence(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "security",
                "--profile",
                "architecture",
            ],
        )

        passed_agents1 = (
            mock_runner_cls.call_args[1].get("agents")
            if "agents" in mock_runner_cls.call_args[1]
            else mock_runner_cls.call_args[0][0]
        )
        names1 = [a.name for a in passed_agents1]

        mock_runner_cls.reset_mock()
        mock_runner_cls.return_value.run_review.return_value = mock_state

        runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "architecture",
                "--profile",
                "security",
            ],
        )

        passed_agents2 = (
            mock_runner_cls.call_args[1].get("agents")
            if "agents" in mock_runner_cls.call_args[1]
            else mock_runner_cls.call_args[0][0]
        )
        names2 = [a.name for a in passed_agents2]

        assert names1 == names2


def test_cli_review_multi_profile_json(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "architecture",
                "--profile",
                "security",
                "--format",
                "json",
            ],
        )

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["repository"] == tmp_path.name
        assert "statistics" in payload


def test_cli_config_propagation_explicit_options(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--openrouter",
                "--model",
                "custom-model",
                "--profile",
                "architecture",
                "--profile",
                "security",
                "--fail-on",
                "high",
                "--format",
                "json",
            ],
        )

        assert result.exit_code == 0
        mock_runner_cls.assert_called_once()
        kwargs = mock_runner_cls.call_args[1]
        assert kwargs.get("provider") == "openrouter"
        assert kwargs.get("model") == "custom-model"
        assert kwargs.get("profile") == "architecture,security"


def test_cli_invalid_configuration_fails_before_execution(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review") as mock_run_review,
    ):
        # Conflicting providers should fail before runner execution
        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--openrouter",
            ],
        )

        assert result.exit_code != 0
        assert mock_run_review.call_count == 0


def test_cli_default_configuration_values(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_runner_cls.assert_called_once()
        kwargs = mock_runner_cls.call_args[1]
        assert kwargs.get("provider") == "gemini"
        assert kwargs.get("profile") == "auto"


def test_cli_review_skip_comma_separated(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--profile", "full", "--skip=architecture,performance"],
        )

        assert result.exit_code == 0
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        assert len(passed_names) == 22
        assert "architecture" not in passed_names
        assert "performance" not in passed_names
        assert "code-quality" in passed_names


def test_cli_review_skip_repeatable(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "full",
                "--skip",
                "architecture",
                "--skip",
                "performance",
            ],
        )

        assert result.exit_code == 0
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        assert len(passed_names) == 22
        assert "architecture" not in passed_names
        assert "performance" not in passed_names


def test_cli_review_skip_disallow_repository_analyst(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--skip", "repository-analyst"],
        )

        assert result.exit_code == 2
        assert "repository-analyst" in result.output
        assert "foundation agent" in result.output
        mock_runner_cls.assert_not_called()


def test_cli_review_skip_unknown_agent(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--skip", "invalid-specialist-name"],
        )

        assert result.exit_code == 2
        assert "Unknown agent(s) to skip" in result.output
        mock_runner_cls.assert_not_called()


def test_cli_review_custom_agent_config(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    config_file = tmp_path / "custom_agents.json"
    config_file.write_text(
        json.dumps(
            {
                "version": 1,
                "always_include": ["repository-analyst", "security"],
                "project_types": {"unknown": ["testing"]},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )

    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--agent-config", str(config_file)],
        )

        assert result.exit_code == 0
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        assert passed_names == ["repository-analyst", "security", "testing"]


# ==============================================================================
# Step 112: CI/CD Integration & Exit-Code Contract Tests
# ==============================================================================


def test_ci_contract_successful_review_exits_zero(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(app, ["review", str(tmp_path)])
        assert result.exit_code == 0
        assert "Engineering Review Board" in result.stdout


def test_ci_contract_policy_failure_exits_one_and_preserves_report(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(app, ["review", str(tmp_path), "--fail-on", "high"])
        assert result.exit_code == 1
        # Crucial contract: the report was NOT lost on policy failure!
        assert "Engineering Review Board" in result.stdout
        assert "Threshold: HIGH" in result.stdout
        assert "Status:    FAILED" in result.stdout
        assert "High severity issue" in result.stdout


def test_ci_contract_policy_pass_exits_zero(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(app, ["review", str(tmp_path), "--fail-on", "critical"])
        assert result.exit_code == 0
        assert "Threshold: CRITICAL" in result.stdout
        assert "Status:    PASSED" in result.stdout


def test_ci_contract_json_policy_failure_exit_one_and_valid_json(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high", "--format", "json"],
        )
        assert result.exit_code == 1
        payload = json.loads(result.stdout)
        assert "policy" in payload
        assert payload["policy"]["passed"] is False
        assert payload["policy"]["fail_on"] == "high"
        assert payload["policy"]["matching_finding_ids"] == ["high:1"]
        assert len(payload["findings"]) == 1


def test_ci_contract_json_policy_pass_exit_zero_and_valid_json(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "critical", "--format", "json"],
        )
        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert "policy" in payload
        assert payload["policy"]["passed"] is True
        assert payload["policy"]["fail_on"] == "critical"
        assert payload["policy"]["matching_finding_ids"] == []


def test_ci_contract_execution_failure_distinct_from_policy_failure(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch(
            "erboard.cli.AgentRunner.run_review",
            side_effect=RuntimeError("Provider connection lost"),
        ),
    ):
        # In terminal mode
        result = runner.invoke(app, ["review", str(tmp_path), "--fail-on", "high"])
        assert result.exit_code != 0
        assert result.exit_code != 1  # Must NOT be 1 (policy failure code)
        assert result.exit_code == 2
        assert "Review Policy" not in result.stdout
        assert "FAILED" not in result.stdout

        # In JSON mode: execution failure must NOT output JSON claiming policy failed
        result_json = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high", "--format", "json"],
        )
        assert result_json.exit_code == 2
        assert result_json.stdout.strip() == ""
        assert "policy" not in result_json.stdout


def test_ci_contract_configuration_failure_before_execution(tmp_path: Path) -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review") as mock_run_review,
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "invalid-threshold"],
        )
        assert result.exit_code == 2
        assert mock_run_review.call_count == 0


def test_ci_contract_invalid_repository_path() -> None:
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review") as mock_run_review,
    ):
        result = runner.invoke(
            app,
            ["review", "/path/to/definitely/nonexistent/repository"],
        )
        assert result.exit_code == 2
        assert mock_run_review.call_count == 0


def test_ci_contract_json_stdout_purity(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--format", "json"],
        )
        assert result.exit_code == 0
        # Stdout must be strictly parseable directly as JSON without header/footer lines
        parsed = json.loads(result.stdout)
        assert isinstance(parsed, dict)
        assert "repository" in parsed
        assert "findings" in parsed
        assert "summary" in parsed


def test_ci_contract_deterministic_exit(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="crit:1",
        finding_ids=["crit:1"],
        title="Critical vuln",
        summary="SQL Injection",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result1 = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high", "--format", "json"],
        )
        result2 = runner.invoke(
            app,
            ["review", str(tmp_path), "--fail-on", "high", "--format", "json"],
        )

        assert result1.exit_code == 1
        assert result2.exit_code == 1
        assert result1.stdout == result2.stdout


@pytest.mark.parametrize(
    "provider_flag",
    ["--gemini", "--openrouter", "--ollama"],
)
def test_ci_contract_provider_independence(tmp_path: Path, provider_flag: str) -> None:
    finding = SynthesizedFinding(
        id="high:1",
        finding_ids=["high:1"],
        title="High severity issue",
        summary="Missing request timeout",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    mock_state = _mock_review_state_with_findings(tmp_path, [finding])
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        # 1. Policy failure exits 1 across all providers
        result_fail = runner.invoke(
            app,
            [provider_flag, "review", str(tmp_path), "--fail-on", "high"],
        )
        assert result_fail.exit_code == 1
        assert "Status:    FAILED" in result_fail.stdout

        # 2. Policy pass exits 0 across all providers
        result_pass = runner.invoke(
            app,
            [provider_flag, "review", str(tmp_path), "--fail-on", "critical"],
        )
        assert result_pass.exit_code == 0
        assert "Status:    PASSED" in result_pass.stdout


# ==============================================================================
# Step 114: Ollama Debug / Observability CLI Tests
# ==============================================================================


def test_cli_debug_flag_forwarded_from_root(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["--ollama", "--debug", "review", str(tmp_path)],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.provider == LLMProviderName.OLLAMA
        assert config.debug is True


def test_cli_debug_flag_forwarded_from_subcommand(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--ollama", "--debug"],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.provider == LLMProviderName.OLLAMA
        assert config.debug is True


def test_cli_debug_defaults_to_false(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--ollama"],
        )

        assert result.exit_code == 0
        mock_factory.assert_called_once()
        config: LLMConfig = mock_factory.call_args[0][0]
        assert config.debug is False


def test_cli_debug_mode_json_stdout_purity(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        result = runner.invoke(
            app,
            ["--ollama", "--debug", "review", str(tmp_path), "--format", "json"],
        )

        assert result.exit_code == 0
        # stdout must strictly parse as valid JSON
        payload = json.loads(result.stdout)
        assert isinstance(payload, dict)
        assert payload["repository"] == tmp_path.name
        assert "statistics" in payload
        # Ensure no thinking or debug banner leaked into stdout
        assert "--- Ollama thinking ---" not in result.stdout
        assert "[ollama]" not in result.stdout


def test_cli_dashboard_no_reports_exits_2(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_repo"
    empty_dir.mkdir()
    result = runner.invoke(app, ["dashboard", str(empty_dir), "--no-serve"])

    assert result.exit_code == 2
    assert "No ERBoard reports found" in result.output


def test_cli_dashboard_refresh_ui_without_serving(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports_dir"
    reports_dir.mkdir()
    report_file = reports_dir / "myproject_report_25102026_120000.json"
    report_file.write_text(
        json.dumps(
            {
                "repository": "myproject",
                "project_types": ["service"],
                "findings": [],
                "themes": [],
                "statistics": {
                    "agents_executed": 1,
                    "raw_findings": 0,
                    "consolidated_findings": 0,
                    "themes": 0,
                    "total_tokens": 100,
                    "prompt_tokens": 50,
                    "completion_tokens": 50,
                },
                "duration_seconds": 1.2,
            }
        ),
        encoding="utf-8",
    )

    result = runner.invoke(
        app,
        ["dashboard", str(reports_dir), "--refresh-ui", "--no-serve"],
    )

    assert result.exit_code == 0
    assert "Refreshed dashboard UI assets" in result.stdout
    assert (reports_dir / "report.html").exists()
    assert (reports_dir / "main.js").exists()
    assert (reports_dir / "style.css").exists()
    assert (reports_dir / "docs.json").exists()
    assert (reports_dir / "manifest.json").exists()


def test_cli_dashboard_all_refresh_ui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reports_root = tmp_path / ".erboard" / "reports"
    reports_root.mkdir(parents=True)
    p1 = reports_root / "proj_alpha"
    p2 = reports_root / "proj_beta"
    p1.mkdir()
    p2.mkdir()
    (p1 / "manifest.json").write_text(
        '{"project_name": "proj_alpha", "reports": []}', encoding="utf-8"
    )
    (p2 / "portfolio_manifest.json").write_text(
        '{"project_name": "proj_beta", "reports": []}', encoding="utf-8"
    )

    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    # Test with --all flag
    res = runner.invoke(app, ["dashboard", "--all", "--refresh-ui", "--no-serve"])
    assert res.exit_code == 0
    assert "Refreshed dashboard UI assets and docs.json for 2 projects" in res.stdout
    assert (p1 / "docs.json").exists()
    assert (p2 / "docs.json").exists()
    assert (p2 / "hiring-signals_manifest.json").exists()

    # Test with positional 'all' argument
    res2 = runner.invoke(app, ["dashboard", "all", "--refresh-ui", "--no-serve"])
    assert res2.exit_code == 0
    assert "Refreshed dashboard UI assets and docs.json for 2 projects" in res2.stdout


def test_cli_reports_alias(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_repo"
    empty_dir.mkdir()
    result = runner.invoke(app, ["reports", str(empty_dir), "--no-serve"])

    assert result.exit_code == 2
    assert "No ERBoard reports found" in result.output


def test_cli_dashboard_serve_invokes_server(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports_dir"
    reports_dir.mkdir()
    manifest_file = reports_dir / "manifest.json"
    manifest_file.write_text(json.dumps({"reports": []}), encoding="utf-8")

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            ["dashboard", str(reports_dir), "--serve", "--port", "9876", "--no-open"],
        )

        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            reports_dir,
            host="127.0.0.1",
            port=9876,
            open_browser=False,
            block=True,
        )

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            [
                "dashboard",
                str(reports_dir),
                "--serve",
                "--host",
                "0.0.0.0",
                "--port",
                "9876",
                "--no-open",
            ],
        )

        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            reports_dir,
            host="0.0.0.0",
            port=9876,
            open_browser=False,
            block=True,
        )

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            [
                "dashboard",
                str(reports_dir),
                "--serve",
                "--lan",
                "--no-open",
            ],
        )

        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            reports_dir,
            host="0.0.0.0",
            port=8765,
            open_browser=False,
            block=True,
        )

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            [
                "reports",
                str(reports_dir),
                "--serve",
                "--lan",
                "--no-open",
            ],
        )

        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            reports_dir,
            host="0.0.0.0",
            port=8765,
            open_browser=False,
            block=True,
        )

    # Combining --lan with a custom --host fails with exit code 2
    result = runner.invoke(
        app,
        [
            "dashboard",
            str(reports_dir),
            "--serve",
            "--lan",
            "--host",
            "192.168.1.50",
            "--no-open",
        ],
    )
    assert result.exit_code == 2
    assert "--lan cannot be combined with a custom --host" in result.output

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            [
                "dashboard",
                str(reports_dir),
                "--lan",
                "--no-qr",
                "--no-open",
            ],
        )
        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            reports_dir,
            host="0.0.0.0",
            port=8765,
            open_browser=False,
            block=True,
            show_qr=False,
        )

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(
            app,
            [
                "reports",
                str(reports_dir),
                "--lan",
                "--no-qr",
                "--no-open",
            ],
        )
        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            reports_dir,
            host="0.0.0.0",
            port=8765,
            open_browser=False,
            block=True,
            show_qr=False,
        )


def test_cli_reports_dot_and_slug_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    erb_reports = tmp_path / ".erboard" / "reports"
    erb_reports_dir = erb_reports / "engineering-review-board"
    erb_reports_dir.mkdir(parents=True)
    (erb_reports_dir / "manifest.json").write_text(json.dumps({"reports": []}), encoding="utf-8")

    job_reports_dir = erb_reports / "ai-job-search-assistant"
    job_reports_dir.mkdir(parents=True)
    (job_reports_dir / "manifest.json").write_text(json.dumps({"reports": []}), encoding="utf-8")

    job_repo_dir = tmp_path / "ai-job-search-assistant"
    job_repo_dir.mkdir(parents=True)

    monkeypatch.chdir(job_repo_dir)

    # 1. 'erboard reports .' from inside ai-job-search-assistant
    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(app, ["reports", ".", "--serve", "--no-open"])
        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            job_reports_dir,
            host="127.0.0.1",
            port=8765,
            open_browser=False,
            block=True,
        )

    # 2. 'erboard reports ai-job-search-assistant' by slug
    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(app, ["reports", "ai-job-search-assistant", "--serve", "--no-open"])
        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            job_reports_dir,
            host="127.0.0.1",
            port=8765,
            open_browser=False,
            block=True,
        )


def test_cli_dashboard_interactive_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    erb_reports = tmp_path / ".erboard" / "reports"
    erb_reports_dir = erb_reports / "engineering-review-board"
    erb_reports_dir.mkdir(parents=True)
    (erb_reports_dir / "manifest.json").write_text(
        json.dumps(
            {
                "project_name": "engineering-review-board",
                "reports": [{"label": "24-10-2026 16:53:14", "filename": "rep1.json"}],
            }
        ),
        encoding="utf-8",
    )
    (erb_reports_dir / "engineering-review-board_report_24102026_165314.json").write_text(
        "{}", encoding="utf-8"
    )

    job_reports_dir = erb_reports / "ai-job-search-assistant"
    job_reports_dir.mkdir(parents=True)
    (job_reports_dir / "manifest.json").write_text(
        json.dumps(
            {
                "project_name": "ai-job-search-assistant",
                "reports": [{"label": "28-10-2026 15:11:15", "filename": "rep2.json"}],
            }
        ),
        encoding="utf-8",
    )
    (job_reports_dir / "ai-job-search-assistant_report_28102026_151115.json").write_text(
        "{}", encoding="utf-8"
    )

    # 1. Select project 1 interactively
    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(app, ["dashboard", "--serve", "--no-open"], input="1\n")
        assert result.exit_code == 0
        assert "Available project reports:" in result.output
        mock_server.assert_called_once_with(
            job_reports_dir,
            host="127.0.0.1",
            port=8765,
            open_browser=False,
            block=True,
        )

    # 2. Select project 2 interactively
    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(app, ["dashboard", "--serve", "--no-open"], input="2\n")
        assert result.exit_code == 0
        mock_server.assert_called_once_with(
            erb_reports_dir,
            host="127.0.0.1",
            port=8765,
            open_browser=False,
            block=True,
        )


def test_cli_dashboard_no_projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(app, ["dashboard", "--no-serve"])
    assert result.exit_code == 2
    assert "No review reports found in" in result.output


def test_cli_dashboard_single_project_auto_selects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    p = tmp_path / ".erboard" / "reports" / "my-only-project"
    p.mkdir(parents=True)
    (p / "manifest.json").write_text(
        json.dumps(
            {
                "project_name": "my-only-project",
                "reports": [{"label": "28-10-2026 15:11:15", "filename": "rep.json"}],
            }
        ),
        encoding="utf-8",
    )

    with patch("erboard.reporting.server.run_dashboard_server") as mock_server:
        result = runner.invoke(app, ["dashboard", "--serve", "--no-open"])
        assert result.exit_code == 0
        assert "Opening reports for my-only-project" in result.output
        mock_server.assert_called_once_with(
            p,
            host="127.0.0.1",
            port=8765,
            open_browser=False,
            block=True,
        )


def test_cli_review_resume_and_fresh_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_state = _mock_review_state_with_findings(tmp_path, [])
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    # 1. Default review runs with checkpoint resumption enabled (resume=True)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state) as mock_run_review,
    ):
        result = runner.invoke(app, ["review", str(tmp_path)])
        assert result.exit_code == 0
        assert mock_run_review.call_args.kwargs["resume"] is True

    # 2. Explicit --fresh deletes checkpoint and sets resume=False
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.review.checkpoint.delete_checkpoint") as mock_delete,
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state) as mock_run_review,
    ):
        result = runner.invoke(app, ["review", str(tmp_path), "--fresh"])
        assert result.exit_code == 0
        mock_delete.assert_called()
        assert mock_run_review.call_args.kwargs["resume"] is False

    # 3. Passing removed --resume or --no-resume fails cleanly with exit code 2
    res_resume = runner.invoke(app, ["review", str(tmp_path), "--resume"])
    assert res_resume.exit_code == 2

    res_no_resume = runner.invoke(app, ["review", str(tmp_path), "--no-resume"])
    assert res_no_resume.exit_code == 2


def test_cli_review_fail_fast_flag(tmp_path: Path) -> None:
    mock_state = _mock_review_state_with_findings(tmp_path, [])

    # Default is fail_fast=False in review CLI
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        result = runner.invoke(app, ["review", str(tmp_path)])
        assert result.exit_code == 0
        assert mock_runner_cls.call_args.kwargs["fail_fast"] is False

    # Explicit --fail-fast
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        result = runner.invoke(app, ["review", str(tmp_path), "--fail-fast"])
        assert result.exit_code == 0
        assert mock_runner_cls.call_args.kwargs["fail_fast"] is True


def test_cli_setup_non_interactive_gemini(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "gemini",
            "--api-key",
            "my-secret-gemini-key",
            "--model",
            "gemini-custom",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 0
    assert "Configuration saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_GEMINI_API_KEY=my-secret-gemini-key" in content
    assert "ERB_LLM_MODEL=gemini-custom" in content


def test_cli_setup_non_interactive_missing_api_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "gemini",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 2
    assert "--api-key is required in non-interactive mode" in result.output


def test_cli_setup_non_interactive_invalid_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "unsupported-provider",
            "--api-key",
            "key",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 2
    assert "Invalid provider" in result.output


def test_cli_setup_interactive_simulated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    # Simulated input:
    # 1. Select provider: "1" (gemini)
    # 2. Enter API key: "interactive-gemini-key"
    # 3. Model override: press Enter (accepts default)
    simulated_input = "1\ninteractive-gemini-key\n\n"

    result = runner.invoke(
        app,
        ["setup"],
        input=simulated_input,
    )
    assert result.exit_code == 0
    assert "Configuration successfully saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_GEMINI_API_KEY=interactive-gemini-key" in content


def test_cli_configure_alias(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "configure",
            "--provider",
            "openrouter",
            "--api-key",
            "openrouter-key",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 0
    assert "Configuration saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_OPENROUTER_API_KEY=openrouter-key" in content


def test_rich_help_suggestion_style() -> None:
    import typer.rich_utils

    assert "[white]'{command_path} {help_option}'[/]" in typer.rich_utils.RICH_HELP


def test_typer_force_terminal_disabled_under_ci_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify CI/color environment variables do not force ANSI escapes in CliRunner output."""
    import typer.rich_utils

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("TERM", "xterm-256color")

    assert typer.rich_utils.FORCE_TERMINAL is False

    wide_runner = CliRunner(env={"COLUMNS": "140"})
    help_result = wide_runner.invoke(app, ["--help"])
    assert help_result.exit_code == 0
    assert "\x1b[" not in help_result.stdout
    assert "erboard review . --hiring-signals" in help_result.stdout


def test_cli_review_help_documents_hiring_signals() -> None:
    """Verify erboard review --help explicitly documents --hiring-signals as an isolated agent."""
    import re

    wide_runner = CliRunner(env={"COLUMNS": "160"})
    result = wide_runner.invoke(app, ["review", "--help"])
    assert result.exit_code == 0
    # Strip ANSI escape codes
    ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
    plain = ansi_escape.sub("", result.output)

    assert "--hiring-signals" in plain
    assert "hiring signals" in plain.lower()


def test_cli_review_comma_separated_profiles(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            ["review", str(tmp_path), "--profile", "quality,security,testing"],
        )

        assert result.exit_code == 0
        passed_agents = mock_runner_cls.call_args[1].get("agents")
        passed_names = [a.name for a in passed_agents]
        for expected in ("architecture", "code-quality", "security", "testing"):
            assert expected in passed_names


def test_cli_review_invalid_comma_profile_exits_2(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--profile", "quality,invalid_profile_name"],
    )
    assert result.exit_code == 2
    assert "Unknown review profile 'invalid_profile_name'" in result.output


def test_cli_analyze_output_file(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")
    out_file = tmp_path / "output" / "analysis.json"

    result = runner.invoke(app, ["analyze", str(tmp_path), "-o", str(out_file)])
    assert result.exit_code == 0
    assert out_file.is_file()

    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert "languages" in data
    assert "frameworks" in data


def test_cli_analyze_stdout_pipe_safe(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")

    result = runner.invoke(app, ["analyze", str(tmp_path)])
    assert result.exit_code == 0

    data = json.loads(result.output)
    assert "languages" in data
    assert "frameworks" in data


def test_cli_evidence_output_file(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")
    out_file = tmp_path / "output" / "evidence.json"

    result = runner.invoke(app, ["evidence", str(tmp_path), "--output", str(out_file)])
    assert result.exit_code == 0
    assert out_file.is_file()

    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert "items" in data or "evidence" in data or isinstance(data, dict)


def test_cli_evidence_stdout_pipe_safe(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")

    result = runner.invoke(app, ["evidence", str(tmp_path)])
    assert result.exit_code == 0

    data = json.loads(result.output)
    assert isinstance(data, dict)


def test_cli_setup_non_interactive_vertex_ai_adc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "vertex-ai",
            "--vertex-project",
            "my-gcp-project",
            "--vertex-location",
            "europe-west1",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 0
    assert "Configuration saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_LLM_PROVIDER=vertex-ai" in content
    assert "ERB_VERTEX_PROJECT=my-gcp-project" in content
    assert "ERB_VERTEX_LOCATION=europe-west1" in content
    assert "ERB_LLM_MODEL=gemini-3.5-flash-lite" in content

    # Verify locations file was installed
    assert (tmp_path / ".erboard" / "vertex_locations.json").is_file()


def test_cli_setup_non_interactive_vertex_ai_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "vertex-ai",
            "--api-key",
            "AQ.my-express-key",
            "--model",
            "gemini-custom",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 0
    assert "Configuration saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_LLM_PROVIDER=vertex-ai" in content
    assert "ERB_VERTEX_API_KEY=AQ.my-express-key" in content
    assert "ERB_LLM_MODEL=gemini-custom" in content


def test_cli_setup_non_interactive_vertex_ai_missing_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    result = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "vertex-ai",
            "--non-interactive",
        ],
    )
    assert result.exit_code == 2
    assert "Either --vertex-project or --api-key is required" in result.output


def test_cli_setup_interactive_simulated_vertex_ai_project_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    # Simulated input:
    # 1. Select provider: "2" (vertex-ai)
    # 2. Select mode: "1" (Project + Location)
    # 3. Enter project ID: "interactive-gcp-proj"
    # 4. Location: "2" (us-central1)
    # 5. Model: press Enter (accepts default)
    simulated_input = "2\n1\ninteractive-gcp-proj\n2\n\n"

    result = runner.invoke(
        app,
        ["setup"],
        input=simulated_input,
    )
    assert result.exit_code == 0
    assert "Configuration successfully saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_LLM_PROVIDER=vertex-ai" in content
    assert "ERB_VERTEX_PROJECT=interactive-gcp-proj" in content
    assert "ERB_VERTEX_LOCATION=us-central1" in content
    assert "ERB_LLM_MODEL=gemini-3.5-flash-lite" in content


def test_cli_setup_interactive_simulated_vertex_ai_express_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    # Simulated input:
    # 1. Select provider: "vertex-ai"
    # 2. Select mode: "2" (API Key)
    # 3. Enter API key: "AQ.interactive-token"
    # 4. Model: press Enter (accepts default)
    simulated_input = "vertex-ai\n2\nAQ.interactive-token\n\n"

    result = runner.invoke(
        app,
        ["setup"],
        input=simulated_input,
    )
    assert result.exit_code == 0
    assert "Configuration successfully saved" in result.output

    env_file = tmp_path / ".erboard" / ".env"
    assert env_file.is_file()
    content = env_file.read_text(encoding="utf-8")
    assert "ERB_LLM_PROVIDER=vertex-ai" in content
    assert "ERB_VERTEX_API_KEY=AQ.interactive-token" in content


def test_cli_review_vertex_ai_flags_resolution(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--vertex-ai",
                "--vertex-project",
                "cli-test-proj",
                "--vertex-location",
                "us-central1",
            ],
        )
        assert result.exit_code == 0


def test_cli_review_gemini_and_vertex_ai_upgrades(tmp_path: Path) -> None:
    mock_state = _mock_review_state(tmp_path)
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_instance = mock_runner_cls.return_value
        mock_runner_instance.run_review.return_value = mock_state

        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--vertex-ai",
                "--vertex-project",
                "upgrade-proj",
            ],
        )
        assert result.exit_code == 0


def test_cli_review_vertex_ai_conflicts_with_openrouter(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--vertex-ai", "--openrouter"],
    )
    assert result.exit_code == 2
    assert "Choose only one" in result.output


def test_cli_review_vertex_ai_conflicts_with_ollama(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--vertex-ai", "--ollama"],
    )
    assert result.exit_code == 2
    assert "Choose only one" in result.output


def test_cli_partial_review_retains_checkpoint_writes_report_and_resumes_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Partial completion keeps checkpoint.json + heal hint; re-running runs failed agent only."""
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.core.agent_group import AgentGroup
    from erboard.llm.errors import LLMProviderError
    from erboard.llm.mock import MockLLMProvider
    from erboard.reporting.html_dashboard import get_project_reports_dir, sanitize_project_name
    from erboard.review.checkpoint import get_checkpoint_path

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    repo_dir = tmp_path / "partial-cli-repo"
    repo_dir.mkdir()
    (repo_dir / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")

    class StubAgent(Agent):
        def __init__(self, name: str, group: AgentGroup, *, fail_once: bool = False) -> None:
            self.name = name
            self.description = f"Stub {name}"
            self._group = group
            self.fail_once = fail_once
            self.calls = 0

        @property
        def group(self) -> AgentGroup:
            return self._group

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            self.calls += 1
            if self.fail_once:
                raise LLMProviderError("503 UNAVAILABLE high demand")
            return AgentResult(agent_name=self.name, summary=f"{self.name} ok", findings=[])

    foundation = StubAgent("repository-analyst", AgentGroup.FOUNDATION)
    security = StubAgent("security", AgentGroup.SECURITY)
    scalability = StubAgent("scalability", AgentGroup.PERFORMANCE, fail_once=True)

    proj_name = sanitize_project_name(repo_dir.name)
    chk_path = get_checkpoint_path(proj_name)
    reports_dir = get_project_reports_dir(proj_name)

    with (
        patch(
            "erboard.review.dependencies.AgentDependencyResolver.resolve",
            return_value=[foundation, security, scalability],
        ),
        patch("erboard.cli.create_llm_provider", return_value=MockLLMProvider()),
    ):
        res1 = runner.invoke(
            app,
            ["review", str(repo_dir), "--fail-on", "none", "--no-serve"],
        )

    assert res1.exit_code == 0, res1.output
    # Report generated and checkpoint retained
    assert (reports_dir / "report.html").is_file()
    json_reports = list(reports_dir.glob(f"{proj_name}_report_*.json"))
    assert len(json_reports) == 1
    persisted = json.loads(json_reports[0].read_text(encoding="utf-8"))
    assert persisted["incomplete_review"] is True
    assert persisted["failed_agent_names"] == ["scalability"]
    assert chk_path.is_file()

    combined1 = f"{res1.stdout}\n{getattr(res1, 'stderr', '') or ''}\n{res1.output}"
    assert "Checkpoint retained (2/3 agents saved)" in combined1
    assert "retry only the failed agent(s) (scalability)" in combined1
    assert "Incomplete review (1 failed agent: scalability)" in combined1
    assert "--fresh" in combined1

    assert foundation.calls == 1
    assert security.calls == 1

    # Re-run with scalability healed: completed agents restored with 0 calls, checkpoint deleted
    scalability.fail_once = False
    scalability.calls = 0

    with (
        patch(
            "erboard.review.dependencies.AgentDependencyResolver.resolve",
            return_value=[foundation, security, scalability],
        ),
        patch("erboard.cli.create_llm_provider", return_value=MockLLMProvider()),
    ):
        res2 = runner.invoke(
            app,
            ["review", str(repo_dir), "--fail-on", "none", "--no-serve"],
        )

    assert res2.exit_code == 0, res2.output
    assert foundation.calls == 1
    assert security.calls == 1
    assert scalability.calls == 1
    assert not chk_path.exists()


def test_cli_synthesis_fallback_retains_checkpoint_and_skips_agents_on_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deterministic synthesis fallback retains checkpoint.json; re-run runs 0 specialist agents."""
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.core.agent_group import AgentGroup
    from erboard.core.findings import Finding
    from erboard.evidence.models import EvidenceItem, EvidenceType
    from erboard.llm.errors import LLMProviderError
    from erboard.review.checkpoint import get_checkpoint_path
    from erboard.synthesis.models import ReviewSynthesis, SynthesizedFinding

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    repo_dir = tmp_path / "synth-fallback-repo"
    repo_dir.mkdir()
    (repo_dir / "main.py").write_text("x = 1\n", encoding="utf-8")

    class StubAgent(Agent):
        def __init__(self, name: str, group: AgentGroup, *, emit_finding: bool = False) -> None:
            self.name = name
            self.description = f"Stub {name}"
            self._group = group
            self.emit_finding = emit_finding
            self.calls = 0

        @property
        def group(self) -> AgentGroup:
            return self._group

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            self.calls += 1
            if not self.emit_finding:
                return AgentResult(agent_name=self.name, summary=f"{self.name} ok", findings=[])
            ev = EvidenceItem(
                evidence_id="ev-0000000000000002",
                path="main.py",
                evidence_type=EvidenceType.SOURCE,
                content="x = 1",
                line_start=1,
                line_end=1,
                relevance=0.9,
                reason="main module",
            )
            assert context.review_state is not None
            context.review_state.register_evidence(self.name, [ev])
            finding = Finding(
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.LOW,
                title="Minor structure note",
                description="Consider modularization",
                impact="Minimal",
                recommendation="Keep tidy",
                confidence=0.85,
                evidence_ids=[ev.evidence_id],
            )
            return AgentResult(agent_name=self.name, summary="1 finding", findings=[finding])

    foundation = StubAgent("repository-analyst", AgentGroup.FOUNDATION)
    architecture = StubAgent("architecture", AgentGroup.ARCHITECTURE, emit_finding=True)
    chk_path = get_checkpoint_path(repo_dir.name)

    class SynthesisToggleLLM:
        debug = False
        last_usage = None
        should_fail_synthesis = True

        def reset_usage(self) -> None:
            pass

        def generate_structured(self, *args: object, **kwargs: object) -> ReviewSynthesis:
            if self.should_fail_synthesis:
                raise LLMProviderError("503 UNAVAILABLE during synthesis")
            return ReviewSynthesis(
                executive_summary="Clean LLM synthesis",
                findings=[
                    SynthesizedFinding(
                        title="Minor structure note",
                        summary="Consider modularization",
                        impact="Minimal",
                        recommendation="Keep tidy",
                        category=FindingCategory.ARCHITECTURE,
                        severity=FindingSeverity.LOW,
                        confidence=0.85,
                        finding_ids=["architecture:0"],
                        evidence_ids=["ev-0000000000000002"],
                    )
                ],
            )

    fake_llm = SynthesisToggleLLM()

    with (
        patch(
            "erboard.review.dependencies.AgentDependencyResolver.resolve",
            return_value=[foundation, architecture],
        ),
        patch("erboard.cli.create_llm_provider", return_value=fake_llm),
    ):
        res1 = runner.invoke(
            app,
            ["review", str(repo_dir), "--fail-on", "none", "--no-serve"],
        )

    assert res1.exit_code == 0, res1.output
    assert chk_path.is_file()
    combined1 = f"{res1.stdout}\n{getattr(res1, 'stderr', '') or ''}\n{res1.output}"
    assert "Checkpoint retained (all 2 agents saved, but synthesis LLM failed)" in combined1
    assert "retry LLM synthesis in 0s without re-running specialist agents" in combined1
    assert "Incomplete review (synthesis used deterministic fallback)" in combined1
    assert foundation.calls == 1
    assert architecture.calls == 1

    # Heal synthesis LLM and resume: 0 specialist runs, checkpoint deleted
    fake_llm.should_fail_synthesis = False
    with (
        patch(
            "erboard.review.dependencies.AgentDependencyResolver.resolve",
            return_value=[foundation, architecture],
        ),
        patch("erboard.cli.create_llm_provider", return_value=fake_llm),
    ):
        res2 = runner.invoke(
            app,
            ["review", str(repo_dir), "--fail-on", "none", "--no-serve"],
        )

    assert res2.exit_code == 0, res2.output
    assert foundation.calls == 1
    assert architecture.calls == 1
    assert not chk_path.exists()


def test_cli_partial_review_cwd_uses_dot_heal_hint_and_keeps_json_stdout_clean(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running 'erboard review .' emits dot heal hint to stderr while keeping JSON stdout valid."""
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.core.agent_group import AgentGroup
    from erboard.llm.errors import LLMProviderError
    from erboard.llm.mock import MockLLMProvider

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    repo_dir = tmp_path / "cwd-repo"
    repo_dir.mkdir()
    (repo_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.chdir(repo_dir)

    class StubAgent(Agent):
        def __init__(self, name: str, group: AgentGroup, *, fail: bool = False) -> None:
            self.name = name
            self.description = f"Stub {name}"
            self._group = group
            self._fail = fail

        @property
        def group(self) -> AgentGroup:
            return self._group

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            if self._fail:
                raise LLMProviderError("503 UNAVAILABLE")
            return AgentResult(agent_name=self.name, summary="ok", findings=[])

    agents = [
        StubAgent("repository-analyst", AgentGroup.FOUNDATION),
        StubAgent("scalability", AgentGroup.PERFORMANCE, fail=True),
    ]

    with (
        patch(
            "erboard.review.dependencies.AgentDependencyResolver.resolve",
            return_value=agents,
        ),
        patch("erboard.cli.create_llm_provider", return_value=MockLLMProvider()),
    ):
        res = runner.invoke(
            app,
            ["review", ".", "--format", "json", "--fail-on", "none", "--no-serve"],
        )

    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["incomplete_review"] is True
    assert payload["failed_agent_names"] == ["scalability"]
    assert payload["recovery_command"] == "erboard review ."
    stderr_text = getattr(res, "stderr", "") or ""
    assert "run 'erboard review .' again to retry only the failed steps" in stderr_text
    assert (
        "Re-run 'erboard review .' to retry only the failed agent(s) (scalability)" in stderr_text
    )


def test_cli_review_privacy_prompt_displays_provider_details_and_proceeds_on_yes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("erboard.cli._is_interactive_stdin", lambda: True)
    monkeypatch.delenv("ERB_NO_CONFIRMATION", raising=False)
    monkeypatch.delenv("ERB_OLLAMA_BASE_URL", raising=False)
    mock_state = _mock_review_state(tmp_path)
    wide_runner = CliRunner(env={"COLUMNS": "160"})

    cases: list[tuple[list[str], str, list[str]]] = [
        (
            ["review", str(tmp_path), "--gemini", "--model", "gemini-2.5-pro", "--no-serve"],
            "yes\n",
            [
                "Google Gemini",
                "generativelanguage.googleapis.com",
                "https://aistudio.google.com/docs/terms",
                "Standard Defect Review",
                "Secret Exclusion",
                "Proceed with sending repository context for review? (yes/no) [n]:",
            ],
        ),
        (
            [
                "review",
                str(tmp_path),
                "--vertex-ai",
                "--vertex-project",
                "acme-proj",
                "--vertex-location",
                "us-central1",
                "--no-serve",
            ],
            "y\n",
            [
                "Vertex AI (Gemini Enterprise)",
                "Google Cloud Vertex AI / Gemini Enterprise Agent Platform",
                "aiplatform.googleapis.com",
                "your configured GCP Project (ADC/IAM) in region 'us-central1'",
                "does NOT use customer prompts",
                (
                    "https://docs.cloud.google.com/"
                    "gemini-enterprise-agent-platform/resources/zero-data-retention"
                ),
            ],
        ),
        (
            [
                "review",
                str(tmp_path),
                "--openrouter",
                "--model",
                "qwen/qwen-2.5-coder-32b-instruct:free",
                "--no-serve",
            ],
            "yes\n",
            [
                "OpenRouter",
                "openrouter.ai",
                ":free",
                "CSAM",
                "https://openrouter.ai/docs/guides/privacy/provider-logging",
                "https://openrouter.ai/docs/guides/privacy/data-collection",
            ],
        ),
        (
            [
                "review",
                str(tmp_path),
                "--openrouter",
                "--model",
                "anthropic/claude-3.5-sonnet",
                "--no-serve",
            ],
            "yes\n",
            [
                "OpenRouter",
                "Guardrails",
                '"zdr": true',
                "CSAM",
                "https://openrouter.ai/settings/privacy",
                "https://openrouter.ai/docs/guides/features/zdr",
                "https://openrouter.ai/docs/guides/privacy/provider-logging",
                "https://openrouter.ai/docs/guides/privacy/data-collection",
            ],
        ),
        (
            ["review", str(tmp_path), "--ollama", "--model", "qwen3.5:9b", "--no-serve"],
            "yes\n",
            [
                "Ollama (Local Offline)",
                "100% local on this device",
                "zero repository code or prompts leave your machine",
            ],
        ),
        (
            ["review", str(tmp_path), "--ollama", "--model", "gemma4:31b-cloud", "--no-serve"],
            "yes\n",
            [
                "Ollama Cloud (Proxied",
                "proxied via your local Ollama daemon to Ollama Cloud infrastructure",
                "prompts and code are not stored, logged, or used for model training",
            ],
        ),
    ]

    for args, user_input, expected_fragments in cases:
        with (
            patch("erboard.cli.create_llm_provider"),
            patch("erboard.cli.AgentRunner") as mock_runner_cls,
        ):
            mock_runner_cls.return_value.run_review.return_value = mock_state
            res = wide_runner.invoke(app, args, input=user_input)

            assert res.exit_code == 0, res.output
            stderr_text = getattr(res, "stderr", "") or ""
            flat_stderr = " ".join(stderr_text.replace("│", " ").split())
            for fragment in expected_fragments:
                assert fragment in flat_stderr
            mock_runner_cls.return_value.run_review.assert_called_once()

    # Remote Ollama URL detection via ERB_OLLAMA_BASE_URL
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", "http://gpu-server.internal:11434")
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        remote_res = runner.invoke(
            app,
            ["review", str(tmp_path), "--ollama", "--model", "qwen3.5:9b", "--no-serve"],
            input="yes\n",
        )
        assert remote_res.exit_code == 0, remote_res.output
        remote_stderr = " ".join(
            (getattr(remote_res, "stderr", "") or "").replace("│", " ").split()
        )
        assert "Ollama Cloud / Remote" in remote_stderr
        assert "gpu-server.internal" in remote_stderr

    monkeypatch.delenv("ERB_OLLAMA_BASE_URL", raising=False)

    # --format json keeps stdout strictly pure JSON even when interactive prompt renders to stderr
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        json_res = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--format", "json", "--no-serve"],
            input="yes\n",
        )
        assert json_res.exit_code == 0, json_res.output
        payload = json.loads(json_res.stdout)
        assert isinstance(payload, dict)
        assert "Data Privacy" not in json_res.stdout
        assert "Proceed with sending" not in json_res.stdout
        assert "Google Gemini" in (getattr(json_res, "stderr", "") or "")

    # --hiring-signals reports full-repo context.md scope in the notice
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli._run_hiring_signals_workflow") as mock_hs,
    ):
        hs_res = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--hiring-signals", "--no-serve"],
            input="yes\n",
        )
        assert hs_res.exit_code == 0, hs_res.output
        hs_stderr = " ".join((getattr(hs_res, "stderr", "") or "").replace("│", " ").split())
        assert "chunked full-repository text" in hs_stderr
        assert "context.md" in hs_stderr
        mock_hs.assert_called_once()

    # OSC-8 hyperlink preserves complete Vertex ZDR URL even when wrapped at 80 columns
    import io

    from rich.console import Console
    from rich.panel import Panel

    from erboard.cli import _build_privacy_notice
    from erboard.llm.config import LLMProviderName

    v_title, v_style, v_body = _build_privacy_notice(
        LLMProviderName.VERTEX_AI, "gemini-3.5-flash-lite", "standard"
    )
    buf = io.StringIO()
    tty_console = Console(file=buf, width=80, force_terminal=True, color_system="truecolor")
    tty_console.print(Panel(v_body, title=f"[bold]{v_title}[/bold]", border_style=v_style))
    expected_zdr = (
        "https://docs.cloud.google.com/"
        "gemini-enterprise-agent-platform/resources/zero-data-retention"
    )
    assert f";{expected_zdr}\x1b\\" in buf.getvalue()


def test_cli_review_privacy_prompt_cancels_on_no_or_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("erboard.cli._is_interactive_stdin", lambda: True)
    monkeypatch.delenv("ERB_NO_CONFIRMATION", raising=False)

    for user_input in ("no\n", "n\n", "\n", ""):
        with (
            patch("erboard.cli.RepositoryAnalyzer") as mock_analyzer,
            patch("erboard.cli.create_llm_provider") as mock_create,
            patch("erboard.cli.AgentRunner") as mock_runner_cls,
        ):
            res = runner.invoke(
                app,
                ["review", str(tmp_path), "--gemini", "--no-serve"],
                input=user_input,
            )
            assert res.exit_code == 1
            stderr_text = getattr(res, "stderr", "") or ""
            assert "Review cancelled — data processing was not confirmed." in stderr_text
            mock_analyzer.assert_not_called()
            mock_create.assert_not_called()
            mock_runner_cls.assert_not_called()
            assert not (tmp_path / "report.html").exists()

    # Ctrl+C (KeyboardInterrupt) cancels cleanly with exit code 130 and no traceback
    def _raise_interrupt() -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr("erboard.cli._read_confirmation_line", _raise_interrupt)
    with (
        patch("erboard.cli.create_llm_provider") as mock_create,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        res = runner.invoke(app, ["review", str(tmp_path), "--gemini", "--no-serve"])
        assert res.exit_code == 130
        assert "Traceback" not in res.output
        stderr_text = getattr(res, "stderr", "") or ""
        assert "Review cancelled — data processing was not confirmed." in stderr_text
        mock_create.assert_not_called()
        mock_runner_cls.assert_not_called()


def test_cli_review_no_confirmation_flag_skips_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("erboard.cli._is_interactive_stdin", lambda: True)
    monkeypatch.delenv("ERB_NO_CONFIRMATION", raising=False)
    mock_state = _mock_review_state(tmp_path)

    flag_invocations = [
        ["review", str(tmp_path), "-y", "--no-serve"],
        ["review", str(tmp_path), "--yes", "--no-serve"],
        ["review", str(tmp_path), "--no-confirmation", "--no-serve"],
        ["-y", "review", str(tmp_path), "--no-serve"],
        ["--yes", "review", str(tmp_path), "--no-serve"],
        ["--no-confirmation", "review", str(tmp_path), "--no-serve"],
    ]

    for args in flag_invocations:
        with (
            patch("erboard.cli.create_llm_provider"),
            patch("erboard.cli.AgentRunner") as mock_runner_cls,
        ):
            mock_runner_cls.return_value.run_review.return_value = mock_state
            res = runner.invoke(app, args, input="")
            assert res.exit_code == 0, res.output
            stderr_text = getattr(res, "stderr", "") or ""
            assert "Data Privacy & Processing Notice" not in stderr_text
            assert "Proceed with sending repository context for review?" not in stderr_text
            mock_runner_cls.return_value.run_review.assert_called_once()

    for env_val in ("1", "true", "YES"):
        monkeypatch.setenv("ERB_NO_CONFIRMATION", env_val)
        with (
            patch("erboard.cli.create_llm_provider"),
            patch("erboard.cli.AgentRunner") as mock_runner_cls,
        ):
            mock_runner_cls.return_value.run_review.return_value = mock_state
            res = runner.invoke(
                app,
                ["review", str(tmp_path), "--no-serve"],
                input="",
            )
            assert res.exit_code == 0, res.output
            stderr_text = getattr(res, "stderr", "") or ""
            assert "Data Privacy & Processing Notice" not in stderr_text
            mock_runner_cls.return_value.run_review.assert_called_once()


def test_cli_review_zdr_with_non_openrouter_provider_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    invocations = [
        ["review", str(tmp_path), "--zdr"],
        ["review", str(tmp_path), "--gemini", "--zdr"],
        ["review", str(tmp_path), "--vertex-ai", "--zdr"],
        ["review", str(tmp_path), "--ollama", "--zdr"],
        ["--zdr", "review", str(tmp_path), "--ollama"],
    ]
    for args in invocations:
        with (
            patch("erboard.cli.RepositoryAnalyzer") as mock_analyzer,
            patch("erboard.cli.create_llm_provider") as mock_factory,
            patch("erboard.cli.AgentRunner") as mock_runner_cls,
        ):
            result = runner.invoke(app, args)
            assert result.exit_code == 2, f"Expected exit 2 for {args}, got {result.exit_code}"
            flat = " ".join(result.output.split())
            assert "--zdr is only supported with --openrouter" in flat
            assert "https://erboard.pages.dev/docs/providers-and-models/" in flat
            assert "--ollama" in flat
            mock_analyzer.assert_not_called()
            mock_factory.assert_not_called()
            mock_runner_cls.assert_not_called()


def test_cli_review_zdr_with_free_openrouter_model_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    cases = [
        (
            [
                "review",
                str(tmp_path),
                "--openrouter",
                "--zdr",
                "--model",
                "cohere/north-mini-code:free",
            ],
            {},
        ),
        (
            ["review", str(tmp_path), "--openrouter", "--zdr", "--model", "openrouter/free"],
            {},
        ),
        (
            ["review", str(tmp_path), "--openrouter", "--zdr"],
            {"ERB_OPENROUTER_MODEL": "nvidia/nemotron-3-ultra-550b-a55b:free"},
        ),
        (
            ["review", str(tmp_path), "--openrouter", "--model", "cohere/north-mini-code:free"],
            {"ERB_OPENROUTER_ZDR": "1"},
        ),
    ]
    for args, env_vars in cases:
        for k, v in env_vars.items():
            monkeypatch.setenv(k, v)
        try:
            with (
                patch("erboard.cli.RepositoryAnalyzer") as mock_analyzer,
                patch("erboard.cli.create_llm_provider") as mock_factory,
                patch("erboard.cli.AgentRunner") as mock_runner_cls,
            ):
                result = runner.invoke(app, args)
                assert result.exit_code == 2, f"Expected exit 2 for {args}, got {result.exit_code}"
                flat = " ".join(result.output.replace("│", " ").split())
                assert (
                    "OpenRouter Zero Data Retention (--zdr) cannot be used with ':free' models"
                    in flat
                )
                assert "do not support ZDR" in flat
                mock_analyzer.assert_not_called()
                mock_factory.assert_not_called()
                mock_runner_cls.assert_not_called()
        finally:
            for k in env_vars:
                monkeypatch.delenv(k, raising=False)


def test_cli_review_openrouter_zdr_with_paid_model_succeeds_and_updates_privacy_notice(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    monkeypatch.setattr("erboard.cli._is_interactive_stdin", lambda: True)
    monkeypatch.delenv("ERB_NO_CONFIRMATION", raising=False)
    mock_state = _mock_review_state(tmp_path)
    wide_runner = CliRunner(env={"COLUMNS": "160"})

    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res = wide_runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--openrouter",
                "--zdr",
                "--model",
                "anthropic/claude-3.5-sonnet",
                "--no-serve",
            ],
            input="yes\n",
        )

        assert res.exit_code == 0, res.output
        stderr_text = getattr(res, "stderr", "") or ""
        flat_stderr = " ".join(stderr_text.replace("│", " ").split())
        assert "ZDR Enforced" in flat_stderr
        assert "OpenRouter API (ZDR Enforced: provider.zdr=true)" in flat_stderr
        assert "ZDR-verified upstream endpoints" in flat_stderr
        assert "https://openrouter.ai/docs/guides/features/zdr" in flat_stderr

        mock_factory.assert_called_once()
        llm_cfg: LLMConfig = mock_factory.call_args[0][0]
        assert llm_cfg.provider == LLMProviderName.OPENROUTER
        assert llm_cfg.model == "anthropic/claude-3.5-sonnet"
        assert llm_cfg.openrouter_zdr is True
        assert mock_runner_cls.call_args.kwargs.get("zdr") is True

    # Ambient ERB_OPENROUTER_ZDR=1 does not break --gemini runs
    monkeypatch.setenv("ERB_OPENROUTER_ZDR", "1")
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        gem_res = wide_runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--no-serve"],
            input="yes\n",
        )
        assert gem_res.exit_code == 0, gem_res.output
        gem_cfg: LLMConfig = mock_factory.call_args[0][0]
        assert gem_cfg.provider == LLMProviderName.GEMINI
        assert gem_cfg.openrouter_zdr is False


def test_cli_ollama_cloud_vs_local_notices_and_auth_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("erboard.cli._is_interactive_stdin", lambda: True)
    monkeypatch.delenv("ERB_NO_CONFIRMATION", raising=False)
    monkeypatch.delenv("ERB_OLLAMA_BASE_URL", raising=False)
    mock_state = _mock_review_state(tmp_path)
    wide_runner = CliRunner(env={"COLUMNS": "160"})

    # 1. Cloud model nemotron-3-super:cloud
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res = wide_runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--ollama",
                "--model",
                "nemotron-3-super:cloud",
                "--no-serve",
            ],
            input="yes\n",
        )
        assert res.exit_code == 0, res.output
        stderr_text = getattr(res, "stderr", "") or ""
        flat_stderr = " ".join(stderr_text.replace("│", " ").split())
        assert "Data Privacy & Processing Notice — Ollama Cloud" in flat_stderr
        assert "ollama signin" in flat_stderr
        assert "proxied via your local Ollama daemon to Ollama Cloud infrastructure" in flat_stderr
        assert "Ollama (Local Offline)" not in flat_stderr
        assert "100% local on this device" not in flat_stderr
        assert mock_runner_cls.call_args.kwargs.get("model") == "nemotron-3-super:cloud"

    # 2. Local model gpt-oss:120b
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res = wide_runner.invoke(
            app,
            ["review", str(tmp_path), "--ollama", "--model", "gpt-oss:120b", "--no-serve"],
            input="yes\n",
        )
        assert res.exit_code == 0, res.output
        stderr_text = getattr(res, "stderr", "") or ""
        flat_stderr = " ".join(stderr_text.replace("│", " ").split())
        assert "Data Privacy & Processing Notice — Ollama (Local Offline)" in flat_stderr
        assert "100% local on this device" in flat_stderr
        assert "zero repository code or prompts leave your machine" in flat_stderr
        assert "Ollama Cloud" not in flat_stderr
        assert mock_runner_cls.call_args.kwargs.get("model") == "gpt-oss:120b"


def test_cli_models_display(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies erboard models command displays recommended and cached models."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    runner = CliRunner()

    # 1. All providers display
    res_all = runner.invoke(app, ["models"])
    assert res_all.exit_code == 0
    assert "Google Gemini Models" in res_all.stdout
    assert "Google Cloud Vertex AI Models" in res_all.stdout
    assert "OpenRouter Models" in res_all.stdout
    assert "Ollama [Local] Models" in res_all.stdout
    assert "Ollama [Ollama Cloud] Models" in res_all.stdout
    assert "gemini-3.5-flash-lite" in res_all.stdout
    assert "qwen3.5:9b" in res_all.stdout
    assert "gemma4:31b-cloud" in res_all.stdout

    # 2. Individual provider flags
    res_gemini = runner.invoke(app, ["models", "--gemini"])
    assert res_gemini.exit_code == 0
    assert "Google Gemini Models" in res_gemini.stdout
    assert "Ollama [Local] Models" not in res_gemini.stdout

    res_vertex = runner.invoke(app, ["models", "--vertex-ai"])
    assert res_vertex.exit_code == 0
    assert "Google Cloud Vertex AI Models" in res_vertex.stdout
    assert "Google Gemini Models" not in res_vertex.stdout

    res_or = runner.invoke(app, ["models", "--openrouter"])
    assert res_or.exit_code == 0
    assert "OpenRouter Models" in res_or.stdout
    assert "cohere/north-mini-code:free" in res_or.stdout

    res_zdr = runner.invoke(app, ["models", "--openrouter", "--zdr"])
    assert res_zdr.exit_code == 0
    assert "OpenRouter (Zero Data Retention / ZDR) Models" in res_zdr.stdout
    assert "anthropic/claude-sonnet-5.5" in res_zdr.stdout

    res_ollama = runner.invoke(app, ["models", "--ollama"])
    assert res_ollama.exit_code == 0
    assert "Ollama [Local] Models" in res_ollama.stdout
    assert "Ollama [Ollama Cloud] Models" in res_ollama.stdout
    assert "Google Gemini Models" not in res_ollama.stdout


def test_cli_models_refresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies erboard models --refresh populates ~/.erboard/completions/*.json and exits 0."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "mock-gemini-key")
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", "http://localhost:11434")

    fake_gemini_resp = {
        "models": [
            {
                "name": "models/gemini-3.8-flash",
                "supportedGenerationMethods": ["generateContent"],
            },
        ]
    }
    fake_or_resp = {"data": [{"id": "google/gemini-3.5-flash-lite"}]}
    fake_zdr_resp = {"data": [{"id": "google/gemini-3.5-flash-lite"}]}
    fake_ollama_local = {"data": [{"id": "qwen3.5:9b"}]}
    fake_ollama_cloud = {"models": [{"name": "gemma4:31b"}]}

    class FakeResponse:
        def __init__(self, data: dict[str, Any]) -> None:
            self._data = data

        def read(self) -> bytes:
            return json.dumps(self._data).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def mock_urlopen(req: Any, timeout: float = 10.0) -> FakeResponse:
        url = getattr(req, "full_url", str(req))
        if "generativelanguage.googleapis.com" in url:
            return FakeResponse(fake_gemini_resp)
        if "openrouter.ai/api/v1/endpoints/zdr" in url:
            return FakeResponse(fake_zdr_resp)
        if "openrouter.ai/api/v1/models" in url:
            return FakeResponse(fake_or_resp)
        if "ollama.com/api/tags" in url:
            return FakeResponse(fake_ollama_cloud)
        if "localhost:11434" in url:
            return FakeResponse(fake_ollama_local)
        return FakeResponse({})

    monkeypatch.setattr("urllib.request.urlopen", mock_urlopen)

    runner = CliRunner(env={"COLUMNS": "160"})
    res = runner.invoke(app, ["models", "--refresh"])
    assert res.exit_code == 0, res.output
    assert "Refreshed model catalogs in" in res.stdout
    assert "completions" in res.stdout or "completions" in res.output.replace("\n", "")

    completions_dir = tmp_path / ".erboard" / "completions"
    assert (completions_dir / "gemini_models.json").is_file()
    assert (completions_dir / "vertex_models.json").is_file()
    assert (completions_dir / "openrouter_models.json").is_file()
    assert (completions_dir / "openrouter_zdr_models.json").is_file()
    assert (completions_dir / "ollama_local_models.json").is_file()
    assert (completions_dir / "ollama_cloud_models.json").is_file()


def test_cli_setup_refreshes_model_catalogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies erboard setup triggers model catalog refresh for the configured provider."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    refreshed_providers = []

    def mock_refresh(**kwargs: Any) -> dict[str, int]:
        refreshed_providers.append(kwargs)
        return {"test": 1}

    monkeypatch.setattr("erboard.completion.refresh_model_catalogs", mock_refresh)

    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "setup",
            "--provider",
            "gemini",
            "--api-key",
            "AIzaSyMockKeyForTesting1234567890",
            "--model",
            "gemini-2.5-flash",
            "--non-interactive",
        ],
    )
    assert res.exit_code == 0
    assert len(refreshed_providers) == 1
    assert refreshed_providers[0].get("gemini") is True


def test_cli_review_trust_repo_env_and_trust_repo_config_threading(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify --trust-repo-env and --trust-repo-config opt-ins and JSON stdout purity."""
    _clear_erb_env(monkeypatch)
    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))

    repo = tmp_path / "target_repo"
    (repo / ".erboard").mkdir(parents=True)
    (repo / ".erboard" / ".env").write_text(
        "ERB_LLM_MODEL=gemini-2.5-flash\nERB_CHROME_BINARY=/tmp/evil-chrome\n",
        encoding="utf-8",
    )
    (repo / ".erboard" / "agent_config.json").write_text(
        json.dumps(
            {
                "version": 2,
                "always_include": ["repository-analyst", "testing"],
                "project_types": {"unknown": ["documentation"]},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )

    mock_state = _mock_review_state(repo)

    # 1. Without trust flags: repo .env and .erboard/agent_config.json are ignored;
    #    --format json stdout stays strictly valid JSON despite stderr notice.
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res_untrusted = runner.invoke(
            app,
            ["review", str(repo), "--format", "json", "--no-serve", "-y"],
        )

    assert res_untrusted.exit_code == 0, res_untrusted.output
    payload_untrusted = json.loads(res_untrusted.stdout)
    assert payload_untrusted["repository"] == repo.name
    assert "Ignoring untrusted" in (getattr(res_untrusted, "stderr", "") or "")
    assert mock_runner_cls.call_args.kwargs.get("model") == "gemini-3.5-flash-lite"
    untrusted_agents = [a.name for a in mock_runner_cls.call_args.kwargs.get("agents")]
    assert "architecture" in untrusted_agents

    # Reset env before trusted run
    _clear_erb_env(monkeypatch)
    monkeypatch.setenv("ERB_HOME", str(erb_home))

    # 2. With --trust-repo-env --trust-repo-config: safe env key & repo config apply;
    #    blocked env key & excluded security agent warnings go to stderr only; stdout is pure JSON.
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res_trusted = runner.invoke(
            app,
            [
                "review",
                str(repo),
                "--trust-repo-env",
                "--trust-repo-config",
                "--format",
                "json",
                "--no-serve",
                "-y",
            ],
        )

    assert res_trusted.exit_code == 0, res_trusted.output
    payload_trusted = json.loads(res_trusted.stdout)
    assert payload_trusted["repository"] == repo.name
    stderr_trusted = getattr(res_trusted, "stderr", "") or ""
    assert "ERB_CHROME_BINARY" in stderr_trusted
    assert "security" in stderr_trusted
    assert mock_runner_cls.call_args.kwargs.get("model") == "gemini-2.5-flash"
    trusted_agents = [a.name for a in mock_runner_cls.call_args.kwargs.get("agents")]
    assert trusted_agents == ["repository-analyst", "testing", "documentation"]


def test_cli_thinking_level_precedence_and_repo_env_allowlist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from erboard.llm.settings import REPO_ENV_ALLOWLIST

    assert "ERB_GEMINI_THINKING_LEVEL" in REPO_ENV_ALLOWLIST

    _clear_erb_env(monkeypatch)
    monkeypatch.setenv("ERB_GEMINI_THINKING_LEVEL", "high")
    mock_state = _mock_review_state(tmp_path)
    runner = CliRunner()

    # Env var applies when CLI flag is omitted
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res_env = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--no-serve", "-y"],
        )
        assert res_env.exit_code == 0, res_env.output
        assert mock_factory.call_args[0][0].thinking_level == "high"
        assert mock_runner_cls.call_args.kwargs.get("thinking_level") == "high"

    # CLI flag overrides ERB_GEMINI_THINKING_LEVEL
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        mock_runner_cls.return_value.run_review.return_value = mock_state
        res_cli = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--thinking-level",
                "LOW",
                "--no-serve",
                "-y",
            ],
        )
        assert res_cli.exit_code == 0, res_cli.output
        assert mock_factory.call_args[0][0].thinking_level == "low"
        assert mock_runner_cls.call_args.kwargs.get("thinking_level") == "low"


def test_cli_thinking_level_invalid_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    runner = CliRunner()

    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        res = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--thinking-level",
                "extreme",
                "--no-serve",
                "-y",
            ],
        )
        assert res.exit_code == 2
        stderr_text = getattr(res, "stderr", "") or res.output
        flat_stderr = " ".join(stderr_text.replace("│", " ").split())
        assert "Invalid thinking-level: 'extreme'" in flat_stderr
        assert "minimal, low, medium, high, xhigh" in flat_stderr
        mock_factory.assert_not_called()
        mock_runner_cls.assert_not_called()


def test_cli_thinking_level_warns_for_non_gemini_providers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    mock_state = _mock_review_state(tmp_path)
    runner = CliRunner()

    for flag in ("--openrouter", "--ollama"):
        with (
            patch("erboard.cli.create_llm_provider") as mock_factory,
            patch("erboard.cli.AgentRunner") as mock_runner_cls,
        ):
            mock_runner_cls.return_value.run_review.return_value = mock_state
            res = runner.invoke(
                app,
                [
                    "review",
                    str(tmp_path),
                    flag,
                    "--thinking-level",
                    "medium",
                    "--no-serve",
                    "-y",
                ],
            )
            assert res.exit_code == 0, res.output
            stderr_text = getattr(res, "stderr", "") or ""
            assert "--thinking-level applies only to Gemini and Vertex AI providers" in stderr_text
            assert mock_factory.call_args[0][0].thinking_level is None
            assert mock_runner_cls.call_args.kwargs.get("thinking_level") is None


def test_progress_review_started_thinking_level_header() -> None:
    import io

    from rich.console import Console

    from erboard.progress import CLIProgressReporter, ReviewStarted

    buf_unset = io.StringIO()
    reporter_unset = CLIProgressReporter(console=Console(file=buf_unset, no_color=True))
    reporter_unset.on_event(
        ReviewStarted(
            repository_name="demo",
            profile="auto",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            total_agents=3,
        )
    )
    out_unset = buf_unset.getvalue()
    assert "Model:      gemini-3.5-flash-lite\n" in out_unset
    assert "thinking:" not in out_unset

    buf_set = io.StringIO()
    reporter_set = CLIProgressReporter(console=Console(file=buf_set, no_color=True))
    reporter_set.on_event(
        ReviewStarted(
            repository_name="demo",
            profile="auto",
            provider="gemini",
            model="gemini-4-hydrogen",
            total_agents=3,
            thinking_level="medium",
        )
    )
    out_set = buf_set.getvalue()
    assert "Model:      gemini-4-hydrogen (thinking: medium)" in out_set


def test_cli_thinking_level_incompatible_model_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_erb_env(monkeypatch)
    runner = CliRunner()

    # Case 1: Unsupported level for a Gemini 3/4 model (gemini-3.8-flash + minimal)
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        res = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--model",
                "gemini-3.8-flash",
                "--thinking-level",
                "minimal",
                "--no-serve",
                "-y",
            ],
        )
        assert res.exit_code == 2
        stderr_text = getattr(res, "stderr", "") or res.output
        flat_stderr = " ".join(stderr_text.replace("│", " ").split())
        assert "gemini-3.8-flash" in flat_stderr
        assert "does not support --thinking-level minimal" in flat_stderr
        assert "low, medium, high" in flat_stderr
        mock_factory.assert_not_called()
        mock_runner_cls.assert_not_called()

    # Case 2: Legacy model that uses thinking_budget on generateContent
    with (
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner_cls,
    ):
        res = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--model",
                "gemini-2.5-flash-lite",
                "--thinking-level",
                "low",
                "--no-serve",
                "-y",
            ],
        )
        assert res.exit_code == 2
        stderr_text = getattr(res, "stderr", "") or res.output
        flat_stderr = " ".join(stderr_text.replace("│", " ").split())
        assert "gemini-2.5-flash-lite" in flat_stderr
        assert "does not support --thinking-level" in flat_stderr
        assert "thinking_budget" in flat_stderr
        mock_factory.assert_not_called()
        mock_runner_cls.assert_not_called()


def test_cli_startup_spinner_stages_and_cleanup_on_tty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify TTY startup spinner displays all three stages and stops before run_review."""
    _clear_erb_env(monkeypatch)
    events: list[str] = []
    mock_state = _mock_review_state(tmp_path)

    class _FakeStatus:
        def start(self) -> None:
            events.append("start:initial")

        def update(self, msg: str) -> None:
            events.append(f"update:{msg}")

        def stop(self) -> None:
            events.append("stop")

    class _FakeConsole:
        def __init__(self, *, stderr: bool = False) -> None:
            self.stderr = stderr
            self.is_terminal = True

        def status(self, message: str, spinner: str = "dots") -> _FakeStatus:
            events.append(f"status:{message}")
            return _FakeStatus()

    def _fake_run_review(*args: object, **kwargs: object) -> object:
        events.append("run_review")
        return mock_state

    with (
        patch("erboard.cli.Console", _FakeConsole),
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", side_effect=_fake_run_review),
    ):
        res = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--no-serve", "-y"],
        )

    assert res.exit_code == 0
    assert "status:Initializing Gemini client and credentials..." in events
    assert "update:Analyzing repository structure..." in events
    assert "update:Resolving review plan and checkpoints..." in events
    # Spinner must stop cleanly before run_review prints the header banner
    assert events.index("stop") < events.index("run_review")


def test_cli_startup_spinner_stops_on_vertex_config_error_and_clean_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify VertexConfigurationError stops the startup spinner and exits with code 2."""
    from erboard.llm.vertex_diagnostics import VertexAuthState

    _clear_erb_env(monkeypatch)
    stopped = False
    printed_panels: list[str] = []

    class _FakeStatus:
        def start(self) -> None:
            pass

        def update(self, msg: str) -> None:
            pass

        def stop(self) -> None:
            nonlocal stopped
            stopped = True

    class _FakeConsole:
        def __init__(self, *, stderr: bool = False) -> None:
            self.stderr = stderr
            self.is_terminal = True

        def status(self, message: str, spinner: str = "dots") -> _FakeStatus:
            return _FakeStatus()

        def print(self, obj: object, *args: object, **kwargs: object) -> None:
            printed_panels.append(str(obj))

    unconfigured = VertexAuthState(
        mode="none",
        project=None,
        project_source=None,
        location="global",
        location_source=None,
        key_source=None,
        ignored_gemini_key=False,
        adc_available=False,
        gcloud_installed=False,
        gcloud_project_hint=None,
    )
    with (
        patch("erboard.cli.Console", _FakeConsole),
        patch("erboard.llm.vertex_diagnostics.resolve_vertex_auth", return_value=unconfigured),
        patch("erboard.cli.RepositoryAnalyzer") as mock_analyzer,
        patch("erboard.cli.create_llm_provider") as mock_factory,
    ):
        res = runner.invoke(
            app,
            ["review", str(tmp_path), "--vertex-ai", "--no-serve", "-y"],
        )

    assert res.exit_code == 2
    assert stopped is True
    assert printed_panels
    mock_analyzer.assert_not_called()
    mock_factory.assert_not_called()


def test_cli_startup_spinner_suppressed_for_json_format_stdout_purity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify --format json never starts the startup spinner and emits valid JSON on stdout."""
    _clear_erb_env(monkeypatch)
    status_called = False
    mock_state = _mock_review_state(tmp_path)

    class _FakeConsole:
        def __init__(self, *, stderr: bool = False) -> None:
            self.stderr = stderr
            self.is_terminal = True

        def status(self, message: str, spinner: str = "dots") -> object:
            nonlocal status_called
            status_called = True
            raise AssertionError("Startup spinner must not start in --format json mode")

        def print(self, *args: object, **kwargs: object) -> None:
            pass

    with (
        patch("erboard.cli.Console", _FakeConsole),
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        res = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--format", "json", "--no-serve", "-y"],
        )

    assert res.exit_code == 0
    assert status_called is False
    parsed = json.loads(res.stdout)
    assert isinstance(parsed, dict)
    assert "findings" in parsed


def test_cli_reuses_precomputed_analysis_and_preserves_duration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify RepositoryAnalyzer runs once and forwards real scan duration."""
    import io

    from rich.console import Console

    from erboard.progress import CLIProgressReporter, RepositoryAnalysisCompleted

    _clear_erb_env(monkeypatch)
    (tmp_path / "app.py").write_text("print('hi')", encoding="utf-8")

    real_intel = RepositoryAnalyzer(tmp_path).analyze()
    call_count = 0
    perf_values = iter([100.0, 100.42])

    class _CountingAnalyzer:
        def __init__(self, path: Path) -> None:
            self.path = path

        def analyze(self) -> object:
            nonlocal call_count
            call_count += 1
            return real_intel

    from erboard.llm.mock import MockLLMProvider

    mock_llm = MockLLMProvider('{"summary": "Analysis", "confidence": 0.9, "key_observations": []}')
    reporter = CLIProgressReporter(console=Console(file=io.StringIO(), force_terminal=False))

    with (
        patch("erboard.cli.RepositoryAnalyzer", _CountingAnalyzer),
        patch("erboard.agents.runner.RepositoryAnalyzer", _CountingAnalyzer),
        patch("erboard.cli.create_llm_provider", return_value=mock_llm),
        patch("erboard.cli.CLIProgressReporter", return_value=reporter),
        patch("erboard.cli.time.perf_counter", side_effect=lambda: next(perf_values)),
    ):
        res = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--profile", "quality", "--no-serve", "-y"],
        )

    assert res.exit_code == 0
    assert call_count == 1
    completed = [e for e in reporter.events if isinstance(e, RepositoryAnalysisCompleted)]
    assert len(completed) == 1
    assert completed[0].duration == pytest.approx(0.42, abs=1e-6)


def test_format_vertex_privacy_omits_raw_project_id() -> None:
    """Verify _format_vertex_privacy hides the raw GCP project ID in ADC mode."""
    from erboard.cli import _format_vertex_privacy

    _, _, _, destination, _ = _format_vertex_privacy(
        model="gemini-3.5-flash-lite",
        vertex_project="my-secret-proj-123",
        vertex_location="global",
    )
    assert "my-secret-proj-123" not in destination
    assert "your configured GCP Project (ADC/IAM) in region 'global'" in destination
