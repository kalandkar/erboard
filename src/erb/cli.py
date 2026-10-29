from __future__ import annotations

import os
import sys
from pathlib import Path

import typer
import typer.rich_utils
from rich.console import Console
from rich.json import JSON

from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.agents.runner import AgentRunner
from erb.evidence.selector import EvidenceSelector
from erb.llm.config import LLMProviderName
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
    ),
    format: OutputFormat | None = typer.Option(
        None,
        "--format",
        "--output-format",
        help="Report format.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Enable developer debug output (e.g. Ollama thinking traces).",
    ),
) -> None:
    selected_providers = [
        name
        for enabled, name in (
            (gemini, LLMProviderName.GEMINI),
            (openrouter, LLMProviderName.OPENROUTER),
            (ollama, LLMProviderName.OLLAMA),
        )
        if enabled
    ]

    if len(selected_providers) > 1:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )

    ctx.ensure_object(dict)
    ctx.obj["provider"] = selected_providers[0] if selected_providers else None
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
        help="LLM provider to configure (gemini, openrouter, ollama).",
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
    ),
    non_interactive: bool = typer.Option(
        False,
        "--non-interactive",
        help="Run without interactive prompts (requires flags for missing values).",
    ),
) -> None:
    """Interactively configure ~/.erb/.env with provider credentials and defaults."""
    from erb.llm.defaults import DEFAULT_MODELS
    from erb.llm.settings import get_global_env_path, save_global_env_vars

    env_path = get_global_env_path()

    if non_interactive:
        chosen_provider = (provider or "gemini").lower()
        if chosen_provider not in ("gemini", "openrouter", "ollama"):
            err_console = Console(stderr=True)
            err_console.print(
                f"Error: Invalid provider '{chosen_provider}'. "
                "Choose gemini, openrouter, or ollama."
            )
            raise typer.Exit(code=2)

        to_save: dict[str, str] = {}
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

        default_prov = (provider or "gemini").lower()
        console.print("Supported Providers:")
        console.print("  [bold]1. gemini[/bold]      (Google Gemini - Recommended)")
        console.print("  [bold]2. openrouter[/bold]  (OpenRouter - Multi-provider)")
        console.print("  [bold]3. ollama[/bold]      (Local Ollama - Offline/Private)\n")

        prov_input = typer.prompt(
            "Select provider [gemini/openrouter/ollama]",
            default=default_prov,
        )
        prov_cleaned = prov_input.strip().lower()
        if prov_cleaned in ("1", "gemini"):
            prov = "gemini"
        elif prov_cleaned in ("2", "openrouter"):
            prov = "openrouter"
        elif prov_cleaned in ("3", "ollama"):
            prov = "ollama"
        else:
            prov = prov_cleaned

        if prov not in ("gemini", "openrouter", "ollama"):
            err_console = Console(stderr=True)
            err_console.print(f"Error: Unknown provider '{prov}'.")
            raise typer.Exit(code=2)

        to_save = {}

        if prov == "gemini":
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
    non_interactive: bool = typer.Option(False, "--non-interactive"),
) -> None:
    """Alias for erb setup."""
    setup(
        provider=provider,
        api_key=api_key,
        model=model,
        non_interactive=non_interactive,
    )


@app.command()
def analyze(
    repository: Path = REPOSITORY_ARGUMENT,
) -> None:
    """Analyze repository structure."""

    intelligence = RepositoryAnalyzer(
        repository,
    ).analyze()

    console.print(
        JSON(
            intelligence.model_dump_json(
                indent=2,
            )
        )
    )


@app.command()
def evidence(
    repository: Path = REPOSITORY_ARGUMENT,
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

    console.print(
        JSON(
            context.model_dump_json(
                indent=2,
            )
        )
    )


@app.command(
    help=(
        "Run an AI engineering review "
        "(with optional portfolio-hiring craft & hiring signals assessment)."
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
    ),
    fail_on: FailureThreshold = typer.Option(
        FailureThreshold.NONE,
        "--fail-on",
        help="Fail when findings meet or exceed this severity.",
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
    ),
    profile: list[ReviewProfile] = typer.Option(
        [ReviewProfile.AUTO],
        "--profile",
        help=(
            "Review profile to execute ('auto' selects context-appropriate agents; "
            "'portfolio-hiring' is optional unless enabled via prompt or --portfolio-hiring)."
        ),
    ),
    skip: list[str] = typer.Option(
        [],
        "--skip",
        help="Agents to skip (comma-separated or repeatable).",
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
    portfolio_hiring: bool | None = typer.Option(
        None,
        "--portfolio-hiring/--no-portfolio-hiring",
        help=(
            "Include or skip the optional portfolio-hiring agent "
            "(evaluates engineering professionalism, code organization, and hiring craft signals; "
            "asked interactively in terminal mode when omitted)."
        ),
    ),
) -> None:
    """Run an AI engineering review
    (with optional portfolio-hiring craft & hiring signals assessment).
    """

    cmd_providers = [
        name
        for enabled, name in (
            (gemini, LLMProviderName.GEMINI),
            (openrouter, LLMProviderName.OPENROUTER),
            (ollama, LLMProviderName.OLLAMA),
        )
        if enabled
    ]

    if len(cmd_providers) > 1:
        raise typer.BadParameter(
            "Choose only one of --gemini, --openrouter, or --ollama.",
        )

    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    selected_provider = cmd_providers[0] if cmd_providers else root_state.get("provider")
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
            model=selected_model,
            profile=profile,
            progress=True,
            debug=selected_debug,
            skip=skip,
            agent_config=agent_config,
            serve=serve,
            refresh_ui=refresh_ui,
            include_portfolio_hiring=portfolio_hiring,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    try:
        intelligence = RepositoryAnalyzer(
            review_config.repository,
        ).analyze()

        loaded_agent_config = AgentConfigLoader().load(
            target_repo=review_config.repository,
            config_path=review_config.agent_config,
        )

        config = review_config.build_llm_config()
        if (
            config.provider in (LLMProviderName.GEMINI, LLMProviderName.OPENROUTER)
            and not config.api_key
            and sys.stdin.isatty()
            and sys.stdout.isatty()
            and "PYTEST_CURRENT_TEST" not in os.environ
        ):
            from erb.llm.settings import prompt_and_save_api_key

            config = prompt_and_save_api_key(config)

        provider_instance = create_llm_provider(config)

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

        # Portfolio & Hiring Signals Assessment precedence rules
        include_ph = review_config.include_portfolio_hiring
        skip_set = set(parsed_skip)

        if include_ph is False or "portfolio-hiring" in skip_set:
            # Rule 2: Explicit disable via flag or --skip
            requested_agents = [name for name in requested_agents if name != "portfolio-hiring"]
        elif include_ph is True:
            # Rule 1: Explicit enable via flag
            if "portfolio-hiring" not in requested_agents:
                requested_agents.append("portfolio-hiring")
        elif (
            ReviewProfile.PORTFOLIO_HIRING in review_config.profiles
            or ReviewProfile.FULL in review_config.profiles
        ):
            # Rule 1: Explicit enable via profile
            if "portfolio-hiring" not in requested_agents:
                requested_agents.append("portfolio-hiring")
        else:
            # Rule 3 & 4: Auto profile active, neither flag passed
            is_interactive = (
                (
                    sys.stdin.isatty()
                    and sys.stdout.isatty()
                    and "PYTEST_CURRENT_TEST" not in os.environ
                )
                or os.environ.get("ERB_TEST_INTERACTIVE_PROMPT") == "1"
            ) and review_config.output_format == OutputFormat.TERMINAL
            if is_interactive:
                sys.stderr.write(
                    "Portfolio & Hiring Signals Assessment\n"
                    "This optional assessment examines the repository for engineering "
                    "professionalism,\n"
                    "code organization, technical craft, project maturity, and evidence that "
                    "helps\n"
                    "technical and non-technical hiring teams evaluate this project.\n"
                    "Include Portfolio & Hiring Signals assessment? [y/N]: "
                )
                sys.stderr.flush()
                try:
                    user_input = sys.stdin.readline().strip().lower()
                except Exception:
                    user_input = ""
                if user_input in ("y", "yes"):
                    if "portfolio-hiring" not in requested_agents:
                        requested_agents.append("portfolio-hiring")
                else:
                    requested_agents = [
                        name for name in requested_agents if name != "portfolio-hiring"
                    ]
            else:
                # Rule 4: Non-interactive safety: default to not running portfolio-hiring
                requested_agents = [
                    name for name in requested_agents if name != "portfolio-hiring"
                ]

        if parsed_skip:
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

        progress_reporter = CLIProgressReporter() if review_config.progress else None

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
        )
    except KeyboardInterrupt:
        raise typer.Exit(code=130) from None
    except (typer.Exit, typer.BadParameter):
        raise
    except ValueError as exc:
        err_console = Console(stderr=True)
        err_console.print(f"Error: {exc}")
        raise typer.Exit(code=2) from None
    except Exception as exc:
        err_console = Console(stderr=True)
        err_console.print(f"Error: {exc}")
        raise typer.Exit(code=2) from None

    final_report = FinalReviewReport.from_review_state(state)
    policy = ReviewPolicy(fail_on=review_config.fail_on)
    evaluator = ReviewPolicyEvaluator()
    policy_result = evaluator.evaluate(final_report.findings, policy)
    final_report.policy = policy_result

    # 1. Per-project report persistence in ~/.erb/reports/<project-name>/
    report_dir: Path | None = None
    try:
        from erb.reporting.html_dashboard import persist_html_dashboard

        report_dir, _ = persist_html_dashboard(
            report=final_report,
            review_config=review_config,
            refresh_ui=review_config.refresh_ui,
        )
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

    if should_serve and report_dir is not None and report_dir.is_dir():
        from erb.reporting.server import run_dashboard_server

        run_dashboard_server(report_dir, open_browser=True, block=True)

    if not policy_result.passed:
        raise typer.Exit(code=1)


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
    if candidate_path.is_dir() and (
        (candidate_path / "manifest.json").is_file() or list(candidate_path.glob("*_report_*.json"))
    ):
        return candidate_path, sanitize_project_name(candidate_path.resolve().name)

    # If it is a local directory, resolve its project name and check ~/.erb/reports/<repo_name>/
    if candidate_path.is_dir():
        repo_name = sanitize_project_name(candidate_path.resolve().name)
        repo_reports_dir = get_project_reports_dir(repo_name)
        if repo_reports_dir.is_dir() and (
            (repo_reports_dir / "manifest.json").is_file()
            or list(repo_reports_dir.glob("*_report_*.json"))
        ):
            return repo_reports_dir, repo_name

    # Check if name matches project slug in ~/.erb/reports/<slug>/
    slug = sanitize_project_name(repository_or_project)
    reports_dir = get_project_reports_dir(slug)
    if reports_dir.is_dir() and (
        (reports_dir / "manifest.json").is_file() or list(reports_dir.glob("*_report_*.json"))
    ):
        return reports_dir, slug

    # Fallback for clear error messaging
    if candidate_path.is_dir():
        repo_name = sanitize_project_name(candidate_path.resolve().name)
        return get_project_reports_dir(repo_name), repo_name

    return reports_dir, slug


@app.command(name="dashboard")
def dashboard(
    repository_or_project: str | None = typer.Argument(
        None,
        help=(
            "Repository directory or project name. "
            "Omit to choose interactively from available reports."
        ),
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
) -> None:
    """Open or refresh the engineering review report dashboard."""
    target_dir, project_name = _resolve_dashboard_target(repository_or_project)

    has_reports = target_dir.is_dir() and (
        (target_dir / "manifest.json").is_file() or bool(list(target_dir.glob("*_report_*.json")))
    )
    if not has_reports:
        err_console = Console(stderr=True)
        err_console.print(
            f"Error: No ERB reports found for project '{project_name}' in {target_dir}."
        )
        raise typer.Exit(code=2)

    if refresh_ui:
        from erb.reporting.html_dashboard import refresh_dashboard_ui

        refresh_dashboard_ui(target_dir, project_name=project_name)
        console.print(f"Refreshed dashboard UI assets for '{project_name}'.")

    if serve:
        from erb.reporting.server import run_dashboard_server

        run_dashboard_server(
            target_dir,
            host=host,
            port=port,
            open_browser=open_browser,
            block=True,
        )
    else:
        console.print(f"Dashboard ready at {target_dir}")


@app.command(name="reports")
def reports(
    repository_or_project: str | None = typer.Argument(
        None,
        help=(
            "Repository directory or project name. "
            "Omit to choose interactively from available reports."
        ),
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
) -> None:
    """View and compare historical engineering review reports."""
    dashboard(
        repository_or_project=repository_or_project,
        refresh_ui=refresh_ui,
        host=host,
        port=port,
        open_browser=open_browser,
        serve=serve,
    )


if __name__ == "__main__":
    app()
