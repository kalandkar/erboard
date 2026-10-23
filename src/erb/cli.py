from __future__ import annotations

import os
import sys
from pathlib import Path

import typer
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


@app.command()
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
        help="Review profile to execute.",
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
) -> None:
    """Run an AI engineering review."""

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

        if parsed_skip:
            skip_set = set(parsed_skip)
            requested_agents = [name for name in requested_agents if name not in skip_set]

        execution_plan = AgentDependencyResolver(
            registry.all(),
        ).resolve(
            requested_agents,
        )

        progress_reporter = CLIProgressReporter() if review_config.progress else None

        runner = AgentRunner(
            agents=execution_plan,
            llm=provider_instance,
            provider=str(config.provider),
            model=config.model,
            profile=review_config.profile_str,
            progress=progress_reporter,
        )

        state = runner.run_review(
            review_config.repository,
            intelligence=intelligence,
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



if __name__ == "__main__":
    app()
