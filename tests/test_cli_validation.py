from __future__ import annotations

import json
import socket
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

import erboard
from erboard.cli import app
from erboard.cli_validation import (
    CommandReplacement,
    reconstruct_command,
    redact_sensitive_args,
    validate_review_command,
)
from erboard.policy.models import FailureThreshold
from erboard.reporting.models import OutputFormat
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.execution import AgentExecutionStatus, ReviewExecution
from erboard.review.state import ReviewState

runner = CliRunner()


def _flat(text: str) -> str:
    return " ".join(text.replace("│", " ").replace("╭", " ").replace("╰", " ").split())


def _mock_review_state(repository_path: Path) -> ReviewState:
    now = datetime.now(UTC)
    intelligence = RepositoryAnalyzer(repository_path).analyze()
    state = ReviewState(repository=intelligence)
    state.execution = ReviewExecution(
        repository_name=state.repository.repository_name,
        repository_path=str(repository_path),
        provider="gemini",
        model="gemini-3.5-flash-lite",
        started_at=now,
        completed_at=now,
        duration_ms=10.0,
        status=AgentExecutionStatus.COMPLETED,
    )
    return state


_ERB_ENV_KEYS = (
    "ERB_LLM_PROVIDER",
    "ERB_LLM_MODEL",
    "ERB_GEMINI_API_KEY",
    "ERB_GEMINI_MODEL",
    "ERB_GEMINI_THINKING_LEVEL",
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
    "GOOGLE_APPLICATION_CREDENTIALS",
)


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _ERB_ENV_KEYS:
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key, raising=False)


# ---------------------------------------------------------------------------
# Parse-Layer Typo Interception (ERBoardGroup)
# ---------------------------------------------------------------------------


def test_parse_unknown_option_suggests_profile_and_corrected_command(tmp_path: Path) -> None:
    result = runner.invoke(app, ["review", str(tmp_path), "--profle", "security"])

    assert result.exit_code == 2
    assert result.stdout == ""
    flat_err = _flat(result.stderr)
    assert "Command Error" in flat_err
    assert "--profle" in flat_err
    assert "--profile" in flat_err
    assert "Did you mean:" in flat_err
    assert f"erboard review {tmp_path} --profile security" in flat_err


def test_parse_unknown_option_think_level_suggests_thinking_level(tmp_path: Path) -> None:
    result = runner.invoke(app, ["review", str(tmp_path), "--think-level=high"])

    assert result.exit_code == 2
    assert result.stdout == ""
    flat_err = _flat(result.stderr)
    assert "--thinking-level" in flat_err
    assert f"erboard review {tmp_path} --thinking-level=high" in flat_err


def test_parse_unknown_subcommand_suggests_review(tmp_path: Path) -> None:
    result = runner.invoke(app, ["reveiw", str(tmp_path)])

    assert result.exit_code == 2
    assert result.stdout == ""
    flat_err = _flat(result.stderr)
    assert "No such command 'reveiw'" in flat_err
    assert "review" in flat_err
    assert f"erboard review {tmp_path}" in flat_err


def test_parse_invalid_choice_format_suggests_match_and_lists_choices(tmp_path: Path) -> None:
    result = runner.invoke(app, ["review", str(tmp_path), "--format", "jso"])

    assert result.exit_code == 2
    assert result.stdout == ""
    flat_err = _flat(result.stderr)
    assert "Invalid value for '--format'" in flat_err
    assert "json" in flat_err
    assert "terminal" in flat_err
    assert "text" in flat_err
    assert f"erboard review {tmp_path} --format json" in flat_err


def test_parse_invalid_choice_fail_on_suggests_match(tmp_path: Path) -> None:
    result = runner.invoke(app, ["review", str(tmp_path), "--fail-on", "critcal"])

    assert result.exit_code == 2
    assert result.stdout == ""
    flat_err = _flat(result.stderr)
    assert "Invalid value for '--fail-on'" in flat_err
    assert "critical" in flat_err
    assert f"erboard review {tmp_path} --fail-on critical" in flat_err


def test_parse_missing_required_repository_argument() -> None:
    result = runner.invoke(app, ["review"])

    assert result.exit_code == 2
    assert result.stdout == ""
    flat_err = _flat(result.stderr)
    assert "Missing argument" in flat_err
    assert "repository" in flat_err.lower()
    assert "erboard review ." in flat_err


def test_parse_error_redacts_sensitive_flag_values(tmp_path: Path) -> None:
    secret = "AQ.super-secret-vertex-token-9999"
    redacted = redact_sensitive_args(["setup", "--api-key", secret, "--providr", "vertex-ai"])
    assert secret not in redacted
    assert "<REDACTED>" in redacted

    cmd = reconstruct_command(
        "erboard",
        ["setup", "--api-key", secret, "--providr", "vertex-ai"],
        [
            CommandReplacement(
                option="--providr",
                old_value="--providr",
                new_value="--provider",
                is_option_name=True,
            )
        ],
    )
    assert cmd is not None
    assert secret not in cmd
    assert "--api-key '<REDACTED>'" in cmd or "--api-key <REDACTED>" in cmd
    assert "--provider vertex-ai" in cmd

    # End-to-end check on CLI parse error panel
    result = runner.invoke(app, ["setup", "--api-key", secret, "--providr", "vertex-ai"])
    assert result.exit_code == 2
    assert result.stdout == ""
    assert secret not in result.stderr
    assert "<REDACTED>" in _flat(result.stderr)


def test_help_and_version_unchanged() -> None:
    help_res = runner.invoke(app, ["--help"])
    assert help_res.exit_code == 0
    assert "ERBoard (Engineering Review Board)" in help_res.stdout

    rev_help = runner.invoke(app, ["review", "--help"])
    assert rev_help.exit_code == 0
    assert "--profile" in rev_help.stdout

    ver_res = runner.invoke(app, ["version"])
    assert ver_res.exit_code == 0
    assert f"ERBoard (Engineering Review Board) {erboard.__version__}" in ver_res.stdout


# ---------------------------------------------------------------------------
# Unified Aggregated Pre-Flight Validator
# ---------------------------------------------------------------------------


def test_preflight_aggregates_multiple_errors_before_privacy_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    with (
        patch("erboard.cli._confirm_data_processing") as mock_confirm,
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.cli.AgentRunner") as mock_runner,
    ):
        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "securty",
                "--skip",
                "securty",
                "--thinking-level",
                "ultra",
                "--format",
                "json",
            ],
        )

    assert result.exit_code == 2
    assert result.stdout == ""
    mock_confirm.assert_not_called()
    mock_factory.assert_not_called()
    mock_runner.assert_not_called()

    flat_err = _flat(result.stderr)
    assert "Found 3 validation errors:" in flat_err
    assert "1." in flat_err
    assert "2." in flat_err
    assert "3." in flat_err
    assert "securty" in flat_err
    assert "security" in flat_err
    assert "Invalid thinking-level: 'ultra'" in flat_err
    assert "minimal, low, medium, high, xhigh" in flat_err
    assert f"erboard review {tmp_path} --profile security --skip security" in flat_err


def test_preflight_multi_error_auto_substitutes_all_fuzzy_matches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    with patch("erboard.cli._confirm_data_processing") as mock_confirm:
        result = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--profile",
                "qualit",
                "--skip",
                "architecture,securty",
                "--thinking-level",
                "hig",
            ],
        )

    assert result.exit_code == 2
    assert result.stdout == ""
    mock_confirm.assert_not_called()
    flat_err = _flat(result.stderr)
    assert "Found 3 validation errors:" in flat_err
    assert (
        f"erboard review {tmp_path} --profile quality --skip architecture,security "
        "--thinking-level high"
    ) in flat_err


def test_preflight_missing_repo_and_flags_aggregated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    missing = tmp_path / "does-not-exist"
    with patch("erboard.cli._confirm_data_processing") as mock_confirm:
        result = runner.invoke(
            app,
            ["review", str(missing), "--profile", "securty"],
        )

    assert result.exit_code == 2
    assert result.stdout == ""
    mock_confirm.assert_not_called()
    flat_err = _flat(result.stderr)
    assert "Found 2 validation errors:" in flat_err
    assert "Repository directory does not exist" in flat_err
    assert "Unknown review profile 'securty'" in flat_err


def test_preflight_non_directory_repo_path_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    file_path = tmp_path / "README.md"
    file_path.write_text("hello\n", encoding="utf-8")
    with patch("erboard.cli._confirm_data_processing") as mock_confirm:
        result = runner.invoke(app, ["review", str(file_path)])

    assert result.exit_code == 2
    assert result.stdout == ""
    mock_confirm.assert_not_called()
    assert "not a directory" in _flat(result.stderr)


def test_preflight_invalid_agent_config_path_and_malformed_json_before_confirm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    missing_cfg = tmp_path / "missing_agents.json"
    with patch("erboard.cli._confirm_data_processing") as mock_confirm:
        res_missing = runner.invoke(
            app,
            ["review", str(tmp_path), "--agent-config", str(missing_cfg)],
        )
    assert res_missing.exit_code == 2
    assert res_missing.stdout == ""
    mock_confirm.assert_not_called()
    assert "does not exist" in _flat(res_missing.stderr)

    bad_json = tmp_path / "bad_agents.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with patch("erboard.cli._confirm_data_processing") as mock_confirm:
        res_bad = runner.invoke(
            app,
            ["review", str(tmp_path), "--agent-config", str(bad_json)],
        )
    assert res_bad.exit_code == 2
    assert res_bad.stdout == ""
    mock_confirm.assert_not_called()
    assert "Invalid JSON" in _flat(res_bad.stderr)


def test_preflight_non_interactive_missing_credentials_and_vertex(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)

    # Gemini missing key caught before privacy confirmation
    with (
        patch("erboard.cli._confirm_data_processing") as mock_confirm,
        patch("erboard.cli.create_llm_provider") as mock_factory,
    ):
        res_gem = runner.invoke(app, ["review", str(tmp_path), "--gemini", "--no-serve"])
    assert res_gem.exit_code == 2
    assert res_gem.stdout == ""
    mock_confirm.assert_not_called()
    mock_factory.assert_not_called()
    assert "ERB_GEMINI_API_KEY" in _flat(res_gem.stderr)

    # Vertex unconfigured caught before privacy confirmation with existing panel formatting
    with (
        patch("erboard.cli._confirm_data_processing") as mock_confirm,
        patch("erboard.cli.create_llm_provider") as mock_factory,
        patch("erboard.llm.vertex_diagnostics.check_adc_available") as mock_adc,
        patch("erboard.llm.vertex_diagnostics.get_gcloud_project_hint") as mock_gcloud,
    ):
        res_vx = runner.invoke(app, ["review", str(tmp_path), "--vertex-ai", "--no-serve"])
    assert res_vx.exit_code == 2
    assert res_vx.stdout == ""
    mock_confirm.assert_not_called()
    mock_factory.assert_not_called()
    mock_adc.assert_not_called()
    mock_gcloud.assert_not_called()
    flat_vx = _flat(res_vx.stderr)
    assert "Vertex AI Configuration Error" in flat_vx
    assert "Vertex AI is not configured" in flat_vx

    # Combined error: bad --skip + unconfigured Vertex AI in one panel
    with patch("erboard.cli._confirm_data_processing") as mock_confirm:
        res_combo = runner.invoke(
            app,
            ["review", str(tmp_path), "--vertex-ai", "--skip", "securty", "--no-serve"],
        )
    assert res_combo.exit_code == 2
    assert res_combo.stdout == ""
    mock_confirm.assert_not_called()
    flat_combo = _flat(res_combo.stderr)
    assert "Found 2 validation errors:" in flat_combo
    assert "securty" in flat_combo
    assert "Vertex AI is not configured" in flat_combo


def test_preflight_happy_path_silent_and_json_stdout_pure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "test-key-1234")
    mock_state = _mock_review_state(tmp_path)

    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        res_term = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--no-serve", "-y"],
        )
    assert res_term.exit_code == 0, res_term.output
    assert "Validating command" not in res_term.output
    assert "Command Validation Complete" not in res_term.output

    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
    ):
        res_json = runner.invoke(
            app,
            ["review", str(tmp_path), "--gemini", "--format", "json", "--no-serve", "-y"],
        )
    assert res_json.exit_code == 0, res_json.output
    assert "Validating command" not in res_json.stderr
    assert "Command Validation Complete" not in res_json.stderr
    payload = json.loads(res_json.stdout)
    assert payload["repository"] == tmp_path.name


def test_preflight_reuses_agent_config_loader_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "test-key-1234")
    cfg_file = tmp_path / "custom_agents.json"
    cfg_file.write_text(
        json.dumps(
            {
                "version": 2,
                "always_include": ["repository-analyst", "security"],
                "project_types": {"unknown": ["testing"]},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )
    mock_state = _mock_review_state(tmp_path)

    from erboard.review.agent_config import AgentConfigLoader

    real_load = AgentConfigLoader.load
    with (
        patch("erboard.cli.create_llm_provider"),
        patch("erboard.cli.AgentRunner.run_review", return_value=mock_state),
        patch.object(AgentConfigLoader, "load", autospec=True, side_effect=real_load) as mock_load,
    ):
        res = runner.invoke(
            app,
            [
                "review",
                str(tmp_path),
                "--gemini",
                "--agent-config",
                str(cfg_file),
                "--no-serve",
                "-y",
            ],
        )

    assert res.exit_code == 0, res.output
    mock_load.assert_called_once()


def test_preflight_makes_zero_network_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    def _forbid_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("Pre-flight validation must not make network calls")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    # Check direct validator with credentials enabled on every provider
    for prov in ("gemini", "openrouter", "vertex-ai", "ollama"):
        from erboard.llm.config import LLMProviderName

        res = validate_review_command(
            repository=tmp_path,
            format=OutputFormat.TERMINAL,
            fail_on=FailureThreshold.NONE,
            output=None,
            provider=LLMProviderName(prov),
            vertex_project=None,
            vertex_location=None,
            zdr=False,
            model=None,
            thinking_level="ultra",
            profile=["securty"],
            skip=["securty"],
            agent_config=None,
            trust_repo_env=False,
            trust_repo_config=False,
            serve=False,
            refresh_ui=False,
            include_hiring_signals=False,
            debug=False,
            check_credentials=True,
        )
        assert not res.ok


# ---------------------------------------------------------------------------
# Regression Tests: Duplicate Options, Skippable List, Placeholders, Cutoff
# ---------------------------------------------------------------------------


def test_parse_duplicate_non_repeatable_option_removed_not_duplicated() -> None:
    # Bare typo next to bare existing flag -> single flag
    res_bare = runner.invoke(app, ["review", ".", "--modl", "--model"])
    assert res_bare.exit_code == 2
    assert res_bare.stdout == ""
    flat_bare = _flat(res_bare.stderr)
    assert "Remove '--modl' (you already passed '--model')" in flat_bare
    assert "Suggested command: erboard review . --model" in flat_bare
    assert "--model --model" not in flat_bare

    # Bare typo next to existing flag with value -> single flag + value
    res_val = runner.invoke(app, ["review", ".", "--modl", "--model", "gemini-3.5-flash-lite"])
    assert res_val.exit_code == 2
    assert res_val.stdout == ""
    flat_val = _flat(res_val.stderr)
    assert "Remove '--modl' (you already passed '--model')" in flat_val
    assert "erboard review . --model gemini-3.5-flash-lite" in flat_val
    assert "--model --model" not in flat_val

    # Typo with =val next to bare existing flag -> preserve one clean --model <val>
    res_eq = runner.invoke(app, ["review", ".", "--modl=gemini-3.5-flash-lite", "--model"])
    assert res_eq.exit_code == 2
    assert res_eq.stdout == ""
    flat_eq = _flat(res_eq.stderr)
    assert "Remove '--modl' (you already passed '--model')" in flat_eq
    assert "erboard review . --model gemini-3.5-flash-lite" in flat_eq
    assert "--model --model" not in flat_eq

    # Repeatable option (--profile) still substitutes instead of removing
    res_rep = runner.invoke(app, ["review", ".", "--profle", "security", "--profile", "quality"])
    assert res_rep.exit_code == 2
    assert res_rep.stdout == ""
    flat_rep = _flat(res_rep.stderr)
    assert "erboard review . --profile security --profile quality" in flat_rep


def test_parse_duplicate_alias_option_detected() -> None:
    res = runner.invoke(app, ["review", ".", "--formt", "--output-format", "json"])
    assert res.exit_code == 2
    assert res.stdout == ""
    flat_err = _flat(res.stderr)
    assert "Remove '--formt' (you already passed '--output-format')" in flat_err
    assert "erboard review . --output-format json" in flat_err


def test_skip_validation_excludes_repository_analyst_from_valid_agents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    res = runner.invoke(app, ["review", str(tmp_path), "--skip", "securty"])
    assert res.exit_code == 2
    assert res.stdout == ""
    flat_err = _flat(res.stderr)
    assert "Valid agents are:" in flat_err
    assert "repository-analyst" not in flat_err
    assert "security" in flat_err


def test_preflight_unfixable_placeholders_consistent_and_unquoted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    missing_dir = tmp_path / "missing repo"
    res = runner.invoke(
        app,
        [
            "review",
            str(missing_dir),
            "--profile",
            "zzzzzz",
            "--skip",
            "securty",
            "--thinking-level",
            "ultra",
        ],
    )
    assert res.exit_code == 2
    assert res.stdout == ""
    flat_err = _flat(res.stderr)
    assert "Found 4 validation errors:" in flat_err
    assert (
        "erboard review <repo-path> --profile <profile> --skip security --thinking-level <level>"
    ) in flat_err
    assert "'<repo-path>'" not in flat_err
    assert "'<profile>'" not in flat_err
    assert "'<level>'" not in flat_err

    # Real user args with spaces remain safely shell-quoted
    cmd = reconstruct_command(
        "erboard",
        ["review", "/tmp/my repo", "--profile", "zzzzzz", "--skip", "securty"],
        [
            CommandReplacement(
                option="--profile",
                old_value="zzzzzz",
                new_value="<profile>",
                is_placeholder=True,
            ),
            CommandReplacement(
                option="--skip",
                old_value="securty",
                new_value="security",
                is_comma_item=True,
            ),
        ],
    )
    assert cmd == "erboard review '/tmp/my repo' --profile <profile> --skip security"


def test_parse_option_fuzzy_cutoff_avoids_noisy_suggestions(tmp_path: Path) -> None:
    res_modl = runner.invoke(app, ["review", str(tmp_path), "--modl", "gemini-3.5-flash-lite"])
    assert res_modl.exit_code == 2
    flat_modl = _flat(res_modl.stderr)
    assert "Did you mean: --model" in flat_modl
    assert "--zdr" not in flat_modl
    assert "--ollama" not in flat_modl

    res_profle = runner.invoke(app, ["review", str(tmp_path), "--profle", "security"])
    assert res_profle.exit_code == 2
    flat_profle = _flat(res_profle.stderr)
    assert "--profile" in flat_profle
    assert " --open " not in f" {flat_profle} "
    assert "--open," not in flat_profle


def test_parse_multi_unknown_and_last_wins_deduplication() -> None:
    # Multiple unknown typos + repeated bare --model flags -> single --model
    res_many = runner.invoke(
        app,
        ["review", ".", "--modl", "--modll", "--model", "--model", "--modll", "--model", "--model"],
    )
    assert res_many.exit_code == 2
    assert res_many.stdout == ""
    flat_many = _flat(res_many.stderr)
    assert "Suggested command: erboard review . --model" in flat_many
    assert "--model --model" not in flat_many
    assert "--modll" in flat_many
    assert "deduplicate repeated option(s): --model" in flat_many

    # Last-wins when multiple occurrences carry values
    res_last = runner.invoke(
        app,
        [
            "review",
            ".",
            "--model",
            "gemini-3.5-flash-lite",
            "--model",
            "gemini-4-hydrogen",
            "--modl",
        ],
    )
    assert res_last.exit_code == 2
    assert res_last.stdout == ""
    flat_last = _flat(res_last.stderr)
    assert "Suggested command: erboard review . --model gemini-4-hydrogen" in flat_last
    assert "gemini-3.5-flash-lite" not in flat_last

    # Prefers last occurrence with a value over a later bare copy
    res_val_wins = runner.invoke(
        app,
        ["review", ".", "--model", "gemini-3.5-flash-lite", "--modl", "--model"],
    )
    assert res_val_wins.exit_code == 2
    assert res_val_wins.stdout == ""
    flat_val_wins = _flat(res_val_wins.stderr)
    assert "Suggested command: erboard review . --model gemini-3.5-flash-lite" in flat_val_wins

    # Alias dedup (last-wins) + unmatchable unknown flag removed
    res_alias_bogus = runner.invoke(
        app,
        ["review", ".", "--zzzz-bogus", "--format", "json", "--output-format", "terminal"],
    )
    assert res_alias_bogus.exit_code == 2
    assert res_alias_bogus.stdout == ""
    flat_alias_bogus = _flat(res_alias_bogus.stderr)
    assert "Suggested command: erboard review . --output-format terminal" in flat_alias_bogus
    assert "--format json" not in flat_alias_bogus
    assert "deduplicate repeated option(s): --format" in flat_alias_bogus

    # Alias dedup (last-wins) when --modl matches --model (no --model present) -> replaced
    res_alias_modl = runner.invoke(
        app,
        ["review", ".", "--modl", "--format", "json", "--output-format", "terminal"],
    )
    assert res_alias_modl.exit_code == 2
    assert res_alias_modl.stdout == ""
    flat_alias_modl = _flat(res_alias_modl.stderr)
    assert "Suggested command: erboard review . --model --output-format terminal" in flat_alias_modl
    assert "--format json" not in flat_alias_modl

    # Repeatable --profile preserved while unknown option is removed/cleaned
    res_rep_bogus = runner.invoke(
        app,
        ["review", ".", "--profile", "quality", "--profile", "security", "--zzzz-bogus"],
    )
    assert res_rep_bogus.exit_code == 2
    assert res_rep_bogus.stdout == ""
    flat_rep_bogus = _flat(res_rep_bogus.stderr)
    assert (
        "Suggested command: erboard review . --profile quality --profile security" in flat_rep_bogus
    )

    res_rep_modl = runner.invoke(
        app,
        ["review", ".", "--profile", "quality", "--profile", "security", "--modl"],
    )
    assert res_rep_modl.exit_code == 2
    assert res_rep_modl.stdout == ""
    flat_rep_modl = _flat(res_rep_modl.stderr)
    assert (
        "Suggested command: erboard review . --profile quality --profile security --model"
        in flat_rep_modl
    )

    # Passthrough `--` stops option scanning and leaves trailing args untouched
    res_passthrough = runner.invoke(
        app,
        ["review", ".", "--zzzz-bogus", "--", "--not-an-option"],
    )
    assert res_passthrough.exit_code == 2
    assert res_passthrough.stdout == ""
    flat_pass = _flat(res_passthrough.stderr)
    assert "Suggested command: erboard review . -- --not-an-option" in flat_pass
