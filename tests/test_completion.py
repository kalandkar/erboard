from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from erb.cli import app
from erb.completion import (
    ANALYZE_OPTION_SPECS,
    DASHBOARD_OPTION_SPECS,
    EVIDENCE_OPTION_SPECS,
    FAIL_ON_SPECS,
    MODEL_SPECS_ALL,
    OUTPUT_FORMAT_SPECS,
    PROFILE_SPECS,
    PROVIDER_SPECS,
    REVIEW_OPTION_SPECS,
    SETUP_OPTION_SPECS,
    SPECIALIST_AGENT_SPECS,
    SUBCOMMAND_SPECS,
    complete_dashboard_target,
    complete_fail_on,
    complete_model,
    complete_output_format,
    complete_profile,
    complete_provider,
    complete_skip_agents,
    complete_vertex_location,
    generate_bash_completion,
    generate_fish_completion,
    generate_zsh_completion,
    install_completion,
    resolve_cli_completions,
    run_cli_completion,
    uninstall_completion,
)


def test_subcommand_relevance_ordering() -> None:
    """Verifies resolve_cli_completions(["erb"], 1, "") returns review as #0, dashboard as #1,

    reports as #2, and setup as #3 (not alphabetical analyze), each with its description.
    """
    completions = resolve_cli_completions(["erb"], 1, "")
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


def test_review_options_relevance_ordering() -> None:
    """Verifies erb review . - suggests --profile, --hiring-signals, --skip, --fail-on."""
    completions = resolve_cli_completions(["erb", "review", ".", "-"], 3, "-")
    assert len(completions) >= 4

    opts = [c[0] for c in completions]
    assert opts[0] == "--profile"
    assert opts[1] == "--hiring-signals"
    assert opts[2] == "--skip"
    assert opts[3] == "--fail-on"
    assert "--no-confirmation" in opts
    assert "-y" in opts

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
        ["erb", "review", ".", "--profile", "quality,sec"], 4, "quality,sec"
    )
    assert len(cli_res) == 1
    assert cli_res[0][0] == "quality,security"

    # Multiple --profile flags
    multi_res = resolve_cli_completions(
        ["erb", "review", ".", "--profile", "quality", "--profile", "sec"], 6, "sec"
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
        "erb.reporting.html_dashboard.list_available_projects",
        lambda: [{"project_name": "demo-repo", "dir_name": "demo-repo"}],
    )

    res = complete_dashboard_target(None, "")
    targets = [r[0] for r in res]
    assert targets == [".", "demo-repo", "all"]
    assert res[0] == (".", "Current working directory repository")
    assert res[1] == ("demo-repo", "Saved project report in ~/.erb/reports/")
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
    assert "_erb_magic_space" in zsh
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
    assert "\\r%s(Press <Tab> to insert '%s'" in bash
    assert "_erb_interactive_menu" in bash
    assert "selected_idx" in bash
    assert "_erb_magic_space" in bash
    assert "bind -x" in bash
    assert "complete -o default -F _erb_completion erb" in bash

    fish = generate_fish_completion()
    assert "1d4ed8" in fish
    assert "-k" in fish
    assert "_erb_magic_space" in fish
    assert "bind ' ' _erb_magic_space" in fish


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
        MODEL_SPECS_ALL,
        DASHBOARD_OPTION_SPECS,
        SETUP_OPTION_SPECS,
    ]
    for spec_list in all_specs:
        for val, desc in spec_list:
            for ch in val + desc:
                assert ord(ch) <= 127, f"Non-ASCII character {ch!r} found in {val} -> {desc}"


def test_completion_install_and_uninstall_idempotent(tmp_path: Path) -> None:
    """Uses a temporary HOME directory with mock .bashrc and .zshrc files to verify

    erb completion install writes ~/.erb/completions/ and adds the source block once,
    and erb completion uninstall cleanly removes it without modifying existing user lines.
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
    assert (tmp_path / ".erb" / "completions" / "erb.bash").is_file()
    assert (tmp_path / ".erb" / "completions" / "erb.zsh").is_file()

    bashrc_content = mock_bashrc.read_text(encoding="utf-8")
    assert "# ERB CLI Autocomplete" in bashrc_content
    assert 'source "$HOME/.erb/completions/erb.bash"' in bashrc_content
    assert "export PATH=/usr/bin:$PATH" in bashrc_content

    zshrc_content = mock_zshrc.read_text(encoding="utf-8")
    assert "# ERB CLI Autocomplete" in zshrc_content
    assert 'source "$HOME/.erb/completions/erb.zsh"' in zshrc_content
    assert "export THEME=awesome" in zshrc_content

    # 2. Re-install is idempotent (does not duplicate lines)
    install_completion(home=tmp_path)
    bashrc_content_2 = mock_bashrc.read_text(encoding="utf-8")
    assert bashrc_content_2.count("# ERB CLI Autocomplete") == 1
    assert bashrc_content_2.count('source "$HOME/.erb/completions/erb.bash"') == 1

    # 3. Uninstall cleanly removes ERB completions and preserves user lines
    removed = uninstall_completion(home=tmp_path)
    assert len(removed) >= 2
    assert not (tmp_path / ".erb" / "completions").exists()

    bashrc_cleaned = mock_bashrc.read_text(encoding="utf-8")
    assert "# ERB CLI Autocomplete" not in bashrc_cleaned
    assert "erb.bash" not in bashrc_cleaned
    assert "export PATH=/usr/bin:$PATH" in bashrc_cleaned
    assert "alias ll='ls -l'" in bashrc_cleaned

    zshrc_cleaned = mock_zshrc.read_text(encoding="utf-8")
    assert "# ERB CLI Autocomplete" not in zshrc_cleaned
    assert "erb.zsh" not in zshrc_cleaned
    assert "export THEME=awesome" in zshrc_cleaned

    # 4. Uninstall again is safe
    uninstall_completion(home=tmp_path)


def test_cli_completion_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies erb completion CLI subcommands (show, install, uninstall)."""
    runner = CliRunner()

    # Show bash
    res_bash = runner.invoke(app, ["completion", "show", "bash"])
    assert res_bash.exit_code == 0
    assert "_erb_completion" in res_bash.stdout
    assert "48;5;25" in res_bash.stdout

    # Show zsh
    res_zsh = runner.invoke(app, ["completion", "show", "zsh"])
    assert res_zsh.exit_code == 0
    assert "_erb_magic_space" in res_zsh.stdout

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
    assert (tmp_path / ".erb" / "completions" / "erb.bash").is_file()

    res_uninstall = runner.invoke(app, ["completion", "uninstall"])
    assert res_uninstall.exit_code == 0
    assert "Uninstalled ERB autocomplete scripts" in res_uninstall.stdout
    assert not (tmp_path / ".erb" / "completions").exists()


def test_cli_hidden_complete_subcommand() -> None:
    """Verifies erb _complete hidden command via Typer runner and direct function."""
    runner = CliRunner()
    res = runner.invoke(app, ["_complete", "--cword", "1", "--", "erb"])
    assert res.exit_code == 0
    assert "review\tExecute an AI engineering review" in res.stdout
    assert "dashboard\tOpen or serve" in res.stdout

    # Direct run_cli_completion
    ret = run_cli_completion(["--cword", "3", "--", "erb", "review", ".", "-"])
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
    completions = resolve_cli_completions(
        ["erb", "review", ".", "--vertex-location"], 4, ""
    )
    assert len(completions) == 23
    assert completions[0][0] == "global"
    assert completions[1][0] == "us-central1"


def test_resolve_cli_completions_vertex_options_present() -> None:
    """Verifies review options include vertex flags (--vertex-ai, --vertex, etc.)."""
    completions = resolve_cli_completions(["erb", "review", ".", "-"], 3, "-")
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
    initial = resolve_cli_completions(["erb", subcmd], 2, "")
    assert initial[0] == (".", "Current working directory repository")
    vals = [v for v, _ in initial]
    assert "Android" not in vals
    assert "Documents" not in vals
    assert all("Local directory:" not in desc for _, desc in initial)

    expected_first_opt = "--profile" if subcmd == "review" else "--output"
    assert initial[1][0] == expected_first_opt

    # 2. After positional target '.': only --options, no '.' repeated
    after_dot = resolve_cli_completions(["erb", subcmd, "."], 3, "")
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

    completions = resolve_cli_completions(["erb", "review", "--profile", "full"], 4, "")
    assert completions[0] == (".", "Current working directory repository")
    assert completions[1][0] == "--profile"
    assert all("Local directory:" not in desc for _, desc in completions)

    # Value-taking freeform flags like --output wait for filename rather than suggesting options
    assert resolve_cli_completions(["erb", "review", ".", "--output"], 4, "") == []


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
        "erb.reporting.html_dashboard.list_available_projects",
        lambda: [{"project_name": "saved-proj", "dir_name": "saved-proj"}],
    )

    initial = resolve_cli_completions(["erb", subcmd], 2, "")
    vals = [v for v, _ in initial]
    assert vals[:3] == [".", "saved-proj", "all"]
    assert "--hiring-signals" in vals
    assert "--refresh-ui" in vals
    assert "Android" not in vals
    assert "Documents" not in vals
    assert all("Local directory:" not in desc for _, desc in initial)

    # Once a target is provided, suggest only dashboard options
    after_target = resolve_cli_completions(["erb", subcmd, "."], 3, "")
    after_vals = [v for v, _ in after_target]
    assert "." not in after_vals
    assert "saved-proj" not in after_vals
    assert "all" not in after_vals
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
    flag_completions = resolve_cli_completions(["erb", "review", ".", "--z"], 3, "--z")
    assert any(opt == "--zdr" for opt, _ in flag_completions)

    # 2. --zdr with --openrouter prioritizes openrouter__zdr_models.json and filters :free
    catalog_path = tmp_path / ".erb" / "completions" / "openrouter__zdr_models.json"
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
        ["erb", "review", ".", "--openrouter", "--zdr", "--model", ""],
        6,
        "",
    )
    model_ids = [val for val, _ in completions]
    assert model_ids[0] == "openai/gpt-4.1"
    assert "anthropic/claude-3.5-sonnet" in model_ids
    assert all(not m.endswith(":free") and m != "openrouter/free" for m in model_ids)

    # 3. ERB_OPENROUTER_ZDR=1 also triggers ZDR catalog & filtering for OpenRouter
    monkeypatch.setenv("ERB_OPENROUTER_ZDR", "1")
    mock_ctx = MagicMock()
    mock_ctx.params = {"openrouter": True}
    ctx_models = [val for val, _ in complete_model(mock_ctx, "")]
    assert ctx_models[0] == "openai/gpt-4.1"
    assert all(not m.endswith(":free") and m != "openrouter/free" for m in ctx_models)
