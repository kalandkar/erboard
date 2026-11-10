from __future__ import annotations

import os
import shlex
import sys
import time
from pathlib import Path
from typing import Any

# Fast-path early intercept for shell autocompletion before heavy imports (< 30ms latency)
if len(sys.argv) > 1 and sys.argv[1] == "_complete":
    from erb.completion import run_cli_completion

    sys.exit(run_cli_completion(sys.argv[2:]))

import typer
import typer.rich_utils
from rich.console import Console
from rich.json import JSON

from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.agents.runner import AgentRunner
from erb.completion import (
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
    uninstall_completion,
)
from erb.evidence.selector import EvidenceSelector
from erb.llm.config import LLMProviderName
from erb.llm.errors import (
    AuthCircuitBreakerError,
    LLMConfigurationError,
    VertexConfigurationError,
)
from erb.llm.factory import create_llm_provider
from erb.policy import (
    FailureThreshold,
    ReviewPolicy,
    ReviewPolicyEvaluator,
)
from erb.progress import CLIProgressReporter
from erb.reporting import (
    FinalReviewReport,
    OutputFormat,
    ReportFormatter,
)
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.agent_config import AgentConfigLoader
from erb.review.config import resolve_review_config
from erb.review.dependencies import AgentDependencyResolver
from erb.review.profile_resolver import ReviewProfileResolver
from erb.review.profiles import ReviewProfile
from erb.review.skip import parse_skip_agents, validate_skip_agents

# Ensure help suggestion command text is clearly visible (white/grey) instead of dark blue
typer.rich_utils.RICH_HELP = "Try [white]'{command_path} {help_option}'[/] for help."

app = typer.Typer(
    name="erb",
    help="AI-powered engineering review board.",
)

console = Console()

REPOSITORY_ARGUMENT = typer.Argument(
    ...,
    exists=True,
    file_okay=False,
    dir_okay=True,
    readable=True,
)


@app.callback()
def main(
    ctx: typer.Context,
    gemini: bool = typer.Option(
        False,
        "--gemini",
        help="Use Google Gemini.",
    ),
    vertex_ai: bool = typer.Option(
        False,
        "--vertex-ai",
        "--vertex",
        help="Use Google Cloud Vertex AI.",
    ),
    openrouter: bool = typer.Option(
        False,
        "--openrouter",
        help="Use OpenRouter.",
    ),
    ollama: bool = typer.Option(
        False,
        "--ollama",
        help="Use local Ollama.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="LLM model override.",
        autocompletion=complete_model,
    ),
    format: OutputFormat | None = typer.Option(
        None,
        "--format",
        "--output-format",
        help="Report format.",
        autocompletion=complete_output_format,
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Enable developer debug output (e.g. Ollama thinking traces).",
    ),
) -> None:
    if vertex_ai and openrouter:
        raise typer.BadParameter(
            "Choose only one of --vertex-ai, --openrouter, or --ollama.",
        )
    if vertex_ai and ollama:
        raise typer.BadParameter(
            "Choose only one of --vertex-ai, --openrouter, or --ollama.",
        )
    if gemini and openrouter:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )
    if gemini and ollama:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )
    if openrouter and ollama:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )

    selected_provider = None
    if vertex_ai and gemini:
        err_console = Console(stderr=True)
        err_console.print("Note: --gemini and --vertex-ai both given; using Vertex AI.")
        selected_provider = LLMProviderName.VERTEX_AI
    elif vertex_ai:
        selected_provider = LLMProviderName.VERTEX_AI
    elif gemini:
        selected_provider = LLMProviderName.GEMINI
    elif openrouter:
        selected_provider = LLMProviderName.OPENROUTER
    elif ollama:
        selected_provider = LLMProviderName.OLLAMA

    ctx.ensure_object(dict)
    if vertex_ai and gemini:
        ctx.obj["_gemini_vertex_note_printed"] = True
    ctx.obj["provider"] = selected_provider
    ctx.obj["model"] = model
    ctx.obj["format"] = format
    ctx.obj["debug"] = debug


@app.command()
def version() -> None:
    """Display the ERB version."""
    from erb import __version__

    console.print(
        f"Engineering Review Board {__version__}",
    )


@app.command()
def hello() -> None:
    """Verify that the CLI is working."""
    console.print(
        "Engineering Review Board is ready.",
    )


@app.command(name="setup")
def setup(
    provider: str | None = typer.Option(
        None,
        "--provider",
        "-p",
        help="LLM provider to configure (gemini, vertex-ai, openrouter, ollama).",
        autocompletion=complete_provider,
    ),
    api_key: str | None = typer.Option(
        None,
        "--api-key",
        "-k",
        help="API key for the selected provider.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        "-m",
        help="Model name override.",
        autocompletion=complete_model,
    ),
    vertex_project: str | None = typer.Option(
        None,
        "--vertex-project",
        help="Google Cloud Project ID for Vertex AI.",
    ),
    vertex_location: str | None = typer.Option(
        None,
        "--vertex-location",
        help="Vertex AI region / location (e.g. global, us-central1).",
        autocompletion=complete_vertex_location,
    ),
    non_interactive: bool = typer.Option(
        False,
        "--non-interactive",
        help="Run without interactive prompts (requires flags for missing values).",
    ),
) -> None:
    """Interactively configure ~/.erb/.env with provider credentials and defaults."""
    from erb.llm.defaults import DEFAULT_MODELS
    from erb.llm.settings import (
        ensure_vertex_locations_file,
        get_global_env_path,
        load_vertex_locations,
        save_global_env_vars,
    )

    env_path = get_global_env_path()

    if non_interactive:
        raw_prov = (provider or "gemini").lower().replace("_", "-")
        if raw_prov in ("vertex", "vertexai", "vertex-ai"):
            chosen_provider = "vertex-ai"
        else:
            chosen_provider = raw_prov

        if chosen_provider not in ("gemini", "vertex-ai", "openrouter", "ollama"):
            err_console = Console(stderr=True)
            err_console.print(
                f"Error: Invalid provider '{chosen_provider}'. "
                "Choose gemini, vertex-ai, openrouter, or ollama."
            )
            raise typer.Exit(code=2)

        to_save: dict[str, str] = {}
        if chosen_provider == "vertex-ai":
            ensure_vertex_locations_file()
            to_save["ERB_LLM_PROVIDER"] = "vertex-ai"
            if vertex_project:
                to_save["ERB_VERTEX_PROJECT"] = vertex_project
                to_save["ERB_VERTEX_LOCATION"] = vertex_location or "global"
            elif api_key:
                to_save["ERB_VERTEX_API_KEY"] = api_key
            else:
                err_console = Console(stderr=True)
                err_console.print(
                    "Error: Either --vertex-project or --api-key is required in non-interactive "
                    "mode for vertex-ai."
                )
                raise typer.Exit(code=2)

            model_to_use = model or DEFAULT_MODELS[LLMProviderName.VERTEX_AI]
            to_save["ERB_LLM_MODEL"] = model_to_use
            save_global_env_vars(to_save)
            console.print(f"Configuration saved to {env_path}")
            return

        if chosen_provider in ("gemini", "openrouter"):
            if not api_key:
                err_console = Console(stderr=True)
                err_console.print(
                    f"Error: --api-key is required in non-interactive mode for {chosen_provider}."
                )
                raise typer.Exit(code=2)
            key_var = (
                "ERB_GEMINI_API_KEY" if chosen_provider == "gemini" else "ERB_OPENROUTER_API_KEY"
            )
            to_save[key_var] = api_key

        model_to_use = model or DEFAULT_MODELS[LLMProviderName(chosen_provider)]
        if chosen_provider == "gemini":
            to_save["ERB_LLM_MODEL"] = model_to_use
        elif chosen_provider == "openrouter":
            to_save["ERB_OPENROUTER_MODEL"] = model_to_use
        elif chosen_provider == "ollama":
            to_save["ERB_OLLAMA_MODEL"] = model_to_use

        save_global_env_vars(to_save)
        console.print(f"Configuration saved to {env_path}")
        return

    try:
        console.print(
            "\n[bold cyan]============================================================[/bold cyan]"
        )
        console.print("[bold cyan]         Engineering Review Board (ERB) Setup[/bold cyan]")
        console.print(
            "[bold cyan]============================================================[/bold cyan]"
        )
        console.print(f"Global configuration: [bold]{env_path}[/bold]\n")

        raw_prov = (provider or "gemini").lower().replace("_", "-")
        if raw_prov in ("vertex", "vertexai", "vertex-ai"):
            default_prov = "vertex-ai"
        else:
            default_prov = raw_prov

        console.print("Supported Providers:")
        console.print("  [bold]1. gemini[/bold]      (Google Gemini - Recommended)")
        console.print("  [bold]2. vertex-ai[/bold]   (Google Cloud Vertex AI - Enterprise)")
        console.print("  [bold]3. openrouter[/bold]  (OpenRouter - Multi-provider)")
        console.print("  [bold]4. ollama[/bold]      (Local Ollama - Offline/Private)\n")

        prov_input = typer.prompt(
            "Select provider [gemini/vertex-ai/openrouter/ollama]",
            default=default_prov,
        )
        prov_cleaned = prov_input.strip().lower().replace("_", "-")
        if prov_cleaned in ("1", "gemini"):
            prov = "gemini"
        elif prov_cleaned in ("2", "vertex-ai", "vertex", "vertexai"):
            prov = "vertex-ai"
        elif prov_cleaned in ("3", "openrouter"):
            prov = "openrouter"
        elif prov_cleaned in ("4", "ollama"):
            prov = "ollama"
        else:
            prov = prov_cleaned

        if prov not in ("gemini", "vertex-ai", "openrouter", "ollama"):
            err_console = Console(stderr=True)
            err_console.print(f"Error: Unknown provider '{prov}'.")
            raise typer.Exit(code=2)

        to_save = {}

        if prov == "vertex-ai":
            ensure_vertex_locations_file()
            console.print("\n[bold blue]Vertex AI Authentication Mode:[/bold blue]")
            console.print(
                "  [bold][1][/bold] Google Cloud Project + Location "
                "(ADC / IAM - Recommended for Enterprise & Data Residency)"
            )
            console.print("  [bold][2][/bold] Vertex AI API Key (Express Mode)\n")
            mode_choice = typer.prompt(
                "Select authentication mode [1/2]", default="1"
            ).strip().lower()

            if mode_choice in ("2", "api-key", "key", "express"):
                key_val = api_key
                if not key_val:
                    key_val = typer.prompt(
                        "Enter Vertex AI API Key",
                        hide_input=True,
                        default="",
                    ).strip()
                    while not key_val:
                        console.print("[red]API key is required for Vertex AI API Key Mode.[/red]")
                        key_val = typer.prompt(
                            "Enter Vertex AI API Key",
                            hide_input=True,
                            default="",
                        ).strip()

                default_model = DEFAULT_MODELS[LLMProviderName.VERTEX_AI]
                model_input = model
                if model_input is None:
                    model_prompt = typer.prompt(
                        "Default model for vertex-ai",
                        default=default_model,
                    )
                    model_input = model_prompt.strip() or default_model

                to_save["ERB_LLM_PROVIDER"] = "vertex-ai"
                to_save["ERB_VERTEX_API_KEY"] = key_val
                to_save["ERB_LLM_MODEL"] = model_input

            else:
                proj = vertex_project
                if not proj:
                    proj = typer.prompt(
                        "Enter Google Cloud Project ID (ERB_VERTEX_PROJECT)",
                        default="",
                    ).strip()
                    while not proj:
                        console.print(
                            "[red]GCP project ID is required for Vertex AI project mode.[/red]"
                        )
                        proj = typer.prompt(
                            "Enter Google Cloud Project ID (ERB_VERTEX_PROJECT)",
                            default="",
                        ).strip()

                locations = load_vertex_locations()
                from rich import box
                from rich.table import Table

                table = Table(
                    title=(
                        "Select ERB_VERTEX_LOCATION (Vertex AI Region from "
                        "~/.erb/vertex_locations.json):"
                    ),
                    box=box.ROUNDED,
                    border_style="blue",
                    header_style="bold blue",
                    show_header=True,
                )
                table.add_column("#", justify="right", style="cyan", no_wrap=True)
                table.add_column("Location Slug", style="bold blue", no_wrap=True)
                table.add_column("Region / Description", style="bright_white")

                for idx, loc_item in enumerate(locations, start=1):
                    slug = loc_item.get("slug", "")
                    name = loc_item.get("name", "")
                    is_rec = loc_item.get("recommended", False)
                    if idx == 1:
                        num_str = "▸1"
                    elif is_rec:
                        num_str = f"★{idx}"
                    else:
                        num_str = f" {idx}"
                    desc_str = f"{name}    ★" if is_rec else name
                    table.add_row(num_str, slug, desc_str)

                console.print(table)
                loc_input = typer.prompt(
                    "Select location [1-23 / slug]",
                    default=vertex_location or "global",
                ).strip()

                if not loc_input:
                    loc = "global"
                elif loc_input.isdigit() and 1 <= int(loc_input) <= len(locations):
                    loc = locations[int(loc_input) - 1]["slug"]
                else:
                    loc = loc_input

                default_model = DEFAULT_MODELS[LLMProviderName.VERTEX_AI]
                model_input = model
                if model_input is None:
                    model_prompt = typer.prompt(
                        "Default model for vertex-ai",
                        default=default_model,
                    )
                    model_input = model_prompt.strip() or default_model

                to_save["ERB_LLM_PROVIDER"] = "vertex-ai"
                to_save["ERB_VERTEX_PROJECT"] = proj
                to_save["ERB_VERTEX_LOCATION"] = loc
                to_save["ERB_LLM_MODEL"] = model_input

        elif prov == "gemini":
            key_val = api_key
            if not key_val:
                key_val = typer.prompt(
                    "Enter Google Gemini API key (from https://aistudio.google.com)",
                    hide_input=True,
                    default="",
                )
            if key_val.strip():
                to_save["ERB_GEMINI_API_KEY"] = key_val.strip()

        elif prov == "openrouter":
            key_val = api_key
            if not key_val:
                key_val = typer.prompt(
                    "Enter OpenRouter API key (from https://openrouter.ai/keys)",
                    hide_input=True,
                    default="",
                )
            if key_val.strip():
                to_save["ERB_OPENROUTER_API_KEY"] = key_val.strip()

        if prov in ("gemini", "openrouter", "ollama"):
            default_model = DEFAULT_MODELS[LLMProviderName(prov)]
            model_input = model
            if model_input is None:
                model_prompt = typer.prompt(
                    f"Default model for {prov}",
                    default=default_model,
                )
                model_input = model_prompt.strip() or default_model

            if prov == "gemini":
                to_save["ERB_LLM_MODEL"] = model_input
            elif prov == "openrouter":
                to_save["ERB_OPENROUTER_MODEL"] = model_input
            elif prov == "ollama":
                to_save["ERB_OLLAMA_MODEL"] = model_input

        save_global_env_vars(to_save)
        console.print(f"\n[green]✓ Configuration successfully saved to {env_path}[/green]")
        console.print("\nYou're all set! Run your first review with:")
        console.print("  [bold]erb review .[/bold]\n")
    except EOFError:
        err_console = Console(stderr=True)
        err_console.print(
            "Error: Non-interactive environment detected. Run with --non-interactive "
            "and provide --provider, --api-key, and --model."
        )
        raise typer.Exit(code=2) from None
    except KeyboardInterrupt:
        raise typer.Exit(code=130) from None


@app.command(name="configure", hidden=True)
def configure(
    provider: str | None = typer.Option(None, "--provider", "-p"),
    api_key: str | None = typer.Option(None, "--api-key", "-k"),
    model: str | None = typer.Option(None, "--model", "-m"),
    vertex_project: str | None = typer.Option(None, "--vertex-project"),
    vertex_location: str | None = typer.Option(None, "--vertex-location"),
    non_interactive: bool = typer.Option(False, "--non-interactive"),
) -> None:
    """Alias for erb setup."""
    setup(
        provider=provider,
        api_key=api_key,
        model=model,
        vertex_project=vertex_project,
        vertex_location=vertex_location,
        non_interactive=non_interactive,
    )


@app.command()
def analyze(
    repository: Path = REPOSITORY_ARGUMENT,
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write JSON output to file instead of stdout.",
    ),
) -> None:
    """Analyze repository structure."""

    intelligence = RepositoryAnalyzer(
        repository,
    ).analyze()

    json_str = intelligence.model_dump_json(
        indent=2,
    )

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json_str + "\n", encoding="utf-8")
    elif not sys.stdout.isatty():
        typer.echo(json_str)
    else:
        console.print(
            JSON(
                json_str
            )
        )


@app.command()
def evidence(
    repository: Path = REPOSITORY_ARGUMENT,
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write JSON output to file instead of stdout.",
    ),
) -> None:
    """Display selected repository evidence."""

    intelligence = RepositoryAnalyzer(
        repository,
    ).analyze()

    context = EvidenceSelector(
        repository,
    ).select(
        intelligence,
    )

    json_str = context.model_dump_json(
        indent=2,
    )

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json_str + "\n", encoding="utf-8")
    elif not sys.stdout.isatty():
        typer.echo(json_str)
    else:
        console.print(
            JSON(
                json_str
            )
        )


@app.command(
    help=(
        "Run an AI engineering review "
        "(with optional hiring signals assessment)."
    ),
)
def review(
    ctx: typer.Context,
    repository: Path = REPOSITORY_ARGUMENT,
    format: OutputFormat | None = typer.Option(
        None,
        "--format",
        "--output-format",
        help="Report format.",
        autocompletion=complete_output_format,
    ),
    fail_on: FailureThreshold = typer.Option(
        FailureThreshold.NONE,
        "--fail-on",
        help="Fail when findings meet or exceed this severity.",
        autocompletion=complete_fail_on,
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write the report to a file instead of standard output.",
    ),
    gemini: bool = typer.Option(
        False,
        "--gemini",
        help="Use Google Gemini.",
    ),
    vertex_ai: bool = typer.Option(
        False,
        "--vertex-ai",
        "--vertex",
        help="Use Google Cloud Vertex AI.",
    ),
    openrouter: bool = typer.Option(
        False,
        "--openrouter",
        help="Use OpenRouter.",
    ),
    ollama: bool = typer.Option(
        False,
        "--ollama",
        help="Use local Ollama.",
    ),
    vertex_project: str | None = typer.Option(
        None,
        "--vertex-project",
        help="Google Cloud Project ID for Vertex AI.",
    ),
    vertex_location: str | None = typer.Option(
        None,
        "--vertex-location",
        help="Vertex AI region / location (e.g. global, us-central1).",
        autocompletion=complete_vertex_location,
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="LLM model override.",
        autocompletion=complete_model,
    ),
    profile: list[str] = typer.Option(
        [ReviewProfile.AUTO.value],
        "--profile",
        help=(
            "Review profile to execute ('auto' selects context-appropriate agents; "
            "'hiring-signals' is a dedicated workflow enabled via "
            "--hiring-signals or --profile hiring-signals)."
        ),
        autocompletion=complete_profile,
    ),
    skip: list[str] = typer.Option(
        [],
        "--skip",
        help="Agents to skip (comma-separated or repeatable).",
        autocompletion=complete_skip_agents,
    ),
    agent_config: Path | None = typer.Option(
        None,
        "--agent-config",
        help="Path to agent configuration file.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Enable developer debug output (e.g. Ollama thinking traces).",
    ),
    serve: bool | None = typer.Option(
        None,
        "--serve/--no-serve",
        "--open/--no-open",
        help="Serve HTML dashboard locally and open browser.",
    ),
    refresh_ui: bool = typer.Option(
        False,
        "--refresh-ui",
        help="Force refresh of HTML dashboard UI assets (report.html, main.js, style.css).",
    ),
    resume: bool | None = typer.Option(
        None,
        "--resume/--no-resume",
        help="Resume review from previous checkpoint if available (enabled by default).",
    ),
    fresh: bool = typer.Option(
        False,
        "--fresh",
        help="Discard existing checkpoint and start a completely fresh review.",
    ),
    fail_fast: bool = typer.Option(
        False,
        "--fail-fast",
        help="Abort review immediately if any specialist agent fails.",
    ),
    hiring_signals: bool = typer.Option(
        False,
        "--hiring-signals",
        help="Run the isolated full-repository Hiring Signals assessment workflow.",
    ),
) -> None:
    """Run an AI engineering review."""

    if vertex_ai and openrouter:
        raise typer.BadParameter(
            "Choose only one of --vertex-ai, --openrouter, or --ollama.",
        )
    if vertex_ai and ollama:
        raise typer.BadParameter(
            "Choose only one of --vertex-ai, --openrouter, or --ollama.",
        )
    if gemini and openrouter:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )
    if gemini and ollama:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )
    if openrouter and ollama:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )

    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    cmd_provider = None
    if vertex_ai and gemini:
        if not root_state.get("_gemini_vertex_note_printed"):
            err_console = Console(stderr=True)
            err_console.print("Note: --gemini and --vertex-ai both given; using Vertex AI.")
            root_state["_gemini_vertex_note_printed"] = True
        cmd_provider = LLMProviderName.VERTEX_AI
    elif vertex_ai:
        cmd_provider = LLMProviderName.VERTEX_AI
    elif gemini:
        cmd_provider = LLMProviderName.GEMINI
    elif openrouter:
        cmd_provider = LLMProviderName.OPENROUTER
    elif ollama:
        cmd_provider = LLMProviderName.OLLAMA
    selected_provider = cmd_provider if cmd_provider else root_state.get("provider")
    selected_model = model or root_state.get("model")
    selected_debug = debug or bool(root_state.get("debug", False))
    selected_format = format or root_state.get("format") or OutputFormat.TERMINAL

    try:
        review_config = resolve_review_config(
            repository=repository,
            format=selected_format,
            fail_on=fail_on,
            output=output,
            provider=selected_provider,
            vertex_project=vertex_project,
            vertex_location=vertex_location,
            model=selected_model,
            profile=profile,
            progress=True,
            debug=selected_debug,
            skip=skip,
            agent_config=agent_config,
            serve=serve,
            refresh_ui=refresh_ui,
            include_hiring_signals=hiring_signals,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    try:
        analysis_start = time.monotonic()
        intelligence = RepositoryAnalyzer(
            review_config.repository,
        ).analyze()
        analysis_duration = time.monotonic() - analysis_start

        loaded_agent_config = AgentConfigLoader().load(
            target_repo=review_config.repository,
            config_path=review_config.agent_config,
        )

        config = review_config.build_llm_config()
        if config.provider == LLMProviderName.VERTEX_AI:
            from erb.llm.vertex_diagnostics import (
                format_vertex_unconfigured_panel,
                resolve_vertex_auth,
            )

            v_state = resolve_vertex_auth(config)
            if v_state.mode == "none":
                is_interactive = (
                    sys.stdin.isatty()
                    and sys.stdout.isatty()
                    and "CI" not in os.environ
                    and "PYTEST_CURRENT_TEST" not in os.environ
                )
                if is_interactive:
                    from erb.llm.settings import prompt_and_save_api_key

                    config = prompt_and_save_api_key(config)
                    v_state = resolve_vertex_auth(config)

                if v_state.mode == "none":
                    msg = format_vertex_unconfigured_panel(
                        v_state,
                        target_repo=str(review_config.repository),
                    )
                    raise VertexConfigurationError(msg)
        elif (
            config.provider in (LLMProviderName.GEMINI, LLMProviderName.OPENROUTER)
            and not config.api_key
            and sys.stdin.isatty()
            and sys.stdout.isatty()
            and "CI" not in os.environ
            and "PYTEST_CURRENT_TEST" not in os.environ
        ):
            from erb.llm.settings import prompt_and_save_api_key

            config = prompt_and_save_api_key(config)

        provider_instance = create_llm_provider(config)

        # Isolated Hiring Signals workflow
        is_hiring_signals = (
            hiring_signals is True
            or review_config.include_hiring_signals is True
            or ReviewProfile.HIRING_SIGNALS in review_config.profiles
        )
        if is_hiring_signals:
            _run_hiring_signals_workflow(
                review_config=review_config,
                intelligence=intelligence,
                config=config,
                provider_instance=provider_instance,
                serve=serve,
                fresh=fresh,
                resume=resume,
                analysis_duration=analysis_duration,
            )
            return

        registry = create_default_agent_registry(
            provider_instance,
        )

        parsed_skip = parse_skip_agents(review_config.skip)
        validate_skip_agents(parsed_skip, registry)

        profile_resolver = ReviewProfileResolver(registry)
        requested_agents = profile_resolver.resolve(
            review_config.profiles,
            intelligence=intelligence,
            agent_config=loaded_agent_config,
        )

        # Standard engineering review: never run hiring-signals
        requested_agents = [name for name in requested_agents if name != "hiring-signals"]
        if parsed_skip:
            skip_set = set(parsed_skip)
            requested_agents = [name for name in requested_agents if name not in skip_set]

        execution_plan = AgentDependencyResolver(
            registry.all(),
        ).resolve(
            requested_agents,
        )

        should_resume = True
        if fresh or resume is False:
            should_resume = False
        elif resume is None and "PYTEST_CURRENT_TEST" in os.environ:
            should_resume = False

        repo_name = Path(review_config.repository).resolve().name
        from erb.reporting.html_dashboard import sanitize_project_name

        proj_name = sanitize_project_name(
            intelligence.repository_name if intelligence else repo_name
        )

        if fresh:
            from erb.review.checkpoint import delete_checkpoint

            delete_checkpoint(proj_name)

        progress_reporter = (
            CLIProgressReporter(debug=review_config.debug) if review_config.progress else None
        )

        runner = AgentRunner(
            agents=execution_plan,
            llm=provider_instance,
            provider=str(config.provider),
            model=config.model,
            profile=review_config.profile_str,
            progress=progress_reporter,
            fail_fast=fail_fast,
        )

        state = runner.run_review(
            review_config.repository,
            intelligence=intelligence,
            resume=should_resume,
            cleanup_checkpoint=False,
        )
    except KeyboardInterrupt:
        raise typer.Exit(code=130) from None
    except (typer.Exit, typer.BadParameter):
        raise
    except AuthCircuitBreakerError:
        raise typer.Exit(code=2) from None
    except VertexConfigurationError as exc:
        err_console = Console(stderr=True)
        from rich.panel import Panel

        err_console.print(
            Panel(
                str(exc),
                title="[bold red]Vertex AI Configuration Error[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=2) from None
    except LLMConfigurationError as exc:
        err_console = Console(stderr=True)
        err_console.print(f"Error: {exc}")
        raise typer.Exit(code=2) from None
    except ValueError as exc:
        err_console = Console(stderr=True)
        err_console.print(f"Error: {exc}")
        raise typer.Exit(code=2) from None
    except Exception as exc:
        err_console = Console(stderr=True)
        first_line = str(exc).strip().splitlines()[0]
        err_console.print(f"Error: {first_line}")
        if selected_debug and hasattr(exc, "format_debug_details"):
            details = exc.format_debug_details()
            if details:
                err_console.print(f"[dim]{details}[/dim]")
        raise typer.Exit(code=2) from None

    final_report = FinalReviewReport.from_review_state(state)
    policy = ReviewPolicy(fail_on=review_config.fail_on)
    evaluator = ReviewPolicyEvaluator()
    policy_result = evaluator.evaluate(final_report.findings, policy)
    final_report.policy = policy_result

    raw_repo_path = str(
        getattr(getattr(state, "execution", None), "repository_path", None)
        or getattr(review_config, "repository", None)
        or "."
    )
    review_target_arg = _format_cli_review_target(raw_repo_path)
    recovery_command = f"erb review {review_target_arg}"
    is_clean_completion = not final_report.incomplete_review
    if final_report.incomplete_review:
        final_report.recovery_command = recovery_command
        try:
            from erb.review.checkpoint import get_checkpoint_path

            has_chk = get_checkpoint_path(proj_name).is_file()
        except Exception:
            has_chk = False
        final_report.checkpoint_retained = bool(
            has_chk
            or final_report.checkpoint_retained
            or bool(getattr(state, "agent_results", None))
        )

    # 1. Per-project report persistence in ~/.erb/reports/<project-name>/
    report_dir: Path | None = None
    try:
        from erb.reporting.html_dashboard import persist_html_dashboard

        report_dir, _ = persist_html_dashboard(
            report=final_report,
            review_config=review_config,
            refresh_ui=review_config.refresh_ui,
        )
        # Checkpoint is only deleted when all agents and primary synthesis succeed cleanly
        if is_clean_completion:
            from erb.review.checkpoint import delete_checkpoint

            delete_checkpoint(proj_name)
    except (OSError, PermissionError):
        pass
    except Exception as exc:
        if review_config.debug:
            err_console = Console(stderr=True)
            err_console.print(f"[debug] Failed to persist dashboard: {exc}")

    # 2. Render and output report
    formatter = ReportFormatter()

    if review_config.output_format == OutputFormat.JSON:
        rendered = formatter.format_json(final_report)
    else:
        rendered = formatter.format_terminal(final_report)

    if review_config.output is None:
        if review_config.output_format == OutputFormat.JSON:
            typer.echo(rendered)
        else:
            console.print(rendered, highlight=False, markup=False)
    else:
        review_config.output.parent.mkdir(parents=True, exist_ok=True)
        review_config.output.write_text(
            rendered + "\n",
            encoding="utf-8",
        )

    # 3. Local HTTP Server & Auto-Opening Browser
    should_serve = False
    if review_config.output_format != OutputFormat.JSON:
        if serve is True:
            should_serve = True
        elif serve is None:
            # Auto-start only in interactive terminal outside pytest without output file redirect
            is_interactive = (
                sys.stdout.isatty()
                and sys.stdin.isatty()
                and "PYTEST_CURRENT_TEST" not in os.environ
                and review_config.output is None
                and review_config.output_format == OutputFormat.TERMINAL
            )
            if is_interactive:
                should_serve = True

    if final_report.incomplete_review:
        _emit_partial_review_warnings(final_report, state, recovery_command=recovery_command)

    if should_serve and report_dir is not None and report_dir.is_dir():
        from erb.reporting.server import run_dashboard_server

        run_dashboard_server(report_dir, open_browser=True, block=True)

    if not policy_result.passed:
        raise typer.Exit(code=1)


def _format_cli_review_target(repo_path: str) -> str:
    """Return a concise shell-safe repository argument ('.' when matching cwd)."""
    try:
        if Path(repo_path).resolve() == Path.cwd().resolve():
            return "."
    except OSError:
        pass
    return shlex.quote(repo_path)


def _emit_partial_review_warnings(
    report: FinalReviewReport,
    state: Any,
    *,
    recovery_command: str,
) -> None:
    """Print actionable stderr hints when checkpoint is retained for partial completion."""
    from erb.review.execution import AgentExecutionStatus

    execution_agents = getattr(getattr(state, "execution", None), "agents", None) or []
    if execution_agents:
        completed_count = sum(
            1
            for a in execution_agents
            if getattr(a, "status", None) == AgentExecutionStatus.COMPLETED
        )
        total_count = len(execution_agents)
    elif report.agent_executions:
        completed_count = sum(
            1 for ae in report.agent_executions if ae.status in ("clean", "findings", "completed")
        )
        total_count = len(report.agent_executions)
    else:
        completed_count = len(getattr(state, "agent_results", None) or {})
        total_count = completed_count + len(report.failed_agent_names)

    err_console = Console(stderr=True)
    err_console.print()

    if report.failed_agent_names:
        failed_names = ", ".join(report.failed_agent_names)
        hint_line = (
            f"⚠ Checkpoint retained ({completed_count}/{total_count} agents saved). "
            f"Re-run '{recovery_command}' to retry only the failed agent(s) ({failed_names}) "
            "and re-synthesize, or pass '--fresh' to start over."
        )
    else:
        hint_line = (
            f"⚠ Checkpoint retained (all {total_count} agents saved, but synthesis LLM failed). "
            f"Re-run '{recovery_command}' to retry LLM synthesis in 0s without re-running "
            "specialist agents, or pass '--fresh' to start over."
        )

    issue_parts: list[str] = []
    if report.failed_agent_names:
        count_f = len(report.failed_agent_names)
        noun = "agent" if count_f == 1 else "agents"
        issue_parts.append(f"{count_f} failed {noun}: {', '.join(report.failed_agent_names)}")
    if report.synthesis_fallback:
        issue_parts.append("synthesis used deterministic fallback")

    banner_line = (
        f"⚠ Incomplete review ({'; '.join(issue_parts)}). "
        f"Checkpoint retained — run '{recovery_command}' again to retry only "
        "the failed steps, or '--fresh' to start over."
    )

    err_console.print(hint_line, style="yellow", markup=False, highlight=False, soft_wrap=True)
    err_console.print(
        banner_line, style="bold yellow", markup=False, highlight=False, soft_wrap=True
    )


def _dir_has_reports(d: Path) -> bool:
    return d.is_dir() and (
        (d / "manifest.json").is_file()
        or (d / "hiring-signals_manifest.json").is_file()
        or (d / "portfolio_manifest.json").is_file()
        or bool(list(d.glob("*_report_*.json")))
        or bool(list(d.glob("*_hiring-signals_report_*.json")))
    )


def _dir_has_standard_reports(d: Path) -> bool:
    return d.is_dir() and (
        (d / "manifest.json").is_file()
        or bool([f for f in d.glob("*_report_*.json") if "_hiring-signals_report_" not in f.name])
    )


def _resolve_dashboard_target(repository_or_project: str | None) -> tuple[Path, str]:
    from erb.reporting.html_dashboard import (
        get_project_reports_dir,
        list_available_projects,
        sanitize_project_name,
    )

    # 1. If not specified, list available projects from ~/.erb/reports/ interactively
    if repository_or_project is None or repository_or_project.strip() == "":
        projects = list_available_projects()
        if not projects:
            err_console = Console(stderr=True)
            err_console.print(
                "Error: No review reports found in ~/.erb/reports/. Run 'erb review <path>' first."
            )
            raise typer.Exit(code=2)

        if len(projects) == 1:
            chosen = projects[0]
            console.print(
                f"[bold cyan]==>[/] Opening reports for [bold green]{chosen['project_name']}[/]..."
            )
            return chosen["directory"], chosen["project_name"]

        # Multiple projects: interactive numbered menu
        console.print("\n[bold]Available project reports:[/]")
        for idx, p in enumerate(projects, 1):
            count = p["report_count"]
            reports_str = f"{count} report" if count == 1 else f"{count} reports"
            latest_str = f", latest: {p['latest_label']}" if p["latest_label"] else ""
            details = f"({reports_str}{latest_str})"
            console.print(f"  [bold cyan][{idx}][/] [bold]{p['project_name']}[/] [dim]{details}[/]")
        console.print()

        choice_idx = 1
        try:
            choice = typer.prompt(
                f"Select project [1-{len(projects)}]",
                default="1",
            ).strip()
            if choice.isdigit() and 1 <= int(choice) <= len(projects):
                choice_idx = int(choice)
            else:
                matched = [p for p in projects if p["project_name"].lower() == choice.lower()]
                if matched:
                    return matched[0]["directory"], matched[0]["project_name"]
                console.print(f"[yellow]Invalid selection '{choice}', defaulting to [1].[/]")
                choice_idx = 1
        except (KeyboardInterrupt, EOFError):
            console.print("\nCancelled.")
            raise typer.Exit(code=130) from None

        chosen = projects[choice_idx - 1]
        console.print(
            f"[bold cyan]==>[/] Opening reports for [bold green]{chosen['project_name']}[/]..."
        )
        return chosen["directory"], chosen["project_name"]

    # 2. Path or slug was explicitly provided:
    candidate_path = Path(repository_or_project)

    # Direct directory with manifest or report files
    if candidate_path.is_dir() and _dir_has_reports(candidate_path):
        return candidate_path, sanitize_project_name(candidate_path.resolve().name)

    # If it is a local directory, resolve its project name and check ~/.erb/reports/<repo_name>/
    if candidate_path.is_dir():
        repo_name = sanitize_project_name(candidate_path.resolve().name)
        repo_reports_dir = get_project_reports_dir(repo_name)
        if _dir_has_reports(repo_reports_dir):
            return repo_reports_dir, repo_name

    # Check if name matches project slug in ~/.erb/reports/<slug>/
    slug = sanitize_project_name(repository_or_project)
    reports_dir = get_project_reports_dir(slug)
    if _dir_has_reports(reports_dir):
        return reports_dir, slug

    # Fallback for clear error messaging
    if candidate_path.is_dir():
        repo_name = sanitize_project_name(candidate_path.resolve().name)
        return get_project_reports_dir(repo_name), repo_name

    return reports_dir, slug


def _run_hiring_signals_workflow(
    *,
    review_config: Any,
    intelligence: Any,
    config: Any,
    provider_instance: Any,
    serve: bool | None,
    fresh: bool = False,
    resume: bool | None = None,
    analysis_duration: float = 0.42,
) -> None:
    from erb.agents.hiring_signals.agent import HiringSignalAgent
    from erb.core.agent import AgentContext
    from erb.progress import (
        CLIProgressReporter,
        RepositoryAnalysisCompleted,
        ReviewCompleted,
        ReviewStarted,
    )
    from erb.reporting.html_dashboard import (
        persist_hiring_signals_dashboard,
        sanitize_project_name,
    )
    from erb.reporting.models import FinalReviewReport
    from erb.review.checkpoint import delete_hiring_signals_checkpoint
    from erb.review.state import ReviewState

    state = ReviewState(repository=intelligence)
    repo_name = (
        intelligence.repository_name
        if intelligence and intelligence.repository_name
        else Path(review_config.repository).resolve().name
    )
    proj_name = sanitize_project_name(repo_name)

    should_resume = True
    if fresh or resume is False:
        should_resume = False
    elif resume is None and "PYTEST_CURRENT_TEST" in os.environ:
        should_resume = False

    if fresh:
        delete_hiring_signals_checkpoint(proj_name)

    agent_context = AgentContext(
        repository_path=str(review_config.repository),
        repository_name=repo_name,
        files=intelligence.files if intelligence else [],
        review_state=state,
    )

    agent = HiringSignalAgent(llm=provider_instance, full_repo_chunked=True)

    progress_reporter = (
        CLIProgressReporter(debug=review_config.debug) if review_config.progress else None
    )

    if progress_reporter is not None:
        detected_types: list[str] = []
        if intelligence and getattr(intelligence, "application_context", None):
            app_ctx = intelligence.application_context
            if hasattr(app_ctx, "project_types") and app_ctx.project_types:
                detected_types = [
                    t.value if hasattr(t, "value") else str(t) for t in app_ctx.project_types
                ]

        from erb.llm.vertex_diagnostics import format_auth_line

        auth_line = format_auth_line(
            str(config.provider),
            config=config,
            vertex_project=getattr(provider_instance, "project", None),
            vertex_location=getattr(provider_instance, "location", None),
            api_key=getattr(provider_instance, "api_key", None),
        )

        progress_reporter.on_event(
            ReviewStarted(
                repository_name=repo_name,
                profile="hiring-signals",
                mode="HIRING SIGNALS",
                provider=str(config.provider),
                model=config.model,
                total_agents=1,
                project_types=detected_types or None,
                auth_line=auth_line,
            )
        )
        progress_reporter.on_event(RepositoryAnalysisCompleted(duration=analysis_duration))

    start_time = time.monotonic()
    result = agent.run_chunked(
        agent_context,
        resume=should_resume,
        progress=progress_reporter,
    )
    duration = time.monotonic() - start_time
    state.add_result(result)

    if progress_reporter is not None:
        num_demonstrated = sum(1 for f in result.findings if "[DEMONSTRATED]" in f.title.upper())
        num_potential = sum(1 for f in result.findings if "[POTENTIAL]" in f.title.upper())
        num_gaps = sum(1 for f in result.findings if "[GAP]" in f.title.upper())
        signals_summary = (
            f"{num_demonstrated} demonstrated, {num_potential} potential, {num_gaps} gaps"
        )

        progress_reporter.on_event(
            ReviewCompleted(
                duration=duration,
                finding_count=len(result.findings),
                successful_agents=1,
                failed_agents=0,
                total_usage=result.usage,
                finding_label="Signals identified",
                findings_summary=signals_summary,
            )
        )

    final_report = FinalReviewReport.from_review_state(state)
    final_report = final_report.model_copy(update={"duration_seconds": duration})

    policy = ReviewPolicy(fail_on=review_config.fail_on)
    evaluator = ReviewPolicyEvaluator()
    policy_result = evaluator.evaluate(final_report.findings, policy)
    final_report.policy = policy_result

    # 1. Persist hiring signals dashboard
    report_dir: Path | None = None
    try:
        report_dir, _ = persist_hiring_signals_dashboard(
            report=final_report,
            review_config=review_config,
            refresh_ui=review_config.refresh_ui,
        )
    except (OSError, PermissionError):
        pass
    except Exception as exc:
        if review_config.debug:
            err_console = Console(stderr=True)
            err_console.print(f"[debug] Failed to persist hiring signals dashboard: {exc}")

    # 2. Render and output report
    formatter = ReportFormatter()
    if review_config.output_format == OutputFormat.JSON:
        rendered = formatter.format_json(final_report)
    else:
        rendered = formatter.format_terminal(final_report)

    if review_config.output is None:
        if review_config.output_format == OutputFormat.JSON:
            typer.echo(rendered)
        else:
            console.print(rendered, highlight=False, markup=False)
    else:
        review_config.output.parent.mkdir(parents=True, exist_ok=True)
        review_config.output.write_text(
            rendered + "\n",
            encoding="utf-8",
        )

    # 3. Local HTTP Server & Auto-Opening Browser
    should_serve = False
    if review_config.output_format != OutputFormat.JSON:
        if serve is True:
            should_serve = True
        elif serve is None:
            is_interactive = (
                sys.stdout.isatty()
                and sys.stdin.isatty()
                and "PYTEST_CURRENT_TEST" not in os.environ
                and review_config.output is None
                and review_config.output_format == OutputFormat.TERMINAL
            )
            if is_interactive:
                should_serve = True

    if should_serve and report_dir is not None and report_dir.is_dir():
        from erb.reporting.server import run_dashboard_server

        run_dashboard_server(
            report_dir,
            open_browser=True,
            block=True,
            entry_page="hiring-signals-report.html",
        )

    if not policy_result.passed:
        raise typer.Exit(code=1)


@app.command(name="dashboard")
def dashboard(
    repository_or_project: str | None = typer.Argument(
        None,
        help=(
            "Repository directory or project name. "
            "Omit to choose interactively from available reports."
        ),
        autocompletion=complete_dashboard_target,
    ),
    hiring_signals: bool = typer.Option(
        False,
        "--hiring-signals",
        help="Open the Hiring Signals dashboard (hiring-signals-report.html).",
    ),
    refresh_ui: bool = typer.Option(
        False,
        "--refresh-ui",
        help="Regenerate HTML dashboard templates without running LLM review.",
    ),
    host: str = typer.Option(
        "0.0.0.0",
        "--host",
        help="Host interface to bind HTTP server to (default: 0.0.0.0).",
    ),
    port: int = typer.Option(
        8765,
        "--port",
        help="Port for local report dashboard HTTP server.",
    ),
    open_browser: bool = typer.Option(
        True,
        "--open/--no-open",
        help="Automatically open report dashboard in the default browser.",
    ),
    serve: bool = typer.Option(
        True,
        "--serve/--no-serve",
        help="Run the dashboard HTTP server.",
    ),
    all_projects: bool = typer.Option(
        False,
        "--all",
        help="Refresh or operate across all available project reports in ~/.erb/reports/.",
    ),
) -> None:
    """Open or refresh the engineering review report dashboard."""
    if all_projects or repository_or_project in ("all", "--all"):
        from erb.reporting.html_dashboard import refresh_all_dashboards_ui

        refreshed = refresh_all_dashboards_ui()
        if refreshed:
            console.print(
                f"Refreshed dashboard UI assets and docs.json for {len(refreshed)} projects."
            )
        else:
            console.print("No projects found to refresh.")
        if not serve:
            return
        if not repository_or_project or repository_or_project in ("all", "--all"):
            return

    target_dir, project_name = _resolve_dashboard_target(repository_or_project)

    if not _dir_has_reports(target_dir):
        err_console = Console(stderr=True)
        err_console.print(
            f"Error: No ERB reports found for project '{project_name}' in {target_dir}."
        )
        raise typer.Exit(code=2)

    from erb.reporting.html_dashboard import _ensure_project_docs_json

    _ensure_project_docs_json(target_dir, refresh_ui=refresh_ui)

    has_std = _dir_has_standard_reports(target_dir)
    has_port = (
        (target_dir / "hiring-signals_manifest.json").is_file()
        or (target_dir / "portfolio_manifest.json").is_file()
        or bool(list(target_dir.glob("*_hiring-signals_report_*.json")))
    )

    entry_page = "report.html"
    if hiring_signals:
        entry_page = "hiring-signals-report.html"
    elif not has_std and has_port:
        entry_page = "hiring-signals-report.html"

    if refresh_ui:
        if entry_page == "hiring-signals-report.html" or hiring_signals:
            from erb.reporting.html_dashboard import refresh_portfolio_dashboard_ui

            refresh_portfolio_dashboard_ui(target_dir, project_name=project_name)
            console.print(f"Refreshed hiring signals dashboard UI assets for '{project_name}'.")
        else:
            from erb.reporting.html_dashboard import refresh_dashboard_ui

            refresh_dashboard_ui(target_dir, project_name=project_name)
            console.print(f"Refreshed dashboard UI assets for '{project_name}'.")

    if serve:
        from erb.reporting.server import run_dashboard_server

        server_kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "open_browser": open_browser,
            "block": True,
        }
        if entry_page != "report.html":
            server_kwargs["entry_page"] = entry_page

        run_dashboard_server(
            target_dir,
            **server_kwargs,
        )
    else:
        console.print(f"Dashboard ready at {target_dir} ({entry_page})")


@app.command(name="reports")
def reports(
    repository_or_project: str | None = typer.Argument(
        None,
        help=(
            "Repository directory or project name. "
            "Omit to choose interactively from available reports."
        ),
        autocompletion=complete_dashboard_target,
    ),
    hiring_signals: bool = typer.Option(
        False,
        "--hiring-signals",
        help="Open the Hiring Signals dashboard (hiring-signals-report.html).",
    ),
    refresh_ui: bool = typer.Option(
        False,
        "--refresh-ui",
        help="Regenerate HTML dashboard templates without running LLM review.",
    ),
    host: str = typer.Option(
        "0.0.0.0",
        "--host",
        help="Host interface to bind HTTP server to (default: 0.0.0.0).",
    ),
    port: int = typer.Option(
        8765,
        "--port",
        help="Port for local report dashboard HTTP server.",
    ),
    open_browser: bool = typer.Option(
        True,
        "--open/--no-open",
        help="Automatically open report dashboard in the default browser.",
    ),
    serve: bool = typer.Option(
        True,
        "--serve/--no-serve",
        help="Run the dashboard HTTP server.",
    ),
    all_projects: bool = typer.Option(
        False,
        "--all",
        help="Refresh or operate across all available project reports in ~/.erb/reports/.",
    ),
) -> None:
    """View and compare historical engineering review reports."""
    dashboard(
        repository_or_project=repository_or_project,
        hiring_signals=hiring_signals,
        refresh_ui=refresh_ui,
        host=host,
        port=port,
        open_browser=open_browser,
        serve=serve,
        all_projects=all_projects,
    )


completion_app = typer.Typer(
    name="completion",
    help="Install or manage terminal autocomplete scripts (bash, zsh, fish).",
)
app.add_typer(completion_app)


@completion_app.command(name="install")
def completion_install(
    shell: str | None = typer.Argument(
        None,
        help="Target shell (bash, zsh, fish). Auto-detected if omitted.",
    ),
) -> None:
    """Install ERB terminal autocomplete scripts."""
    installed = install_completion(shell=shell)
    target = shell or "detected shell(s)"
    console.print(
        f"[green]✓[/green] Installed blue-themed autocomplete for {target} "
        f"({len(installed)} files written)."
    )
    console.print("Run 'source ~/.<shell>rc' or open a new terminal session to activate.")


@completion_app.command(name="show")
def completion_show(
    shell: str = typer.Argument(
        "bash",
        help="Shell script to display (bash, zsh, fish).",
    ),
) -> None:
    """Display generated ERB terminal autocomplete script on stdout."""
    sh = shell.lower()
    if sh == "zsh":
        sys.stdout.write(generate_zsh_completion())
    elif sh == "fish":
        sys.stdout.write(generate_fish_completion())
    else:
        sys.stdout.write(generate_bash_completion())
    sys.stdout.flush()


@completion_app.command(name="uninstall")
def completion_uninstall() -> None:
    """Uninstall ERB terminal autocomplete scripts and remove configuration hooks."""
    removed = uninstall_completion()
    console.print(
        f"[green]✓[/green] Uninstalled ERB autocomplete scripts and cleaned up "
        f"shell configurations ({len(removed)} paths updated/removed)."
    )


@app.command(name="_complete", hidden=True)
def cli_complete(
    cword: int = typer.Option(1, "--cword", help="Current word index"),
    words: list[str] = typer.Argument(None, help="Command line words"),
) -> None:
    """Internal fast completion helper."""
    cmd_words = words or ["erb"]
    incomplete = ""
    if 0 <= cword < len(cmd_words):
        incomplete = cmd_words[cword]
    else:
        incomplete = ""

    completions = resolve_cli_completions(cmd_words, cword, incomplete)
    for val, desc in completions:
        if desc:
            sys.stdout.write(f"{val}\t{desc}\n")
        else:
            sys.stdout.write(f"{val}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    app()
