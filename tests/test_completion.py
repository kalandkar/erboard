from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from erboard.cli import app
from erboard.completion import (
    ANALYZE_OPTION_SPECS,
    DASHBOARD_OPTION_SPECS,
    DEFAULT_GEMINI_THINKING_LEVELS,
    DOCTOR_OPTION_SPECS,
    EVIDENCE_OPTION_SPECS,
    FAIL_ON_SPECS,
    GEMINI_THINKING_LEVELS_CACHE,
    LOG_LEVEL_SPECS,
    LOGS_OPTION_SPECS,
    MODEL_SPECS_ALL,
    MODEL_SPECS_GEMINI,
    MODEL_SPECS_OLLAMA,
    MODEL_SPECS_OPENROUTER,
    MODELS_OPTION_SPECS,
    OUTPUT_FORMAT_SPECS,
    PROFILE_SPECS,
    PROVIDER_SPECS,
    RECOMMENDED_GEMINI_MODELS,
    RECOMMENDED_OLLAMA_CLOUD_MODELS,
    RECOMMENDED_OLLAMA_LOCAL_MODELS,
    RECOMMENDED_OPENROUTER_MODELS,
    RECOMMENDED_OPENROUTER_ZDR_MODELS,
    RECOMMENDED_VERTEX_MODELS,
    REVIEW_OPTION_SPECS,
    SETUP_OPTION_SPECS,
    SPECIALIST_AGENT_SPECS,
    SUBCOMMAND_SPECS,
    SUPPORTED_SHELLS,
    THINKING_LEVEL_SPECS,
    VERTEX_FALLBACK_MODELS,
    _parse_deprecated_gemini_models_from_markdown,
    complete_dashboard_target,
    complete_fail_on,
    complete_log_agent,
    complete_log_level,
    complete_logs_target,
    complete_model,
    complete_output_format,
    complete_profile,
    complete_provider,
    complete_skip_agents,
    complete_thinking_level,
    complete_vertex_location,
    detect_shell,
    generate_bash_completion,
    generate_fish_completion,
    generate_powershell_completion,
    generate_zsh_completion,
    get_model_thinking_info,
    install_completion,
    is_deprecated_or_non_review_gemini_model,
    is_excluded_ollama_model,
    is_excluded_openrouter_model,
    load_gemini_models,
    load_gemini_thinking_levels,
    load_ollama_local_models,
    load_ollama_models_grouped,
    load_openrouter_models,
    load_openrouter_zdr_models,
    load_vertex_models,
    normalize_shell_name,
    parse_thinking_levels_from_markdown,
    refresh_gemini_catalog,
    refresh_gemini_thinking_levels_catalog,
    refresh_ollama_cloud_catalog,
    refresh_ollama_local_catalog,
    refresh_openrouter_catalog,
    refresh_openrouter_zdr_catalog,
    refresh_vertex_catalog,
    resolve_cli_completions,
    run_cli_completion,
    to_ollama_cloud_tag,
    uninstall_completion,
)


def test_subcommand_relevance_ordering() -> None:
    """Verifies resolve_cli_completions(["erboard"], 1, "") returns review as #0, dashboard as #1,

    reports as #2, and setup as #3 (not alphabetical analyze), each with its description.
    """
    completions = resolve_cli_completions(["erboard"], 1, "")
    assert len(completions) >= 9

    assert completions[0][0] == "review"
    assert "Execute an AI engineering review" in completions[0][1]

    assert completions[1][0] == "dashboard"
    assert "Open or serve the local HTML report dashboard" in completions[1][1]

    assert completions[2][0] == "reports"
    assert "Alias for dashboard" in completions[2][1]

    assert completions[3][0] == "setup"
    assert "Interactive setup" in completions[3][1]

    # Verify not alphabetical ('analyze' is not first)
    subcmd_names = [c[0] for c in completions]
    assert subcmd_names.index("review") < subcmd_names.index("analyze")
    assert subcmd_names.index("dashboard") < subcmd_names.index("analyze")
    assert "doctor" in subcmd_names
    assert "hello" not in subcmd_names
    assert "hello" not in dict(SUBCOMMAND_SPECS)
    assert "doctor" in dict(SUBCOMMAND_SPECS)


def test_doctor_completion_options_and_shell_triggers() -> None:
    """Verifies erboard doctor suggests DOCTOR_OPTION_SPECS and model completions."""
    doctor_opts = resolve_cli_completions(["erboard", "doctor", ""], 2, "")
    assert doctor_opts == DOCTOR_OPTION_SPECS
    opt_names = [o[0] for o in doctor_opts]
    for expected in (
        "--json",
        "--gemini",
        "--vertex-ai",
        "--openrouter",
        "--zdr",
        "--ollama",
        "--model",
        "--help",
    ):
        assert expected in opt_names

    model_opts = resolve_cli_completions(
        ["erboard", "doctor", "--openrouter", "--model", ""], 4, ""
    )
    assert any("gemini-2.5-flash" in m[0] or "claude" in m[0] for m in model_opts)

    zsh = generate_zsh_completion()
    assert "doctor" in zsh
    ps = generate_powershell_completion()
    assert "doctor" in ps


def test_review_options_relevance_ordering() -> None:
    """Verifies erboard review . - suggests --profile, --hiring-signals, --skip, --fail-on."""
    completions = resolve_cli_completions(["erboard", "review", ".", "-"], 3, "-")
    assert len(completions) >= 4

    opts = [c[0] for c in completions]
    assert opts[0] == "--profile"
    assert opts[1] == "--hiring-signals"
    assert opts[2] == "--skip"
    assert opts[3] == "--fail-on"
    assert "--no-confirmation" in opts
    assert "-y" in opts
    assert "--resume" not in opts
    assert "--no-resume" not in opts
    assert "--fresh" in opts
    assert "--trust-repo-env" in opts
    assert "--trust-repo-config" in opts

    for opt, desc in completions:
        assert opt.startswith("-")
        assert len(desc) > 0


def test_complete_profile_relevance_and_deduplication() -> None:
    """Verifies auto, full, quality, security are at the top and duplicates are filtered out."""
    # Without ctx
    all_profiles = complete_profile(None, "")
    profile_names = [p[0] for p in all_profiles]
    assert profile_names[0] == "auto"
    assert profile_names[1] == "full"
    assert profile_names[2] == "quality"
    assert profile_names[3] == "security"

    # With ctx already containing 'auto' and 'quality'
    mock_ctx = MagicMock()
    mock_ctx.params = {"profile": ["auto", "quality"]}

    filtered = complete_profile(mock_ctx, "")
    filtered_names = [p[0] for p in filtered]
    assert "auto" not in filtered_names
    assert "quality" not in filtered_names
    assert filtered_names[0] == "full"
    assert filtered_names[1] == "security"

    # Prefix filtering
    sec_matches = complete_profile(mock_ctx, "sec")
    assert len(sec_matches) == 1
    assert sec_matches[0][0] == "security"


def test_complete_profile_supports_comma_separated_lists() -> None:
    """Verifies complete_profile supports comma-separated <Tab> completion."""
    # Complete second profile
    res = complete_profile(None, "quality,sec")
    assert len(res) == 1
    assert res[0][0] == "quality,security"

    # Verify already chosen profile in comma list is excluded from next completion
    res_next = complete_profile(None, "quality,")
    next_names = [r[0] for r in res_next]
    assert "quality,quality" not in next_names
    assert "quality,security" in next_names
    assert "quality,architecture" in next_names

    # Multiple flags and comma lists in resolve_cli_completions
    cli_res = resolve_cli_completions(
        ["erboard", "review", ".", "--profile", "quality,sec"], 4, "quality,sec"
    )
    assert len(cli_res) == 1
    assert cli_res[0][0] == "quality,security"

    # Multiple --profile flags
    multi_res = resolve_cli_completions(
        ["erboard", "review", ".", "--profile", "quality", "--profile", "sec"], 6, "sec"
    )
    assert len(multi_res) == 1
    assert multi_res[0][0] == "security"


def test_complete_skip_agents_excludes_repository_analyst_and_supports_comma_lists() -> None:
    """Verifies repository-analyst is not suggested, and --skip devops,ca completes caching."""
    all_skip = complete_skip_agents(None, "")
    agent_names = [s[0] for s in all_skip]
    assert "repository-analyst" not in agent_names
    assert "architecture" in agent_names
    assert "caching" in agent_names

    # Comma-separated completion
    comma_res = complete_skip_agents(None, "devops,ca")
    assert len(comma_res) == 1
    assert comma_res[0][0] == "devops,caching"
    assert "Caching architecture" in comma_res[0][1]

    # Context already containing devops
    mock_ctx = MagicMock()
    mock_ctx.params = {"skip": ["devops"]}
    filtered = complete_skip_agents(mock_ctx, "")
    filtered_names = [s[0] for s in filtered]
    assert "devops" not in filtered_names
    assert "caching" in filtered_names


def test_complete_fail_on_order() -> None:
    """Verifies complete_fail_on returns CI-relevant severity order."""
    res = complete_fail_on("hi")
    assert len(res) == 1
    assert res[0][0] == "high"

    all_res = complete_fail_on("")
    levels = [r[0] for r in all_res]
    assert levels == ["high", "critical", "medium", "low", "info", "none"]


def test_complete_output_format_order() -> None:
    """Verifies complete_output_format returns formats."""
    res = complete_output_format("")
    names = [r[0] for r in res]
    assert names == ["terminal", "json", "text"]


def test_complete_provider_order() -> None:
    """Verifies complete_provider returns providers."""
    res = complete_provider("")
    names = [r[0] for r in res]
    assert names == ["gemini", "vertex-ai", "openrouter", "ollama"]


def test_complete_model_provider_awareness() -> None:
    """Verifies complete_model adapts to provider in context params."""
    # Ollama
    mock_ollama = MagicMock()
    mock_ollama.params = {"ollama": True}
    res_ollama = complete_model(mock_ollama, "")
    assert any("qwen" in r[0] for r in res_ollama)

    # OpenRouter
    mock_or = MagicMock()
    mock_or.params = {"openrouter": True}
    res_or = complete_model(mock_or, "")
    assert any("claude" in r[0] for r in res_or)

    # Gemini
    mock_gemini = MagicMock()
    mock_gemini.params = {"gemini": True}
    res_gemini = complete_model(mock_gemini, "")
    assert any("gemini-3.5" in r[0] for r in res_gemini)


def test_complete_dashboard_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies complete_dashboard_target returns '.', saved projects, and 'all', no cwd dirs."""
    (tmp_path / "Android").mkdir()
    (tmp_path / "Documents").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "erboard.reporting.html_dashboard.list_available_projects",
        lambda: [{"project_name": "demo-repo", "dir_name": "demo-repo"}],
    )

    res = complete_dashboard_target(None, "")
    targets = [r[0] for r in res]
    assert targets == [".", "demo-repo", "all"]
    assert res[0] == (".", "Current working directory repository")
    assert res[1] == ("demo-repo", "Saved project report in ~/.erboard/reports/")
    assert res[2] == ("all", "Target all saved projects (use with --refresh-ui)")
    assert all("Local directory:" not in desc for _, desc in res)


def test_zsh_bash_fish_scripts_contain_blue_theme_and_space_trigger() -> None:
    """Verifies generate_zsh_completion(), generate_bash_completion(), and

    generate_fish_completion() contain the Royal Blue ANSI theme codes (48;5;25 / 1d4ed8),
    unsorted group flags (-V / -k), and the _erb_magic_space trigger.
    """
    zsh = generate_zsh_completion()
    assert "48;5;25" in zsh
    assert "-V" in zsh
    assert "_erboard_magic_space" in zsh
    assert "bindkey" in zsh

    bash = generate_bash_completion()
    assert "48;5;25" in bash
    assert "$'\\033[48;5;25;38;5;255;1m'" in bash
    assert "$'\\033[38;5;245m'" in bash
    assert "term_cols=" in bash
    assert "avail_desc=" in bash
    assert "max_cmd_len=16" in bash
    assert "inner_width=" in bash
    assert "desc_width=" in bash
    assert "(Press <Tab> to insert '%s'" in bash
    assert "_erboard_interactive_menu" in bash
    assert "selected_idx" in bash
    assert "_erboard_magic_space" in bash
    assert "bind -x" in bash
    assert "complete -o nospace -o default -F _erboard_completion erboard" in bash

    fish = generate_fish_completion()
    assert "1d4ed8" in fish
    assert "-k" in fish
    assert "_erboard_magic_space" in fish
    assert "bind ' ' _erboard_magic_space" in fish


def test_descriptions_are_pure_ascii() -> None:
    """Verifies that all command and option descriptions contain only ASCII characters.

    This guarantees Bash printf width padding matches displayed character count.
    """
    all_specs = [
        SUBCOMMAND_SPECS,
        REVIEW_OPTION_SPECS,
        ANALYZE_OPTION_SPECS,
        EVIDENCE_OPTION_SPECS,
        PROFILE_SPECS,
        SPECIALIST_AGENT_SPECS,
        FAIL_ON_SPECS,
        OUTPUT_FORMAT_SPECS,
        PROVIDER_SPECS,
        MODELS_OPTION_SPECS,
        MODEL_SPECS_ALL,
        MODEL_SPECS_GEMINI,
        MODEL_SPECS_OPENROUTER,
        MODEL_SPECS_OLLAMA,
        RECOMMENDED_GEMINI_MODELS,
        RECOMMENDED_VERTEX_MODELS,
        RECOMMENDED_OPENROUTER_MODELS,
        RECOMMENDED_OPENROUTER_ZDR_MODELS,
        RECOMMENDED_OLLAMA_LOCAL_MODELS,
        RECOMMENDED_OLLAMA_CLOUD_MODELS,
        DASHBOARD_OPTION_SPECS,
        SETUP_OPTION_SPECS,
        DOCTOR_OPTION_SPECS,
        LOGS_OPTION_SPECS,
        LOG_LEVEL_SPECS,
    ]
    for spec_list in all_specs:
        for val, desc in spec_list:
            for ch in val + desc:
                assert ord(ch) <= 127, f"Non-ASCII character {ch!r} found in {val} -> {desc}"


def test_completion_install_and_uninstall_idempotent(tmp_path: Path) -> None:
    """Uses a temporary HOME directory with mock .bashrc and .zshrc files to verify

    erboard completion install writes ~/.erboard/completions/ and adds the source block once,
    and erboard completion uninstall cleanly removes it without modifying existing user lines.
    """
    mock_bashrc = tmp_path / ".bashrc"
    mock_zshrc = tmp_path / ".zshrc"

    initial_bash_lines = "# User custom config\nexport PATH=/usr/bin:$PATH\nalias ll='ls -l'\n"
    initial_zsh_lines = "# User ZSH config\nexport THEME=awesome\n"

    mock_bashrc.write_text(initial_bash_lines, encoding="utf-8")
    mock_zshrc.write_text(initial_zsh_lines, encoding="utf-8")

    # 1. Install completion
    installed = install_completion(home=tmp_path)
    assert len(installed) >= 2
    assert (tmp_path / ".erboard" / "completions" / "erboard.bash").is_file()
    assert (tmp_path / ".erboard" / "completions" / "erboard.zsh").is_file()

    bashrc_content = mock_bashrc.read_text(encoding="utf-8")
    assert "# ERBOARD CLI Autocomplete" in bashrc_content
    assert 'source "$HOME/.erboard/completions/erboard.bash"' in bashrc_content
    assert "export PATH=/usr/bin:$PATH" in bashrc_content

    zshrc_content = mock_zshrc.read_text(encoding="utf-8")
    assert "# ERBOARD CLI Autocomplete" in zshrc_content
    assert 'source "$HOME/.erboard/completions/erboard.zsh"' in zshrc_content
    assert "export THEME=awesome" in zshrc_content

    # 2. Re-install is idempotent (does not duplicate lines)
    install_completion(home=tmp_path)
    bashrc_content_2 = mock_bashrc.read_text(encoding="utf-8")
    assert bashrc_content_2.count("# ERBOARD CLI Autocomplete") == 1
    assert bashrc_content_2.count('source "$HOME/.erboard/completions/erboard.bash"') == 1

    # 3. Uninstall cleanly removes ERBoard completions and preserves user lines
    removed = uninstall_completion(home=tmp_path)
    assert len(removed) >= 2
    assert not (tmp_path / ".erboard" / "completions").exists()

    bashrc_cleaned = mock_bashrc.read_text(encoding="utf-8")
    assert "# ERBOARD CLI Autocomplete" not in bashrc_cleaned
    assert "erboard.bash" not in bashrc_cleaned
    assert "export PATH=/usr/bin:$PATH" in bashrc_cleaned
    assert "alias ll='ls -l'" in bashrc_cleaned

    zshrc_cleaned = mock_zshrc.read_text(encoding="utf-8")
    assert "# ERBOARD CLI Autocomplete" not in zshrc_cleaned
    assert "erboard.zsh" not in zshrc_cleaned
    assert "export THEME=awesome" in zshrc_cleaned

    # 4. Uninstall again is safe
    uninstall_completion(home=tmp_path)


def test_cli_completion_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies erboard completion CLI subcommands (show, install, uninstall)."""
    runner = CliRunner()

    # Show bash
    res_bash = runner.invoke(app, ["completion", "show", "bash"])
    assert res_bash.exit_code == 0
    assert "_erboard_completion" in res_bash.stdout
    assert "48;5;25" in res_bash.stdout

    # Show zsh
    res_zsh = runner.invoke(app, ["completion", "show", "zsh"])
    assert res_zsh.exit_code == 0
    assert "_erboard_magic_space" in res_zsh.stdout

    # Show fish
    res_fish = runner.invoke(app, ["completion", "show", "fish"])
    assert res_fish.exit_code == 0
    assert "1d4ed8" in res_fish.stdout

    # Install & Uninstall via CLI
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".bashrc").write_text("# bashrc\n", encoding="utf-8")
    res_install = runner.invoke(app, ["completion", "install", "bash"])
    assert res_install.exit_code == 0
    assert "Installed blue-themed autocomplete" in res_install.stdout
    assert (tmp_path / ".erboard" / "completions" / "erboard.bash").is_file()

    res_uninstall = runner.invoke(app, ["completion", "uninstall"])
    assert res_uninstall.exit_code == 0
    assert "Uninstalled ERBoard autocomplete scripts" in res_uninstall.stdout
    assert not (tmp_path / ".erboard" / "completions").exists()


def test_cli_hidden_complete_subcommand() -> None:
    """Verifies erboard _complete hidden command via Typer runner and direct function."""
    runner = CliRunner()
    res = runner.invoke(app, ["_complete", "--cword", "1", "--", "erboard"])
    assert res.exit_code == 0
    assert "review\tExecute an AI engineering review" in res.stdout
    assert "dashboard\tOpen or serve" in res.stdout

    # Direct run_cli_completion
    ret = run_cli_completion(["--cword", "3", "--", "erboard", "review", ".", "-"])
    assert ret == 0


def test_complete_vertex_location_relevance_and_ascii() -> None:
    """Verifies complete_vertex_location returns global and us-central1 first in pure ASCII."""
    locations = complete_vertex_location(None, "")
    assert len(locations) == 23
    assert locations[0][0] == "global"
    assert "Global Endpoint" in locations[0][1]
    assert locations[1][0] == "us-central1"
    assert "Iowa" in locations[1][1]

    # Verify pure ASCII descriptions
    for _slug, desc in locations:
        assert desc.isascii()

    # Filter with 'us'
    filtered = complete_vertex_location(None, "us")
    filtered_slugs = [loc[0] for loc in filtered]
    assert "us-central1" in filtered_slugs
    assert "us" in filtered_slugs
    assert "us-east1" in filtered_slugs
    assert "global" not in filtered_slugs


def test_resolve_cli_completions_vertex_location_flag() -> None:
    """Verifies typing '--vertex-location ' suggests location slugs with global first."""
    completions = resolve_cli_completions(["erboard", "review", ".", "--vertex-location"], 4, "")
    assert len(completions) == 23
    assert completions[0][0] == "global"
    assert completions[1][0] == "us-central1"


def test_resolve_cli_completions_vertex_options_present() -> None:
    """Verifies review options include vertex flags (--vertex-ai, --vertex, etc.)."""
    completions = resolve_cli_completions(["erboard", "review", ".", "-"], 3, "-")
    opts = [c[0] for c in completions]
    assert "--vertex-ai" in opts
    assert "--vertex" in opts
    assert "--vertex-project" in opts
    assert "--vertex-location" in opts


def test_complete_provider_includes_vertex_ai() -> None:
    """Verifies provider completions include vertex-ai."""
    providers = complete_provider(None, "")
    prov_names = [p[0] for p in providers]
    assert "vertex-ai" in prov_names


def test_complete_model_with_vertex_ai() -> None:
    """Verifies model completions for vertex-ai offer Gemini models."""
    mock_ctx = MagicMock()
    mock_ctx.params = {"vertex_ai": True}
    models = complete_model(mock_ctx, "")
    model_names = [m[0] for m in models]
    assert "gemini-3.5-flash-lite" in model_names


@pytest.mark.parametrize("subcmd", ["review", "analyze", "evidence"])
def test_target_commands_omit_local_directories_and_avoid_repeating_dot(
    subcmd: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies review/analyze/evidence omit Local directory entries and do not repeat '.'."""
    (tmp_path / "Android").mkdir()
    (tmp_path / "Documents").mkdir()
    monkeypatch.chdir(tmp_path)

    # 1. Before any positional target: '.' first, followed immediately by --options
    initial = resolve_cli_completions(["erboard", subcmd], 2, "")
    assert initial[0] == (".", "Current working directory repository")
    vals = [v for v, _ in initial]
    assert "Android" not in vals
    assert "Documents" not in vals
    assert all("Local directory:" not in desc for _, desc in initial)

    expected_first_opt = "--profile" if subcmd == "review" else "--output"
    assert initial[1][0] == expected_first_opt

    # 2. After positional target '.': only --options, no '.' repeated
    after_dot = resolve_cli_completions(["erboard", subcmd, "."], 3, "")
    after_vals = [v for v, _ in after_dot]
    assert "." not in after_vals
    assert after_dot[0][0] == expected_first_opt
    assert all(v.startswith("-") for v in after_vals)
    assert all("Local directory:" not in desc for _, desc in after_dot)


def test_review_value_flag_does_not_suppress_dot_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies option values like '--profile full' do not masquerade as positional target."""
    (tmp_path / "Android").mkdir()
    monkeypatch.chdir(tmp_path)

    completions = resolve_cli_completions(["erboard", "review", "--profile", "full"], 4, "")
    assert completions[0] == (".", "Current working directory repository")
    assert completions[1][0] == "--profile"
    assert all("Local directory:" not in desc for _, desc in completions)

    # Value-taking freeform flags like --output wait for filename rather than suggesting options
    assert resolve_cli_completions(["erboard", "review", ".", "--output"], 4, "") == []


@pytest.mark.parametrize("subcmd", ["dashboard", "reports"])
def test_dashboard_and_reports_completions_include_targets_and_options_without_local_dirs(
    subcmd: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies dashboard/reports suggest '.', saved projects, 'all', and options, no cwd dirs."""
    (tmp_path / "Android").mkdir()
    (tmp_path / "Documents").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "erboard.reporting.html_dashboard.list_available_projects",
        lambda: [{"project_name": "saved-proj", "dir_name": "saved-proj"}],
    )

    initial = resolve_cli_completions(["erboard", subcmd], 2, "")
    vals = [v for v, _ in initial]
    assert vals[:3] == [".", "saved-proj", "all"]
    assert "--hiring-signals" in vals
    assert "--refresh-ui" in vals
    assert "Android" not in vals
    assert "Documents" not in vals
    assert all("Local directory:" not in desc for _, desc in initial)

    # Once a target is provided, suggest only dashboard options
    after_target = resolve_cli_completions(["erboard", subcmd, "."], 3, "")
    after_vals = [v for v, _ in after_target]
    assert "." not in after_vals
    assert "saved-proj" not in after_vals
    assert "all" not in after_vals
    assert "--lan" in after_vals
    assert "--no-qr" in after_vals
    assert after_vals == [opt for opt, _ in DASHBOARD_OPTION_SPECS]


def test_zdr_option_and_model_completion_filters_free_and_uses_zdr_catalog(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies --zdr is suggested in review options and filters/prioritizes ZDR models."""
    monkeypatch.delenv("ERB_OPENROUTER_ZDR", raising=False)
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    # 1. --zdr present in REVIEW_OPTION_SPECS and review CLI completions
    review_opts = [opt for opt, _ in REVIEW_OPTION_SPECS]
    assert "--zdr" in review_opts
    assert "--resume" not in review_opts
    assert "--no-resume" not in review_opts
    assert "--fresh" in review_opts
    flag_completions = resolve_cli_completions(["erboard", "review", ".", "--z"], 3, "--z")
    assert any(opt == "--zdr" for opt, _ in flag_completions)

    # 2. --zdr with --openrouter prioritizes openrouter__zdr_models.json and filters :free
    catalog_path = tmp_path / ".erboard" / "completions" / "openrouter__zdr_models.json"
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(
        json.dumps(
            {
                "models": [
                    {"id": "openai/gpt-4.1", "name": "GPT 4.1 ZDR"},
                    {"id": "cohere/north-mini-code:free", "name": "Free Model Excluded"},
                    {"id": "openrouter/free", "name": "Free Router Excluded"},
                ]
            }
        ),
        encoding="utf-8",
    )

    completions = resolve_cli_completions(
        ["erboard", "review", ".", "--openrouter", "--zdr", "--model", ""],
        6,
        "",
    )
    model_ids = [val for val, _ in completions]
    assert model_ids[:4] == [
        "google/gemini-3.5-flash-lite",
        "openai/gpt-6-luna",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5.5",
    ]
    assert "openai/gpt-4.1" in model_ids
    assert all(not m.endswith(":free") and m != "openrouter/free" for m in model_ids)

    # 3. ERB_OPENROUTER_ZDR=1 also triggers ZDR catalog & filtering for OpenRouter
    monkeypatch.setenv("ERB_OPENROUTER_ZDR", "1")
    mock_ctx = MagicMock()
    mock_ctx.params = {"openrouter": True}
    ctx_models = [val for val, _ in complete_model(mock_ctx, "")]
    assert ctx_models[:4] == [
        "google/gemini-3.5-flash-lite",
        "openai/gpt-6-luna",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5.5",
    ]
    assert "openai/gpt-4.1" in ctx_models
    assert all(not m.endswith(":free") and m != "openrouter/free" for m in ctx_models)


def test_gemini_models_discovery_header_and_pinning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies Gemini models discovery sends x-goog-api-key header (never in URL),

    pins [RECOMMENDED] models first, filters deprecated/non-text models, and reads disk cache.
    """
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "test-secret-key-123")

    fake_api_response = {
        "models": [
            {
                "name": "models/gemini-3.8-flash",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-4-neon",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-2.5-flash",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-1.5-pro",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-3.8-flash-tts",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/text-embedding-004",
                "supportedGenerationMethods": ["embedContent"],
            },
        ]
    }

    recorded_requests = []

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(fake_api_response).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def fake_urlopen(req: Any, timeout: float = 10.0) -> FakeResponse:
        recorded_requests.append(req)
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    count, msg = refresh_gemini_catalog()
    assert count == 2
    assert "Successfully cached" in msg

    assert len(recorded_requests) == 1
    req = recorded_requests[0]
    assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
    assert "key=" not in req.full_url
    assert req.headers.get("X-goog-api-key") == "test-secret-key-123"

    cache_file = tmp_path / ".erboard" / "completions" / "gemini_models.json"
    assert cache_file.is_file()

    models = load_gemini_models()
    assert models[0] == (
        "gemini-3.5-flash-lite",
        "[RECOMMENDED] Default fast Gemini model (250k TPM free tier)",
    )
    assert models[1] == (
        "gemini-3.8-flash",
        "[RECOMMENDED] Balanced speed and deep software engineering reasoning",
    )
    assert models[2] == (
        "gemini-4-hydrogen",
        "[RECOMMENDED] Frontier reasoning for complex architecture & security",
    )
    assert models[3] == (
        "gemini-4-neon",
        "[RECOMMENDED] Fast frontier reasoning between Hydrogen and Carbon",
    )
    assert models[4] == (
        "gemini-4-carbon",
        "[RECOMMENDED] Most capable Gemini 4 model for deep pre-release audits",
    )
    model_names = [m[0] for m in models]
    assert "gemini-4-neon" in model_names
    assert "gemini-1.5-pro" not in model_names
    assert "gemini-2.5-flash" not in model_names
    assert "gemini-3.8-flash-tts" not in model_names
    assert all("embedding" not in m for m in model_names)

    # Subsequent complete_model reads disk cache in 0ms without network call
    recorded_requests.clear()
    mock_ctx = MagicMock()
    mock_ctx.params = {"gemini": True}
    res = complete_model(mock_ctx, "")
    assert len(recorded_requests) == 0
    assert res[0][0] == "gemini-3.5-flash-lite"
    assert any(r[0] == "gemini-4-neon" for r in res)
    assert all(r[0] != "gemini-1.5-pro" for r in res)


def test_gemini_models_fallback_without_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies that if no API key is configured, Gemini live fetch is skipped and falls back."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    count, msg = refresh_gemini_catalog()
    assert count == 0
    assert "skipped because ERB_GEMINI_API_KEY is not set" in msg

    models = load_gemini_models()
    assert len(models) == 5
    assert [m[0] for m in models] == [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-4-carbon",
    ]


def test_vertex_ai_models_discovery_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies Vertex AI models use ~/.erboard/completions/vertex_models.json,

    pins [RECOMMENDED] models, and uses verified fallback when no OAuth2 token is found.
    """
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_LOCATION", raising=False)

    # 1. Fallback when gcloud token unavailable
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: MagicMock(returncode=1, stdout=""),
    )
    count, msg = refresh_vertex_catalog()
    assert count >= 8
    cache_file = tmp_path / ".erboard" / "completions" / "vertex_models.json"
    assert cache_file.is_file()

    models = load_vertex_models()
    assert models[0] == (
        "gemini-3.5-flash-lite",
        "[RECOMMENDED] Default fast Vertex AI model",
    )
    assert models[1] == (
        "gemini-3.8-flash",
        "[RECOMMENDED] Balanced Vertex AI software engineering model",
    )
    assert models[2] == (
        "gemini-4-hydrogen",
        "[RECOMMENDED] Frontier Vertex AI reasoning model",
    )
    assert models[3] == (
        "gemini-4-neon",
        "[RECOMMENDED] Fast frontier reasoning between Hydrogen and Carbon",
    )
    assert models[4] == (
        "gemini-4-carbon",
        "[RECOMMENDED] Most capable Vertex AI audit model",
    )
    assert any(m[0] == "gemini-4-neon" for m in models)
    assert all(
        m[0] not in ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-3.5-flash") for m in models
    )
    assert VERTEX_FALLBACK_MODELS == [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.1-flash-lite",
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-3-flash-preview",
        "gemini-3.1-pro-preview",
    ]

    # 2. Live discovery with OAuth2 token (filters deprecated models)
    recorded_requests = []
    fake_vertex_resp = {
        "publisherModels": [
            {"name": "publishers/google/models/gemini-3.8-flash"},
            {"name": "publishers/google/models/gemini-4-neon"},
            {"name": "publishers/google/models/gemini-helium"},
            {"name": "publishers/google/models/gemini-2.5-flash"},
            {"name": "publishers/google/models/gemini-2.0-flash-exp"},
        ]
    }

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(fake_vertex_resp).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def fake_urlopen(req: Any, timeout: float = 10.0) -> FakeResponse:
        recorded_requests.append(req)
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: MagicMock(returncode=0, stdout="mock-token-xyz"),
    )

    monkeypatch.setenv("ERB_VERTEX_PROJECT", "test-proj")
    count_live, msg_live = refresh_vertex_catalog()
    assert count_live == 3
    assert len(recorded_requests) == 1
    req = recorded_requests[0]
    assert req.headers.get("Authorization") == "Bearer mock-token-xyz"
    assert req.headers.get("X-goog-user-project") == "test-proj"
    assert "aiplatform.googleapis.com" in req.full_url
    assert "us-central1-aiplatform.googleapis.com" not in req.full_url

    models_live = load_vertex_models()
    live_names = [m[0] for m in models_live]
    assert "gemini-4-neon" in live_names
    assert "gemini-helium" in live_names
    assert "gemini-2.0-flash-exp" not in live_names
    assert "gemini-2.5-flash" not in live_names


def test_gemini_deprecation_and_non_review_filtering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify deprecated, legacy, auto-routed, and non-text Gemini models are filtered."""
    deprecated_cases = [
        "gemini-1.5-pro",
        "gemini-2.0-flash",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-3.5-flash",
        "gemini-3.7-flash",
        "gemini-4-argon",
        "gemini-3-pro-preview",
        "gemini-3.8-flash-tts",
        "gemini-4-live",
        "gemini-3.1-flash-image",
        "gemini-nano-banana-2.1",
        "text-embedding-004",
    ]
    for model_id in deprecated_cases:
        assert is_deprecated_or_non_review_gemini_model(model_id) is True, model_id

    active_cases = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.1-flash-lite",
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-3-flash-preview",
        "gemini-3.1-pro-preview",
    ]
    for model_id in active_cases:
        assert is_deprecated_or_non_review_gemini_model(model_id) is False, model_id

    assert (
        is_deprecated_or_non_review_gemini_model(
            "gemini-4-experimental",
            description="Deprecated: calls automatically route to gemini-4-hydrogen.",
        )
        is True
    )

    # Stale disk cache filtering at load time for both Gemini and Vertex
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    completions_dir = tmp_path / ".erboard" / "completions"
    completions_dir.mkdir(parents=True, exist_ok=True)
    (completions_dir / "gemini_models.json").write_text(
        json.dumps(
            {
                "models": [
                    "gemini-1.5-pro",
                    "gemini-2.5-flash",
                    "gemini-3.5-flash",
                    "gemini-3.8-flash-tts",
                    "gemini-4-neon",
                ]
            }
        ),
        encoding="utf-8",
    )
    (completions_dir / "vertex_models.json").write_text(
        json.dumps(
            {
                "models": [
                    "gemini-2.0-flash",
                    "gemini-2.5-pro",
                    "gemini-3.7-flash",
                    "gemini-3.6-flash",
                ]
            }
        ),
        encoding="utf-8",
    )

    loaded_gemini = [m[0] for m in load_gemini_models()]
    assert "gemini-4-neon" in loaded_gemini
    for stale in ("gemini-1.5-pro", "gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.8-flash-tts"):
        assert stale not in loaded_gemini

    loaded_vertex = [m[0] for m in load_vertex_models()]
    assert "gemini-3.6-flash" in loaded_vertex
    for stale in ("gemini-2.0-flash", "gemini-2.5-pro", "gemini-3.7-flash"):
        assert stale not in loaded_vertex


def test_parse_deprecated_gemini_models_from_markdown_and_pagination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify markdown deprecation parser ignores replacement columns and refresh paginates."""
    deprecations_md = """# Gemini API Deprecations

## Deprecated models

| Model | Deprecated | Shutdown date | Recommended replacement |
| --- | --- | --- | --- |
| `gemini-2.5-flash` | Yes | 2026-12-01 | `gemini-3.8-flash` |
| `gemini-4-argon` | Yes | 2026-11-15 | `gemini-4-hydrogen` |

- `gemini-3.7-flash` is deprecated; migrate to `gemini-3.8-flash`.
- `gemini-3.5-flash` will be shut down; use `gemini-3.5-flash-lite` instead.
gemini-2.5-flash-lite is not deprecated.
"""
    parsed = _parse_deprecated_gemini_models_from_markdown(deprecations_md)
    assert {"gemini-2.5-flash", "gemini-4-argon", "gemini-3.7-flash", "gemini-3.5-flash"} <= parsed
    assert "gemini-3.8-flash" not in parsed
    assert "gemini-4-hydrogen" not in parsed
    assert "gemini-4-carbon" not in parsed
    assert "gemini-4-neon" not in parsed
    assert "gemini-3.5-flash-lite" not in parsed
    assert "gemini-2.5-flash-lite" not in parsed

    # Exact prose regression test: replacement & non-deprecated models must never be flagged
    prose_only = (
        "gemini-4-argon is deprecated. Effective December 15, 2026, API requests will "
        "automatically route to gemini-4-carbon. Consider gemini-4-neon for faster responses.\n"
        "gemini-2.5-flash-lite is not deprecated\n"
    )
    prose_parsed = _parse_deprecated_gemini_models_from_markdown(prose_only)
    assert "gemini-4-argon" in prose_parsed
    assert "gemini-4-carbon" not in prose_parsed
    assert "gemini-4-neon" not in prose_parsed
    assert "gemini-2.5-flash-lite" not in prose_parsed

    # Verify refresh_gemini_catalog uses mocked deprecation fetch + description + nextPageToken
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "test-secret-key")
    monkeypatch.setattr(
        "erboard.completion._fetch_gemini_deprecated_models",
        lambda: {"gemini-4-sunset"},
    )

    page1 = {
        "models": [
            {
                "name": "models/gemini-4-sunset",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-4-routed",
                "description": "Will automatically route to newer snapshot",
                "supportedGenerationMethods": ["generateContent"],
            },
        ],
        "nextPageToken": "page2",
    }
    page2 = {
        "models": [
            {
                "name": "models/gemini-4-neon",
                "supportedGenerationMethods": ["generateContent"],
            },
        ]
    }
    calls: list[str] = []

    class FakeResp:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def read(self) -> bytes:
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def fake_urlopen(req: Any, timeout: float = 10.0) -> FakeResp:
        url = req.full_url
        calls.append(url)
        if "pageToken=page2" in url:
            return FakeResp(page2)
        return FakeResp(page1)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    count, _ = refresh_gemini_catalog()
    assert len(calls) == 2
    assert count == 1
    cached = json.loads((tmp_path / ".erboard" / "completions" / "gemini_models.json").read_text())
    assert cached["models"] == ["gemini-4-neon"]


def test_openrouter_standard_pinned_and_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies standard OpenRouter pins 5 recommended models in exact order."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    fake_or_data = {
        "data": [
            {"id": "cohere/north-mini-code:free", "name": "North Mini Free"},
            {"id": "openai/gpt-4o", "name": "GPT 4o"},
            {"id": "meta-llama/llama-3.1-8b:free", "name": "Llama 3.1 8B Free"},
        ]
    }

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(fake_or_data).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=10.0: FakeResponse())
    refresh_openrouter_catalog()

    models = load_openrouter_models()
    assert models[0][0] == "cohere/north-mini-code:free"
    assert models[1][0] == "nvidia/nemotron-3.5-lightning:free"
    assert models[2][0] == "recursive/flint:free"
    assert models[3][0] == "openrouter/free"
    assert models[4][0] == "google/gemini-3.5-flash-lite"

    # Additional discovered models
    paid_m = [m for m in models if m[0] == "openai/gpt-4o"][0]
    assert paid_m[1] == "OpenRouter model"
    free_m = [m for m in models if m[0] == "meta-llama/llama-3.1-8b:free"][0]
    assert free_m[1] == "[Free] OpenRouter model"


def test_openrouter_catalog_filters_non_text_batch_tilde_and_guard_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify refresh_openrouter_catalog and load_openrouter_models exclude non-review models."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    fake_or_data = {
        "data": [
            # Excluded: image/audio/music & output_modalities containing image
            {"id": "google/gemini-3.1-flash-image", "name": "Gemini Image"},
            {"id": "google/gemini-nano-banana-2.1", "name": "Nano Banana"},
            {"id": "google/lyria-3-pro-preview", "name": "Lyria Music"},
            {"id": "openai/gpt-audio", "name": "GPT Audio"},
            {"id": "openai/gpt-5-image", "name": "GPT 5 Image"},
            {
                "id": "vendor/multimodal-gen",
                "architecture": {
                    "input_modalities": ["text", "image"],
                    "output_modalities": ["text", "image"],
                },
            },
            {
                "id": "vendor/legacy-modality-image",
                "architecture": {"modality": "text->image"},
            },
            # Excluded: :batch variants
            {"id": "google/gemini-4-neon:batch"},
            {"id": "openai/gpt-6.2-sol:batch"},
            # Excluded: ~ tilde aliases
            {"id": "~google/gemini-carbon-latest"},
            {"id": "~recursive/flint-latest:free"},
            # Excluded: safety guards & deprecated Gemini slugs
            {"id": "meta-llama/llama-guard-4-12b"},
            {"id": "google/gemini-4-argon"},
            {"id": "google/gemini-2.5-flash"},
            {"id": "google/gemini-3.1-flash-lite-preview"},
            # Retained: valid text review models
            {"id": "qwen/qwen4-35b-a3b", "architecture": {"output_modalities": ["text"]}},
            {"id": "openai/gpt-6.2-sol", "architecture": {"output_modalities": ["text"]}},
            {"id": "anthropic/claude-sonnet-5.5", "architecture": {"output_modalities": ["text"]}},
            {
                "id": "deepseek/deepseek-v4.1-flash-1017",
                "architecture": {"output_modalities": ["text"]},
            },
            {"id": "cohere/north-mini-code:free"},
            # Duplicate should be deduplicated
            {"id": "qwen/qwen4-35b-a3b"},
        ]
    }

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(fake_or_data).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=10.0: FakeResponse())
    count, _ = refresh_openrouter_catalog()
    assert count == 5

    loaded_ids = [m[0] for m in load_openrouter_models()]
    for expected in (
        "qwen/qwen4-35b-a3b",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5.5",
        "deepseek/deepseek-v4.1-flash-1017",
        "cohere/north-mini-code:free",
    ):
        assert expected in loaded_ids

    for excluded in (
        "google/gemini-3.1-flash-image",
        "google/gemini-nano-banana-2.1",
        "google/lyria-3-pro-preview",
        "openai/gpt-audio",
        "openai/gpt-5-image",
        "vendor/multimodal-gen",
        "vendor/legacy-modality-image",
        "google/gemini-4-neon:batch",
        "openai/gpt-6.2-sol:batch",
        "~google/gemini-carbon-latest",
        "~recursive/flint-latest:free",
        "meta-llama/llama-guard-4-12b",
        "google/gemini-4-argon",
        "google/gemini-2.5-flash",
        "google/gemini-3.1-flash-lite-preview",
    ):
        assert excluded not in loaded_ids

    # Stale unfiltered disk cache is also cleaned at load time
    cache_path = tmp_path / ".erboard" / "completions" / "openrouter_models.json"
    cache_path.write_text(json.dumps(fake_or_data), encoding="utf-8")
    stale_loaded = [m[0] for m in load_openrouter_models()]
    assert "qwen/qwen4-35b-a3b" in stale_loaded
    assert "~google/gemini-carbon-latest" not in stale_loaded
    assert "openai/gpt-6.2-sol:batch" not in stale_loaded
    assert "vendor/multimodal-gen" not in stale_loaded
    assert is_excluded_openrouter_model("scaledown/summarize") is True


def test_openrouter_zdr_catalog_deduplicates_and_filters_non_text_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify refresh_openrouter_zdr_catalog & load_openrouter_zdr_models filter and dedup."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    # Populate openrouter_models.json with valid text models (missing endpoint-only model)
    completions_dir = tmp_path / ".erboard" / "completions"
    completions_dir.mkdir(parents=True, exist_ok=True)
    (completions_dir / "openrouter_models.json").write_text(
        json.dumps(
            {
                "data": [
                    {"id": "qwen/qwen4-35b-a3b"},
                    {"id": "deepseek/deepseek-v4.1-flash-1017"},
                ]
            }
        ),
        encoding="utf-8",
    )

    fake_zdr_data = {
        "data": [
            # Repeated endpoints for same model_id -> deduplicated to 1
            {"model_id": "qwen/qwen4-35b-a3b", "provider_name": "ProviderA"},
            {"model_id": "qwen/qwen4-35b-a3b", "provider_name": "ProviderB"},
            {"model_id": "qwen/qwen4-35b-a3b", "provider_name": "ProviderC"},
            # Valid second model present in openrouter_models.json
            {"model_id": "deepseek/deepseek-v4.1-flash-1017"},
            # Excluded embeddings / rerankers
            {"model_id": "cohere/embed-v4"},
            {"model_id": "openai/text-embedding-3-large"},
            {"model_id": "baai/bge-m3"},
            {"model_id": "cohere/rerank-4-pro"},
            {"model_id": "amazon/rerank-v1"},
            # Excluded TTS / ASR / transcription
            {"model_id": "elevenlabs/eleven-v4"},
            {"model_id": "openai/whisper-large-v3"},
            {"model_id": "deepgram/nova-3"},
            {"model_id": "microsoft/mai-transcribe-2.5"},
            {"model_id": "google/gemini-3.8-flash-tts"},
            # Excluded image generators
            {"model_id": "microsoft/mai-image-2.7"},
            {"model_id": "krea/k3-edit"},
            # Excluded :free model
            {"model_id": "cohere/north-mini-code:free"},
            # Excluded because absent from openrouter_models.json (endpoint-only utility)
            {"model_id": "custom/endpoint-only-utility"},
        ]
    }

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(fake_zdr_data).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=10.0: FakeResponse())
    count, _ = refresh_openrouter_zdr_catalog()
    assert count == 2

    zdr_ids = [m[0] for m in load_openrouter_zdr_models()]
    assert zdr_ids.count("qwen/qwen4-35b-a3b") == 1
    assert "deepseek/deepseek-v4.1-flash-1017" in zdr_ids

    for excluded in (
        "cohere/embed-v4",
        "openai/text-embedding-3-large",
        "baai/bge-m3",
        "cohere/rerank-4-pro",
        "amazon/rerank-v1",
        "elevenlabs/eleven-v4",
        "openai/whisper-large-v3",
        "deepgram/nova-3",
        "microsoft/mai-transcribe-2.5",
        "google/gemini-3.8-flash-tts",
        "microsoft/mai-image-2.7",
        "krea/k3-edit",
        "cohere/north-mini-code:free",
        "custom/endpoint-only-utility",
    ):
        assert excluded not in zdr_ids

    # Stale unfiltered ZDR cache on disk is also filtered cleanly at load time
    (completions_dir / "openrouter_zdr_models.json").write_text(
        json.dumps(fake_zdr_data), encoding="utf-8"
    )
    stale_zdr_ids = [m[0] for m in load_openrouter_zdr_models()]
    assert "qwen/qwen4-35b-a3b" in stale_zdr_ids
    assert "cohere/embed-v4" not in stale_zdr_ids
    assert "elevenlabs/eleven-v4" not in stale_zdr_ids
    assert "krea/k3-edit" not in stale_zdr_ids


def test_ollama_cloud_tag_normalization() -> None:
    """Verifies deterministic :cloud / -cloud tag normalization."""
    assert to_ollama_cloud_tag("gemma4:31b") == "gemma4:31b-cloud"
    assert to_ollama_cloud_tag("nemotron-3-super") == "nemotron-3-super:cloud"
    assert to_ollama_cloud_tag("gemma4:31b-cloud") == "gemma4:31b-cloud"
    assert to_ollama_cloud_tag("kimi-k2.5:cloud") == "kimi-k2.5:cloud"
    assert to_ollama_cloud_tag("qwen3-coder:480b") == "qwen3-coder:480b-cloud"
    assert to_ollama_cloud_tag("  deepseek-v3.1:671b  ") == "deepseek-v3.1:671b-cloud"


def test_ollama_completion_two_groups_and_fast_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies complete_model for --ollama runs fast 0.3s check and returns two distinct groups."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    # Populate cloud models
    cloud_catalog = tmp_path / ".erboard" / "completions" / "ollama_cloud_models.json"
    cloud_catalog.parent.mkdir(parents=True, exist_ok=True)
    cloud_catalog.write_text(
        json.dumps({"models": ["gemma4:31b-cloud", "nemotron-3-super:cloud"]}),
        encoding="utf-8",
    )

    fake_local_models = {
        "data": [
            {"id": "qwen3.5:9b"},
            {"id": "llama3:latest"},
            {"id": "custom-cloud:cloud"},
        ]
    }

    recorded_timeouts = []

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(fake_local_models).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    mock_urlopen = MagicMock(
        side_effect=lambda req, timeout=0.3: (
            recorded_timeouts.append(timeout),
            FakeResponse(),
        )[1]
    )
    monkeypatch.setattr("urllib.request.urlopen", mock_urlopen)

    mock_ctx = MagicMock()
    mock_ctx.params = {"ollama": True}
    results = complete_model(mock_ctx, "")

    assert len(recorded_timeouts) >= 1
    assert recorded_timeouts[0] == 0.3

    names = [r[0] for r in results]
    descs = {r[0]: r[1] for r in results}

    # Group 1 Local
    assert names[0] == "qwen3.5:9b"
    assert "[RECOMMENDED Local]" in descs["qwen3.5:9b"]
    assert names[1] == "gemma4:26b"
    assert "[RECOMMENDED Local]" in descs["gemma4:26b"]
    assert names[2] == "qwen3.5:4b"
    assert "[RECOMMENDED Local]" in descs["qwen3.5:4b"]
    assert "llama3:latest" in names
    assert descs["llama3:latest"] == "[Local] Installed in local Ollama daemon"

    # Group 2 Cloud comes after Group 1
    idx_rec_local = names.index("qwen3.5:9b")
    idx_rec_cloud = names.index("gemma4:31b-cloud")
    assert idx_rec_local < idx_rec_cloud
    assert "[RECOMMENDED Ollama Cloud]" in descs["gemma4:31b-cloud"]
    assert "[RECOMMENDED Ollama Cloud]" in descs["gpt-oss:120b-cloud"]
    assert "[RECOMMENDED Ollama Cloud]" in descs["kimi-k3.1-pro:cloud"]
    assert "nemotron-3-super:cloud" in names
    assert "[Ollama Cloud]" in descs["nemotron-3-super:cloud"]
    assert "custom-cloud:cloud" in names
    assert "[Ollama Cloud]" in descs["custom-cloud:cloud"]


def test_ollama_excludes_embeddings_rerankers_and_audio_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify embedding, reranker, and TTS/ASR models are excluded while chat/vision stay."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    assert is_excluded_ollama_model("nomic-embed-text:latest") is True
    assert is_excluded_ollama_model("mxbai-embed-large:latest") is True
    assert is_excluded_ollama_model("snowflake-arctic-embed:335m") is True
    assert is_excluded_ollama_model("qwen3-embedding:8b") is True
    assert is_excluded_ollama_model("bge-m3:latest") is True
    assert is_excluded_ollama_model("whisper-large-v3") is True
    assert is_excluded_ollama_model("llava:latest") is False
    assert is_excluded_ollama_model("qwen3.5:9b") is False
    assert is_excluded_ollama_model("qwen3.5:4b") is False

    local_payload = {
        "data": [
            {"id": "qwen3.5:9b"},
            {"id": "qwen3.5:4b"},
            {"id": "llava:latest"},
            {"id": "nomic-embed-text:latest"},
            {"id": "mxbai-embed-large:latest"},
            {"id": "bge-reranker-v2:latest"},
            {"id": "custom-cloud:cloud"},
        ]
    }
    cloud_payload = {
        "models": [
            {"name": "gemma4:31b"},
            {"name": "nomic-embed-text"},
            {"name": "qwen3-embedding"},
            {"name": "whisper-tts"},
        ]
    }

    class FakeResp:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def read(self) -> bytes:
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def fake_urlopen(req: Any, timeout: float = 10.0) -> FakeResp:
        url = getattr(req, "full_url", str(req))
        if "ollama.com/api/tags" in url:
            return FakeResp(cloud_payload)
        return FakeResp(local_payload)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    local_count, _ = refresh_ollama_local_catalog("http://localhost:11434")
    # 3 non-cloud chat models (qwen3.5:9b, qwen3.5:4b, llava:latest); custom-cloud preserved
    assert local_count == 3

    cloud_count, _ = refresh_ollama_cloud_catalog()
    assert cloud_count == 1

    grouped = load_ollama_models_grouped()
    grouped_names = [m[0] for m in grouped]
    assert "qwen3.5:9b" in grouped_names
    assert "qwen3.5:4b" in grouped_names
    assert "llava:latest" in grouped_names
    assert "custom-cloud:cloud" in grouped_names
    assert "nomic-embed-text:latest" not in grouped_names
    assert "mxbai-embed-large:latest" not in grouped_names
    assert "bge-reranker-v2:latest" not in grouped_names
    assert "nomic-embed-text:cloud" not in grouped_names
    assert "qwen3-embedding:cloud" not in grouped_names

    # Stale unfiltered cache on disk is also filtered at load time
    local_cache = tmp_path / ".erboard" / "completions" / "ollama_local_models.json"
    local_cache.write_text(
        json.dumps(
            {"models": ["qwen3.5:9b", "nomic-embed-text:latest", "mxbai-embed-large:latest"]}
        ),
        encoding="utf-8",
    )
    assert load_ollama_local_models() == ["qwen3.5:9b"]
    stale_grouped_names = [m[0] for m in load_ollama_models_grouped()]
    assert "nomic-embed-text:latest" not in stale_grouped_names
    assert "mxbai-embed-large:latest" not in stale_grouped_names


def test_smart_ollama_cloud_recognition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies smart Ollama Cloud model recognition."""
    from erboard.cli import _is_ollama_cloud_model

    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    # 1. Ends with -cloud or :cloud
    assert _is_ollama_cloud_model("gemma4:31b-cloud") is True
    assert _is_ollama_cloud_model("nemotron-3-super:cloud") is True
    assert _is_ollama_cloud_model("custom-model-cloud") is True

    # 2. Present in cloud catalog and not in local daemon
    cloud_catalog = tmp_path / ".erboard" / "completions" / "ollama_cloud_models.json"
    cloud_catalog.parent.mkdir(parents=True, exist_ok=True)
    cloud_catalog.write_text(
        json.dumps({"models": ["gemma4:31b-cloud", "nemotron-3-super:cloud"]}),
        encoding="utf-8",
    )
    local_catalog = tmp_path / ".erboard" / "completions" / "ollama_local_models.json"
    local_catalog.write_text(
        json.dumps({"models": ["qwen3.5:9b"]}),
        encoding="utf-8",
    )

    # Untagged gemma4:31b normalizes to gemma4:31b-cloud which is in cloud catalog and not local
    assert _is_ollama_cloud_model("gemma4:31b") is True

    # qwen3.5:9b is in local daemon -> False
    assert _is_ollama_cloud_model("qwen3.5:9b") is False

    # Completely unknown model not in cloud catalog -> False
    assert _is_ollama_cloud_model("unknown-local-model") is False


def test_models_autocomplete_subcommand_and_options() -> None:
    """Verifies erboard models subcommand and option autocompletions."""
    subcmds = resolve_cli_completions(["erboard", "mod"], 1, "mod")
    assert any(s[0] == "models" for s in subcmds)

    opts = resolve_cli_completions(["erboard", "models", "--"], 2, "--")
    opt_names = [o[0] for o in opts]
    assert "--refresh" in opt_names
    assert "--gemini" in opt_names
    assert "--vertex-ai" in opt_names
    assert "--openrouter" in opt_names
    assert "--zdr" in opt_names
    assert "--ollama" in opt_names


def test_logs_autocomplete_subcommand_options_and_targets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies erboard logs subcommand, options, target, --level, and --agent completions."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    subcmds = resolve_cli_completions(["erboard", "lo"], 1, "lo")
    assert any(s[0] == "logs" for s in subcmds)

    opts = resolve_cli_completions(["erboard", "logs", "-"], 2, "-")
    opt_names = [o[0] for o in opts]
    for flag in ("-f", "--follow", "--path", "--list", "--copy", "--raw", "--level", "--agent"):
        assert flag in opt_names

    logs_root = tmp_path / ".erboard" / "logs"
    (logs_root / "myrepo-abc123").mkdir(parents=True)
    (logs_root / "_global").mkdir(parents=True)
    (logs_root / "_live").mkdir(parents=True)

    targets = [t[0] for t in complete_logs_target(None, "")]
    assert targets[0] == "."
    assert "myrepo-abc123" in targets
    assert "_global" in targets
    assert "_live" not in targets

    pos_res = [t[0] for t in resolve_cli_completions(["erboard", "logs", ""], 2, "")]
    assert "." in pos_res
    assert "myrepo-abc123" in pos_res
    assert "_live" not in pos_res

    lvl_res = [v for v, _ in resolve_cli_completions(["erboard", "logs", "--level", ""], 3, "")]
    assert lvl_res == ["debug", "info", "warning", "error"]
    assert [v for v, _ in complete_log_level(None, "w")] == ["warning"]

    agent_res = [
        v for v, _ in resolve_cli_completions(["erboard", "logs", "--agent", "sec"], 3, "sec")
    ]
    assert "security" in agent_res
    all_agents = [v for v, _ in complete_log_agent(None, "")]
    assert "repository-analyst" in all_agents
    assert "review-synthesis" in all_agents


def test_powershell_completion_script_syntax_and_ps51_safety() -> None:
    """Verifies generated PowerShell completion script is pure ASCII and PS 5.1 compatible."""
    import re

    script = generate_powershell_completion()
    assert script.isascii(), "Generated erboard.ps1 must be 100% pure 7-bit ASCII"

    required_tokens = [
        "Register-ArgumentCompleter -Native",
        "@('erboard', 'erboard.exe', 'erboard.cmd')",
        "CompletionResult",
        "Set-PSReadLineKeyHandler",
        "Spacebar",
        "MenuComplete",
        "Test-ERBoardSpaceTrigger",
        "Get-Module -Name PSReadLine",
    ]
    for token in required_tokens:
        assert token in script, f"Missing expected PowerShell token: {token}"

    # Must NOT contain PowerShell 7-only constructs
    assert "`e" not in script
    assert "??" not in script
    assert "&&" not in script
    assert "||" not in script

    # Must NOT pass 3+ positional arguments to Join-Path (PS 5.1 supports only 2)
    for line in script.splitlines():
        if "Join-Path" in line:
            assert not re.search(r"Join-Path\s+\S+\s+\S+\s+\S+", line), (
                f"3-arg Join-Path is incompatible with PS 5.1: {line}"
            )


def test_powershell_shell_normalization_and_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies normalize_shell_name and detect_shell across POSIX, Windows, and pwsh."""
    assert "powershell" in SUPPORTED_SHELLS
    assert normalize_shell_name("pwsh") == "powershell"
    assert normalize_shell_name("PWSH.EXE") == "powershell"
    assert normalize_shell_name("PowerShell") == "powershell"
    assert normalize_shell_name("zsh") == "zsh"

    # POSIX SHELL takes precedence
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.delenv("PSModulePath", raising=False)
    assert detect_shell() == "zsh"

    # Unset SHELL + PSModulePath -> powershell
    monkeypatch.delenv("SHELL", raising=False)
    monkeypatch.setenv("PSModulePath", "/usr/local/share/powershell/Modules")
    monkeypatch.setattr("erboard.completion.sys.platform", "linux")
    assert detect_shell() == "powershell"

    # Native Windows without bash/zsh/fish SHELL -> powershell
    monkeypatch.setattr("erboard.completion.sys.platform", "win32")
    monkeypatch.delenv("PSModulePath", raising=False)
    assert detect_shell() == "powershell"

    # Git Bash on Windows with SHELL -> bash
    monkeypatch.setenv("SHELL", "/usr/bin/bash")
    assert detect_shell() == "bash"


def test_powershell_completion_install_and_uninstall_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies install_completion and uninstall_completion for powershell/pwsh in sandbox."""
    ps7_profile = tmp_path / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"
    ps51_profile = tmp_path / "Documents" / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1"
    explicit_profile = tmp_path / "custom" / "Microsoft.VSCode_profile.ps1"

    ps7_profile.parent.mkdir(parents=True)
    ps51_profile.parent.mkdir(parents=True)

    initial_ps7 = "# Custom PS7 config\nSet-Alias grep Select-String\n"
    initial_ps51 = "# Custom PS5.1 config\n$ErrorActionPreference = 'Continue'\n"
    initial_explicit = "# Custom VSCode host profile\n"

    ps7_profile.write_text(initial_ps7, encoding="utf-8")
    ps51_profile.write_text(initial_ps51, encoding="utf-8")
    explicit_profile.parent.mkdir(parents=True)
    explicit_profile.write_text(initial_explicit, encoding="utf-8")

    monkeypatch.setenv("ERB_PWSH_PROFILE", str(explicit_profile))

    # 1. Install with "powershell"
    installed = install_completion(shell="powershell", home=tmp_path)
    ps_script = tmp_path / ".erboard" / "completions" / "erboard.ps1"
    assert ps_script.is_file()
    assert ps_script in installed

    for profile_file, expected_user_line in [
        (ps7_profile, "Set-Alias grep Select-String"),
        (ps51_profile, "$ErrorActionPreference = 'Continue'"),
        (explicit_profile, "# Custom VSCode host profile"),
    ]:
        content = profile_file.read_text(encoding="utf-8")
        assert content.isascii(), f"{profile_file.name} must be 100% pure ASCII"
        assert "Join-Path (if" not in content
        assert content.count("# ERBOARD CLI Autocomplete") == 1
        assert "$_erboardBase" in content
        assert "$_erboardComp" in content
        assert "erboard.ps1" in content
        assert "Remove-Variable -Name _erboardBase, _erboardComp" in content
        assert expected_user_line in content

    # 2. Re-install using "pwsh" alias is idempotent (no duplicate blocks)
    install_completion(shell="pwsh", home=tmp_path)
    for profile_file in (ps7_profile, ps51_profile, explicit_profile):
        content_2 = profile_file.read_text(encoding="utf-8")
        assert content_2.isascii()
        assert "Join-Path (if" not in content_2
        assert content_2.count("# ERBOARD CLI Autocomplete") == 1
        assert content_2.count("Remove-Variable -Name _erboardBase, _erboardComp") == 1

    # 3. Verify pwsh AST parse and sandboxed execution when pwsh is available
    if shutil.which("pwsh"):
        installed_ps7 = ps7_profile.read_text(encoding="utf-8")
        parse_cmd = (
            "$code = [Console]::In.ReadToEnd(); "
            "$tokens = $null; $errors = $null; "
            "[System.Management.Automation.Language.Parser]::ParseInput("
            "$code, [ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { "
            "  $errors | ForEach-Object { Write-Error $_.ToString() }; "
            "  exit 1 "
            "}"
        )
        proc_parse = subprocess.run(
            ["pwsh", "-NoProfile", "-Command", parse_cmd],
            input=installed_ps7,
            text=True,
            capture_output=True,
        )
        assert proc_parse.returncode == 0, f"Profile AST parse error:\n{proc_parse.stderr}"

        # Execute installed profile in sandboxed pwsh -NoProfile subprocess (ERB_HOME & HOME paths)
        for use_erb_home in (True, False):
            env = os.environ.copy()
            env["HOME"] = str(tmp_path)
            if use_erb_home:
                env["ERB_HOME"] = str(tmp_path)
            else:
                env.pop("ERB_HOME", None)
            exec_cmd = (
                "Set-StrictMode -Version Latest; "
                "$ErrorActionPreference = 'Stop'; "
                "function Set-Alias { param($Name, $Value) }; "
                f". '{ps7_profile}'; "
                "if (-not (Get-Command Test-ERBoardSpaceTrigger -ErrorAction SilentlyContinue)) { "
                "  Write-Error 'erboard.ps1 was not dot-sourced'; exit 1 "
                "}; "
                "if (Get-Variable -Name _erboardBase,_erboardComp -ErrorAction SilentlyContinue) { "
                "  Write-Error 'Temporary profile hook variables leaked'; exit 1 "
                "}"
            )
            proc_exec = subprocess.run(
                ["pwsh", "-NoProfile", "-Command", exec_cmd],
                env=env,
                text=True,
                capture_output=True,
            )
            assert proc_exec.returncode == 0, (
                f"Profile execution failed (use_erb_home={use_erb_home}):\n"
                f"Stdout: {proc_exec.stdout}\nStderr: {proc_exec.stderr}"
            )

    # 4. Pre-existing legacy broken hook is cleanly replaced on reinstall and stripped on uninstall
    legacy_broken_hook = (
        "# ERBOARD CLI Autocomplete\n"
        "$_erboardComp = Join-Path (if ($env:ERB_HOME) { Join-Path $env:ERB_HOME '.erboard' } "
        "else { Join-Path $HOME '.erboard' }) 'completions\\erboard.ps1'\n"
        "if (Test-Path -LiteralPath $_erboardComp) { . $_erboardComp }\n"
        "Remove-Variable -Name _erboardComp -ErrorAction SilentlyContinue\n"
    )
    ps51_profile.write_text(f"{initial_ps51}\n{legacy_broken_hook}", encoding="utf-8")
    install_completion(shell="powershell", home=tmp_path)
    upgraded_ps51 = ps51_profile.read_text(encoding="utf-8")
    assert "Join-Path (if" not in upgraded_ps51
    assert upgraded_ps51.count("# ERBOARD CLI Autocomplete") == 1
    assert "$_erboardBase" in upgraded_ps51
    assert "$ErrorActionPreference = 'Continue'" in upgraded_ps51

    # Put legacy broken hook back in ps51_profile to verify uninstall strips BOTH new & legacy
    ps51_profile.write_text(f"{initial_ps51}\n{legacy_broken_hook}", encoding="utf-8")

    # 5. Uninstall removes script and strips both new and legacy blocks without touching user lines
    removed = uninstall_completion(home=tmp_path)
    assert len(removed) >= 4
    assert not ps_script.exists()
    assert not (tmp_path / ".erboard" / "completions").exists()

    for profile_file, expected_user_line in [
        (ps7_profile, "Set-Alias grep Select-String"),
        (ps51_profile, "$ErrorActionPreference = 'Continue'"),
        (explicit_profile, "# Custom VSCode host profile"),
    ]:
        cleaned = profile_file.read_text(encoding="utf-8")
        assert "# ERBOARD CLI Autocomplete" not in cleaned
        assert "erboard.ps1" not in cleaned
        assert "_erboardBase" not in cleaned
        assert "_erboardComp" not in cleaned
        assert "Join-Path (if" not in cleaned
        assert "Remove-Variable" not in cleaned
        assert expected_user_line in cleaned

    # 6. Second uninstall is safe and idempotent
    uninstall_completion(home=tmp_path)


def test_cli_completion_commands_powershell(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies erboard completion show/install for powershell/pwsh and pure-ASCII metadata."""
    runner = CliRunner()

    for arg in ("powershell", "pwsh"):
        res = runner.invoke(app, ["completion", "show", arg])
        assert res.exit_code == 0
        assert res.stdout.isascii()
        assert "Register-ArgumentCompleter -Native" in res.stdout
        assert "Test-ERBoardSpaceTrigger" in res.stdout

    # Completion self-listing suggests powershell with pure-ASCII description
    for action in ("install", "show"):
        shell_completions = resolve_cli_completions(["erboard", "completion", action, ""], 3, "")
        shell_map = dict(shell_completions)
        assert "powershell" in shell_map
        assert shell_map["powershell"].isascii()

    # Check SUBCOMMAND_SPECS completion description is pure ASCII and mentions powershell
    sub_map = dict(SUBCOMMAND_SPECS)
    assert "powershell" in sub_map["completion"]
    assert sub_map["completion"].isascii()

    # Install via CLI in sandboxed home
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    explicit_profile = tmp_path / "pwsh_profile.ps1"
    monkeypatch.setenv("ERB_PWSH_PROFILE", str(explicit_profile))

    res_install = runner.invoke(app, ["completion", "install", "powershell"])
    assert res_install.exit_code == 0
    assert (tmp_path / ".erboard" / "completions" / "erboard.ps1").is_file()
    assert explicit_profile.is_file()
    assert "# ERBOARD CLI Autocomplete" in explicit_profile.read_text(encoding="utf-8")

    res_uninstall = runner.invoke(app, ["completion", "uninstall"])
    assert res_uninstall.exit_code == 0
    assert not (tmp_path / ".erboard" / "completions").exists()
    assert "# ERBOARD CLI Autocomplete" not in explicit_profile.read_text(encoding="utf-8")


def test_complete_thinking_level_order_and_cli_integration() -> None:
    """Verifies THINKING_LEVEL_SPECS ordering, pure ASCII descriptions, and shell triggers."""
    expected_order = ["medium", "low", "high", "minimal", "xhigh"]

    assert [name for name, _ in THINKING_LEVEL_SPECS] == expected_order
    all_levels = complete_thinking_level(None, "")
    assert [name for name, _ in all_levels] == expected_order
    for _val, desc in all_levels:
        assert desc.isascii()
        assert len(desc) > 0

    assert [name for name, _ in complete_thinking_level(None, "m")] == ["medium", "minimal"]
    assert [name for name, _ in complete_thinking_level(None, "x")] == ["xhigh"]

    # Option appears in review option specs and CLI completions
    review_opts = [opt for opt, _ in REVIEW_OPTION_SPECS]
    assert "--thinking-level" in review_opts
    opt_desc = dict(REVIEW_OPTION_SPECS)["--thinking-level"]
    assert opt_desc.isascii()

    # Value completions via resolve_cli_completions
    resolved = resolve_cli_completions(["erboard", "review", ".", "--thinking-level"], 4, "")
    assert [name for name, _ in resolved] == expected_order

    # --thinking-level consumes its argument so positional target detection stays accurate
    after_flag = resolve_cli_completions(
        ["erboard", "review", "--thinking-level", "low", ""], 4, ""
    )
    after_vals = [name for name, _ in after_flag]
    assert "." in after_vals

    # Zsh and PowerShell space triggers include --thinking-level
    zsh = generate_zsh_completion()
    assert "--thinking-level" in zsh
    ps = generate_powershell_completion()
    assert "--thinking-level" in ps


def test_parse_thinking_levels_from_markdown() -> None:
    """Verifies thinking.md parsing, non-text exclusions, and legacy 2.5 budget override."""
    sample_md = """
# Thinking

Intro text.

## Controlling thinking {#thinking-levels}

| Model | Default Thinking | Levels Supported |
| :--- | :--- | :--- |
| `gemini-4-hydrogen` | On (high) | low, medium, high, xhigh |
| `gemini-3.8-flash` | On (medium) | low, medium, high |
| `gemini-helium` | On (high) | minimal, low, medium, high, xhigh |
| `gemini-2.5-flash-lite` | Off | low, medium, high |
| `gemini-nano-banana-3` | On (medium) | minimal, low, medium, high |
| `gemini-3.1-flash-lite-image` | On (minimal) | minimal, low, medium, high |
| `gemini-robotics-er-2-preview` | On (low) | low, medium, high |

### Next section

| Model | Default Thinking | Levels Supported |
| :--- | :--- | :--- |
| `gemini-9-ignored` | On (high) | high |
"""
    parsed = parse_thinking_levels_from_markdown(sample_md)

    assert parsed["gemini-4-hydrogen"] == {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["low", "medium", "high", "xhigh"],
    }
    assert parsed["gemini-3.8-flash"] == {
        "enabled_by_default": True,
        "default_level": "medium",
        "supported_levels": ["low", "medium", "high"],
    }
    assert parsed["gemini-helium"] == {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["minimal", "low", "medium", "high", "xhigh"],
    }
    # generateContent rejects thinking_level on Gemini 2.5 models
    assert parsed["gemini-2.5-flash-lite"] == {
        "enabled_by_default": False,
        "default_level": None,
        "supported_levels": [],
    }
    # Non-text models excluded
    assert "gemini-nano-banana-3" not in parsed
    assert "gemini-3.1-flash-lite-image" not in parsed
    assert "gemini-robotics-er-2-preview" not in parsed
    # Subsequent heading stops parsing
    assert "gemini-9-ignored" not in parsed

    # Malformed / missing section returns empty dict safely
    assert parse_thinking_levels_from_markdown("# No section here\n") == {}


def test_refresh_gemini_thinking_levels_catalog_and_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies live fetch writes cache and network errors preserve cache or fall back."""
    import urllib.error
    from unittest.mock import patch

    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    cache_path = tmp_path / ".erboard" / "completions" / GEMINI_THINKING_LEVELS_CACHE

    sample_md = """
## Controlling thinking {#thinking-levels}

| Model | Default Thinking | Levels Supported |
| :--- | :--- | :--- |
| `gemini-3.8-flash` | On (medium) | low, medium, high |
| `gemini-4-hydrogen` | On (high) | low, medium, high, xhigh |
"""

    class _FakeResp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    # 1. Network error with no existing cache writes built-in fallback
    with patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError("offline"),
    ):
        cnt, msg = refresh_gemini_thinking_levels_catalog()
    assert cnt == len(DEFAULT_GEMINI_THINKING_LEVELS)
    assert "fallback" in msg.lower()
    assert cache_path.is_file()
    assert json.loads(cache_path.read_text(encoding="utf-8")) == DEFAULT_GEMINI_THINKING_LEVELS

    # 2. Successful mocked fetch updates cache file
    with patch(
        "urllib.request.urlopen",
        return_value=_FakeResp(sample_md.encode("utf-8")),
    ):
        cnt, _ = refresh_gemini_thinking_levels_catalog()
    assert cnt == 2
    saved = json.loads(cache_path.read_text(encoding="utf-8"))
    assert set(saved.keys()) == {"gemini-3.8-flash", "gemini-4-hydrogen"}

    # 3. Subsequent network error preserves existing valid cache
    with patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError("timeout"),
    ):
        cnt, msg = refresh_gemini_thinking_levels_catalog()
    assert cnt == 2
    assert "preserved" in msg.lower()
    assert set(load_gemini_thinking_levels().keys()) == {"gemini-3.8-flash", "gemini-4-hydrogen"}


def test_resolve_cli_completions_model_aware_thinking_level(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies model-aware filtering, default tagging, variants, and fail-open behavior."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path))

    # gemini-3.8-flash: medium (default), low, high
    res_38 = resolve_cli_completions(
        ["erboard", "review", ".", "--model", "gemini-3.8-flash", "--thinking-level"],
        6,
        "",
    )
    assert [name for name, _ in res_38] == ["medium", "low", "high"]
    res_38_map = dict(res_38)
    assert "[model default]" in res_38_map["medium"]
    assert "[model default]" not in res_38_map["low"]
    assert all(desc.isascii() for _, desc in res_38)

    # gemini-4-hydrogen: medium, low, high (default), xhigh (omits minimal)
    res_h = resolve_cli_completions(
        ["erboard", "review", ".", "--model", "gemini-4-hydrogen", "--thinking-level"],
        6,
        "",
    )
    assert [name for name, _ in res_h] == ["medium", "low", "high", "xhigh"]
    assert "[model default]" in dict(res_h)["high"]

    # gemini-helium and alias gemini-4-helium: all 5 levels
    res_he = resolve_cli_completions(
        ["erboard", "review", ".", "--model", "gemini-helium", "--thinking-level"],
        6,
        "",
    )
    assert [name for name, _ in res_he] == ["medium", "low", "high", "minimal", "xhigh"]
    assert get_model_thinking_info("gemini-4-helium") == get_model_thinking_info("gemini-helium")

    # gemini-2.5-flash-lite: unsupported on generateContent -> []
    res_25 = resolve_cli_completions(
        ["erboard", "review", ".", "--model", "gemini-2.5-flash-lite", "--thinking-level"],
        6,
        "",
    )
    assert res_25 == []

    # gemini-3.1-pro-preview-customtools inherits gemini-3.1-pro-preview
    res_ct = resolve_cli_completions(
        [
            "erboard",
            "review",
            ".",
            "--model",
            "gemini-3.1-pro-preview-customtools",
            "--thinking-level",
        ],
        6,
        "",
    )
    assert [name for name, _ in res_ct] == ["medium", "low", "high"]
    assert "[model default]" in dict(res_ct)["high"]

    # Unknown future model fails open (None) and returns all 5 levels
    assert get_model_thinking_info("gemini-99-future-preview") is None
    res_future = resolve_cli_completions(
        ["erboard", "review", ".", "--model", "gemini-99-future-preview", "--thinking-level"],
        6,
        "",
    )
    assert [name for name, _ in res_future] == ["medium", "low", "high", "minimal", "xhigh"]

    # No --model flag returns all 5 levels
    res_no_model = resolve_cli_completions(
        ["erboard", "review", ".", "--thinking-level"],
        4,
        "",
    )
    assert [name for name, _ in res_no_model] == ["medium", "low", "high", "minimal", "xhigh"]


def test_gemini_model_aliases_excluded_from_catalog_and_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies duplicate alias gemini-4-helium is excluded while gemini-helium stays."""
    from unittest.mock import patch

    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "test-key")

    # Direct filter checks
    assert is_deprecated_or_non_review_gemini_model("gemini-4-helium") is True
    assert is_deprecated_or_non_review_gemini_model("models/gemini-4-helium") is True
    assert is_deprecated_or_non_review_gemini_model("gemini-helium") is False

    # Stale cache on disk containing both canonical and alias IDs
    completions_dir = tmp_path / ".erboard" / "completions"
    completions_dir.mkdir(parents=True, exist_ok=True)
    cache_path = completions_dir / "gemini_models.json"
    cache_path.write_text(
        json.dumps({"models": ["gemini-helium", "gemini-4-helium"]}),
        encoding="utf-8",
    )
    loaded_names = [name for name, _ in load_gemini_models()]
    assert "gemini-helium" in loaded_names
    assert "gemini-4-helium" not in loaded_names

    # Live /v1beta/models refresh containing both canonical and alias IDs
    class _FakeResp:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._body = json.dumps(payload).encode("utf-8")

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    fake_payload = {
        "models": [
            {"name": "models/gemini-helium", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-helium", "supportedGenerationMethods": ["generateContent"]},
        ]
    }
    with patch("urllib.request.urlopen", return_value=_FakeResp(fake_payload)):
        count, _ = refresh_gemini_catalog()

    assert count == 1
    refreshed = json.loads(cache_path.read_text(encoding="utf-8"))["models"]
    assert refreshed == ["gemini-helium"]

    # Manual --model gemini-4-helium still resolves Helium's thinking levels
    alias_info = get_model_thinking_info("gemini-4-helium")
    canonical_info = get_model_thinking_info("gemini-helium")
    assert alias_info == canonical_info
    assert alias_info is not None
    assert [name for name, _ in complete_thinking_level(model="gemini-4-helium")] == [
        "medium",
        "low",
        "high",
        "minimal",
        "xhigh",
    ]


def test_shell_completion_no_trailing_space_and_duplicate_space_guards() -> None:
    """Verify bash, zsh, powershell, and fish prevent trailing and duplicate spaces."""
    # Bash
    bash = generate_bash_completion()
    assert "complete -o nospace -o default -F _erboard_completion erboard" in bash
    assert 'local suffix=" "' not in bash
    assert 'local suffix=""' in bash
    assert 'if [[ "$line_before" != *" " ]]; then' in bash
    assert "_erboard_in_unclosed_quote" in bash

    # Zsh
    zsh = generate_zsh_completion()
    assert "compadd -Q -S '' -V erboard_suggestions -d display_descriptions -a raw_values" in zsh
    assert "_erboard_in_unclosed_quote" in zsh
    zsh_dup_idx = zsh.index('[[ "$LBUFFER" =~ ^[[:space:]]*erboard([[:space:]]+.*)?[[:space:]]$ ]]')
    zsh_self_insert_idx = zsh.index("zle self-insert")
    assert zsh_dup_idx < zsh_self_insert_idx

    # PowerShell
    ps = generate_powershell_completion()
    assert ps.isascii()
    assert "`e" not in ps
    assert "??" not in ps
    assert "&&" not in ps
    assert "||" not in ps
    assert "Test-ERBoardInUnclosedQuote" in ps
    assert "--thinking-level" in ps
    assert "$completionText = if ($value -match '\\s') { \"'$value'\" } else { $value }" in ps
    ps_get_buf_idx = ps.index("GetBufferState([ref]$line, [ref]$cursor)")
    ps_insert_idx = ps.index("Insert(' ')")
    assert ps_get_buf_idx < ps_insert_idx

    # Fish
    fish = generate_fish_completion()
    assert "_erboard_in_unclosed_quote" in fish
    fish_guard_idx = fish.index("commandline -cp")
    fish_dup_pat_idx = fish.index("string match -qr ' $'")
    fish_insert_idx = fish.index("commandline -i ' '")
    assert fish_guard_idx < fish_dup_pat_idx < fish_insert_idx


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed on PATH")
def test_bash_completion_single_space_interactive_flow(tmp_path: Path) -> None:
    """Verify real Bash execution of _erboard_magic_space and _erboard_interactive_menu."""
    bash_script = tmp_path / "erboard.bash"
    bash_script.write_text(generate_bash_completion(), encoding="utf-8")

    # 1. Verify multi-step flow produces exact single spaces and no trailing space.
    #    Also verify reopening menu on trailing space, non-erboard commands, quoted paths,
    #    and safe tokenization (no glob expansion and ignoring text after cursor).
    driver = r"""
set -euo pipefail
source "$1"

LOG_FILE="$2/calls.log"
erboard() {
  local first=1
  for arg in "$@"; do
    if (( first )); then
      printf '%s' "$arg" >> "$LOG_FILE"
      first=0
    else
      printf '|%s' "$arg" >> "$LOG_FILE"
    fi
  done
  printf '\n' >> "$LOG_FILE"
  printf 'review\tMock description\n'
}

assert_eq() {
  local label="$1" actual="$2" expected="$3"
  if [[ "$actual" != "$expected" ]]; then
    printf '%s: expected [%s], got [%s]\n' "$label" "$expected" "$actual" >&2
    exit 1
  fi
}

# Test A: erboard + <Space> adds a single space and triggers _complete at cword=1
READLINE_LINE="erboard"
READLINE_POINT=${#READLINE_LINE}
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "A line" "$READLINE_LINE" "erboard "
assert_eq "A point" "$READLINE_POINT" "8"
assert_eq "A log" "$(cat "$LOG_FILE")" "_complete|--cword|1|--|erboard"

# Test B: reopen menu when line_before already ends with a space (no second space)
READLINE_LINE="erboard review "
READLINE_POINT=${#READLINE_LINE}
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "B line" "$READLINE_LINE" "erboard review "
assert_eq "B point" "$READLINE_POINT" "15"
assert_eq "B log" "$(cat "$LOG_FILE")" "_complete|--cword|2|--|erboard|review"

# Test C: non-erboard command inserts literal space and does NOT trigger completion
READLINE_LINE="git status"
READLINE_POINT=${#READLINE_LINE}
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "C line" "$READLINE_LINE" "git status "
assert_eq "C point" "$READLINE_POINT" "11"
assert_eq "C log" "$(cat "$LOG_FILE")" ""

# Test D: inside unclosed double quote inserts literal space and does NOT trigger completion
READLINE_LINE='erboard review "my'
READLINE_POINT=${#READLINE_LINE}
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "D line" "$READLINE_LINE" 'erboard review "my '
assert_eq "D point" "$READLINE_POINT" "19"
assert_eq "D log" "$(cat "$LOG_FILE")" ""

# Test E: inside unclosed single quote inserts literal space and does NOT trigger completion
READLINE_LINE="erboard review 'my"
READLINE_POINT=${#READLINE_LINE}
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "E line" "$READLINE_LINE" "erboard review 'my "
assert_eq "E point" "$READLINE_POINT" "19"
assert_eq "E log" "$(cat "$LOG_FILE")" ""

# Test F: safe tokenization avoids glob expansion and ignores text after cursor
touch "$2/aaa.txt" "$2/bbb.txt"
cd "$2"
READLINE_LINE="erboard review * --extra"
READLINE_POINT=16
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "F line" "$READLINE_LINE" "erboard review *  --extra"
assert_eq "F point" "$READLINE_POINT" "17"
assert_eq "F log" "$(cat "$LOG_FILE")" "_complete|--cword|3|--|erboard|review|*"

# Test G: quoted path before cursor is tokenized as a single argument
READLINE_LINE='erboard review "my repo"'
READLINE_POINT=${#READLINE_LINE}
: > "$LOG_FILE"
_erboard_magic_space
assert_eq "G line" "$READLINE_LINE" 'erboard review "my repo" '
assert_eq "G point" "$READLINE_POINT" "25"
assert_eq "G log" "$(cat "$LOG_FILE")" "_complete|--cword|3|--|erboard|review|my repo"
"""
    proc = subprocess.run(
        ["bash", "-c", driver, "_", str(bash_script), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Bash behavioral test failed:\n{proc.stdout}\n{proc.stderr}"

    # 2. Verify full interactive multi-step flow through real _erboard_interactive_menu
    menu_driver = r"""
set -euo pipefail
source "$1"

_erboard_draw_menu() { :; }

STEP=0
PICKS=("review" "." "--model" "gemini-3.5-flash-lite" "--thinking-level" "medium")
erboard() {
  printf '%s\tMock item\n' "${PICKS[$STEP]}"
}

READLINE_LINE="erboard"
READLINE_POINT=${#READLINE_LINE}

# Simulate pressing Enter on the first item in _erboard_interactive_menu
read() {
  if [[ "$*" == *"-rsn1"* ]]; then
    key=""
    return 0
  fi
  builtin read "$@"
}
for idx in "${!PICKS[@]}"; do
  STEP=$idx
  _erboard_magic_space
  if ! [[ -t 2 && -r /dev/tty ]]; then
    _erboard_interactive_menu "${PICKS[$idx]}"$'\tMock item'
  fi
done

expected="erboard review . --model gemini-3.5-flash-lite --thinking-level medium"
if [[ "$READLINE_LINE" != "$expected" ]]; then
  printf 'EXPECTED: [%s]\nACTUAL:   [%s]\n' "$expected" "$READLINE_LINE" >&2
  exit 1
fi
if [[ "$READLINE_POINT" -ne ${#expected} ]]; then
  printf 'EXPECTED POINT: %d\nACTUAL POINT:   %d\n' "${#expected}" "$READLINE_POINT" >&2
  exit 1
fi
"""
    menu_script = tmp_path / "erboard_menu_test.bash"
    menu_script.write_text(
        generate_bash_completion().replace(" < /dev/tty", ""),
        encoding="utf-8",
    )
    proc_menu = subprocess.run(
        ["bash", "-c", menu_driver, "_", str(menu_script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_menu.returncode == 0, (
        f"Bash multi-step menu test failed:\n{proc_menu.stdout}\n{proc_menu.stderr}"
    )


def test_bash_completion_atomic_rendering_script_assertions() -> None:
    """Verify Bash completion script uses DEC 2026 sync, cursor toggles, and viewporting."""
    bash = generate_bash_completion()

    # Synchronized output & cursor control sequences
    assert r"\033[?2026h" in bash
    assert r"\033[?2026l" in bash
    assert r"\033[?25l" in bash
    assert r"\033[?25h" in bash
    assert r"\033[K" in bash

    # Viewport windowing & indicators
    assert "scroll_offset" in bash
    assert "visible_count" in bash
    assert "max_visible" in bash
    assert "▲" in bash
    assert "▼" in bash
    assert "stty size" in bash

    # Extended navigation keys
    for key_tok in ('"OA"', '"OB"', '"[5"', '"[6"', '"[1"', '"[4"', '"[H"', '"[F"', '"OH"', '"OF"'):
        assert key_tok in bash

    # _erboard_draw_menu must NOT emit \033[J (only _erboard_close_menu may clear)
    draw_start = bash.index("_erboard_draw_menu() {")
    draw_end = bash.index("_erboard_interactive_menu() {")
    draw_body = bash[draw_start:draw_end]
    assert r"\033[J" not in draw_body

    close_start = bash.index("_erboard_close_menu() {")
    close_end = bash.index("_erboard_draw_menu() {")
    close_body = bash[close_start:close_end]
    assert r"\033[J" in close_body


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed on PATH")
def test_bash_completion_viewport_scrolling_and_atomic_redraw(tmp_path: Path) -> None:
    """Verify real Bash viewport scrolling, DEC 2026 framing, teardown, and anti-wrap bounds."""
    import re

    ansi_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
    menu_script = tmp_path / "erboard_tui.bash"
    menu_script.write_text(
        generate_bash_completion().replace(" < /dev/tty", ""),
        encoding="utf-8",
    )

    items = [
        f"item-{i:02d}\tDescription for option number {i:02d} with extra detail"
        for i in range(1, 21)
    ]

    # 1. Scroll down past viewport with Down, PageDown, Down, Up, then Enter.
    #    With term_rows=12, max_visible = 6, visible_count = 6, redraw_up = 8, close_up = 9.
    driver_enter = r"""
set -euo pipefail
source "$1"
export LINES=12 COLUMNS=80
stty() { printf '12 80\n'; }
shift
READLINE_LINE="erboard review "
READLINE_POINT=${#READLINE_LINE}
_erboard_interactive_menu "$@"
printf '%s' "$READLINE_LINE"
"""
    # Down (idx 0->1), PageDown (1->7, scroll 0->2), Down (7->8, scroll 2->3),
    # Up (8->7, scroll 3), Enter -> selects item-08 (1-indexed: item-08)
    keys_enter = "\x1b[B\x1b[6~\x1b[B\x1b[A\n"
    proc_enter = subprocess.run(
        ["bash", "-c", driver_enter, "_", str(menu_script), *items],
        input=keys_enter,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_enter.returncode == 0, f"stderr={proc_enter.stderr!r}"
    assert proc_enter.stdout == "erboard review item-08", f"got {proc_enter.stdout!r}"

    err = proc_enter.stderr
    assert err.count("\x1b[?2026h") == err.count("\x1b[?2026l")
    assert err.count("\x1b[?2026h") >= 4
    assert "\x1b[?25l" in err
    assert "\x1b[?25h" in err

    frames = err.split("\x1b[?2026h")[1:]
    # Every frame before the final close teardown must NOT contain \x1b[J
    for frame in frames[:-1]:
        assert "\x1b[J" not in frame, f"Unexpected clear-screen in redraw frame: {frame!r}"
    assert "\x1b[J" in frames[-1]

    # Initial draw frame shows down indicator and only the first 6 items
    first_frame = frames[0]
    assert "▼ 14 more" in first_frame
    assert "▲" not in first_frame
    assert "item-01" in first_frame
    assert "item-06" in first_frame
    assert "item-07" not in first_frame
    assert "item-20" not in first_frame

    # Scrolled frame (after Down + PageDown + Down) shows ▲ indicator and item-08
    scrolled_frame = frames[3]
    assert "▲ 3 more" in scrolled_frame
    assert "item-08" in scrolled_frame
    assert "item-01" not in scrolled_frame
    assert "[9/20]" in scrolled_frame

    # Verify redraw cursor-up count is strictly visible_count + 2 = 8 (never >= term_rows=12)
    for frame in frames[1:-1]:
        match = re.search(r"\x1b\[(\d+)A", frame)
        assert match is not None, f"Missing redraw move-up in frame: {frame!r}"
        assert int(match.group(1)) == 8

    # Close teardown moves up visible_count + 3 = 9
    close_match = re.search(r"\x1b\[(\d+)A", frames[-1])
    assert close_match is not None
    assert int(close_match.group(1)) == 9

    # 2. Verify Esc cancel leaves READLINE_LINE untouched and restores cursor + closes sync
    proc_esc = subprocess.run(
        ["bash", "-c", driver_enter, "_", str(menu_script), *items],
        input="\x1b[B\x1b",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_esc.returncode == 0
    assert proc_esc.stdout == "erboard review "
    assert "\x1b[?25l" in proc_esc.stderr
    assert "\x1b[?25h" in proc_esc.stderr
    assert proc_esc.stderr.count("\x1b[?2026h") == proc_esc.stderr.count("\x1b[?2026l")

    # 3. Verify narrow terminal (12x50) keeps every visible rendered line <= 49 columns
    narrow_items = [
        f"very-long-option-name-{i:02d}-extra\tVery long description text that would wrap"
        for i in range(1, 15)
    ]
    driver_narrow = r"""
set -euo pipefail
source "$1"
export LINES=12 COLUMNS=50
stty() { printf '12 50\n'; }
shift
READLINE_LINE="erboard review "
READLINE_POINT=${#READLINE_LINE}
_erboard_interactive_menu "$@"
"""
    proc_narrow = subprocess.run(
        ["bash", "-c", driver_narrow, "_", str(menu_script), *narrow_items],
        input="\x1b[6~\x1b",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_narrow.returncode == 0
    narrow_frames = proc_narrow.stderr.split("\x1b[?2026h")[1:-1]
    assert len(narrow_frames) >= 2
    for frame in narrow_frames:
        plain = ansi_re.sub("", frame)
        for raw_line in plain.split("\n"):
            line = raw_line.replace("\r", "")
            if not line:
                continue
            assert len(line) <= 49, f"Rendered line exceeded 49 cols ({len(line)}): {line!r}"
