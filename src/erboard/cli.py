from __future__ import annotations

import logging
import os
import shlex
import sys
import time
from pathlib import Path
from typing import Any

# Fast-path early intercept for shell autocompletion before heavy imports (< 30ms latency)
if len(sys.argv) > 1 and sys.argv[1] == "_complete":
    from erboard.completion import run_cli_completion

    sys.exit(run_cli_completion(sys.argv[2:]))

import typer
import typer.rich_utils
from rich.console import Console
from rich.json import JSON

from erboard.agents.defaults import (
    create_default_agent_registry,
)
from erboard.agents.runner import AgentRunner
from erboard.completion import (
    SUPPORTED_SHELLS,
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
    generate_completion_script,
    install_completion,
    normalize_shell_name,
    resolve_cli_completions,
    uninstall_completion,
)
from erboard.evidence.selector import EvidenceSelector
from erboard.llm.config import LLMConfig, LLMProviderName
from erboard.llm.errors import (
    AuthCircuitBreakerError,
    LLMConfigurationError,
    VertexConfigurationError,
)
from erboard.llm.factory import create_llm_provider
from erboard.logging import (
    LogSession,
    find_latest_log,
    get_logger,
    log_context,
    log_event,
    log_review_summary,
    logging_session,
    scrub_home_path,
)
from erboard.policy import (
    FailureThreshold,
    ReviewPolicy,
    ReviewPolicyEvaluator,
)
from erboard.progress import CLIProgressReporter
from erboard.reporting import (
    FinalReviewReport,
    OutputFormat,
    ReportFormatter,
)
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.agent_config import AgentConfigLoader
from erboard.review.config import resolve_review_config
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.profile_resolver import ReviewProfileResolver
from erboard.review.profiles import ReviewProfile
from erboard.review.skip import parse_skip_agents, validate_skip_agents

# Ensure help suggestion command text is clearly visible (white/grey) instead of dark blue
typer.rich_utils.RICH_HELP = "Try [white]'{command_path} {help_option}'[/] for help."

ERB_TAGLINE = (
    "Multi-agent AI engineering review & hiring-signals assessment CLI for software repositories."
)

_ROOT_CLI_HELP = (
    f"[bold cyan]ERBoard (Engineering Review Board)[/bold cyan] — {ERB_TAGLINE}\n\n"
    "[not dim]"
    "• [bold]Defect Review[/bold] ([cyan]erboard review <repo>[/cyan]): "
    "Runs up to 24 specialized engineering agents (Architecture, Security, Reliability, "
    "Performance, Testing, DevOps, etc.) with context-aware auto-selection, cross-agent "
    "synthesis, P0–P3 prioritization, and CI/CD quality gates ([cyan]--fail-on[/cyan]).\n"
    "• [bold]Hiring Signals[/bold] ([cyan]erboard review <repo> --hiring-signals[/cyan]): "
    "Evaluates 100% of the repository across 18 engineering craft dimensions "
    "and 3 stakeholder lenses.\n"
    "• [bold]Interactive Dashboards[/bold] ([cyan]erboard dashboard \\[repo][/cyan]): "
    "Serves offline HTML dashboards (report.html & hiring-signals-report.html) "
    "with triage, delta comparison, and WYSIWYG PDF export."
    "[/not dim]\n\n"
    "[bold not dim]Quick Start:[/bold not dim]\n"
    "[not dim]"
    "  $ [bold cyan]erboard setup[/bold cyan]                      "
    "Configure LLM credentials (~/.erboard/.env)\n"
    "  $ [bold cyan]erboard review .[/bold cyan]                   "
    "Run context-aware review on current repo\n"
    "  $ [bold cyan]erboard review . --hiring-signals[/bold cyan]  "
    "Run full-repo hiring & craft assessment\n"
    "  $ [bold cyan]erboard dashboard .[/bold cyan]                "
    "Open interactive HTML report dashboard"
    "[/not dim]"
)

app = typer.Typer(
    name="erboard",
    help=_ROOT_CLI_HELP,
    rich_markup_mode="rich",
)

console = Console()
_cli_logger = get_logger("erboard.cli")


def _complete_thinking_level_cli(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Typer-compatible wrapper forwarding to complete_thinking_level."""
    return complete_thinking_level(ctx=ctx, incomplete=incomplete)


REPOSITORY_ARGUMENT = typer.Argument(
    ...,
    exists=True,
    file_okay=False,
    dir_okay=True,
    readable=True,
)


def _emit_crash_footer(session: LogSession | None) -> None:
    """Print diagnostic log path to stderr when a logged command fails unexpectedly."""
    if session is None or session.log_path is None:
        return
    from rich.markup import escape

    display_path = scrub_home_path(str(session.log_path))
    err_console = Console(stderr=True)
    err_console.print(
        f"[dim]Diagnostic log saved to: {escape(display_path)}[/dim]",
        highlight=False,
        soft_wrap=True,
    )


def _should_skip_privacy_confirmation(
    no_confirmation: bool,
    root_state: dict[str, Any],
) -> bool:
    """Return True when privacy confirmation is bypassed via flag or environment."""
    env_flag = os.getenv("ERB_NO_CONFIRMATION", "").strip().lower()
    return bool(
        no_confirmation
        or root_state.get("no_confirmation", False)
        or env_flag in {"1", "true", "yes"}
    )


def _format_privacy_scope(review_scope_label: str) -> str:
    """Normalize a scope label into a concise data-transmission description."""
    normalized = review_scope_label.strip().lower()
    if "hiring" in normalized:
        return (
            "Hiring Signals Assessment (--hiring-signals) — sends chunked "
            "full-repository text (context.md) to the configured LLM provider."
        )
    if normalized in {"standard", "defect", "defect review"}:
        return (
            "Standard Defect Review — sends targeted repository file excerpts "
            "(12-24 files per specialist agent) to the configured LLM provider."
        )
    return review_scope_label


def _format_rich_link(url: str) -> str:
    """Wrap a URL in Rich OSC-8 hyperlink markup so wrapped URLs stay clickable."""
    return f"[link={url}]{url}[/link]"


def _format_vertex_privacy(
    model: str,
    vertex_project: str | None,
    vertex_location: str | None,
) -> tuple[str, str, str, str, str]:
    """Build title, border style, provider, destination, and policy text for Vertex AI."""
    project = (
        vertex_project or os.getenv("ERB_VERTEX_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT") or ""
    ).strip()
    location = (
        vertex_location
        or os.getenv("ERB_VERTEX_LOCATION")
        or os.getenv("GOOGLE_CLOUD_LOCATION")
        or "global"
    ).strip()
    if project:
        destination = (
            f"Data leaves your machine over HTTPS to Google Cloud (aiplatform.googleapis.com) "
            f"via your configured GCP Project (ADC/IAM) in region '{location}'."
        )
    else:
        destination = (
            f"Data leaves your machine over HTTPS to Google Cloud (aiplatform.googleapis.com) "
            f"(Vertex Express API Key) in region '{location}'. Pass --vertex-project for GCP "
            "project IAM isolation."
        )
    zdr_url = (
        "https://docs.cloud.google.com/"
        "gemini-enterprise-agent-platform/resources/zero-data-retention"
    )
    policy = (
        "Under Google Cloud terms, Google does NOT use customer prompts or code to train "
        "foundation models without permission. Zero Data Retention (ZDR), caching controls, "
        f"and VPC-SC are configured per GCP project.\n"
        f"[bold]Zero Data Retention Docs:[/bold] {_format_rich_link(zdr_url)}"
    )
    return (
        "Data Privacy & Processing Notice — Vertex AI (Gemini Enterprise)",
        "cyan",
        f"Google Cloud Vertex AI / Gemini Enterprise Agent Platform · {model}",
        destination,
        policy,
    )


def _is_ollama_cloud_model(model_name: str | None) -> bool:
    """Return True if model is an Ollama Cloud model."""
    from erboard.llm.providers.ollama import is_ollama_cloud_model

    return is_ollama_cloud_model(model_name)


def _format_ollama_privacy(
    model: str,
    ollama_base_url: str | None,
) -> tuple[str, str, str, str, str]:
    """Build title, border style, provider, destination, and policy text for Ollama."""
    from urllib.parse import urlparse

    from erboard.llm.defaults import DEFAULT_BASE_URLS

    endpoint = (
        (
            ollama_base_url
            or os.getenv("ERB_OLLAMA_BASE_URL")
            or DEFAULT_BASE_URLS[LLMProviderName.OLLAMA]
        )
        .strip()
        .rstrip("/")
    )
    parsed = urlparse(endpoint if "://" in endpoint else f"http://{endpoint}")
    host = (parsed.hostname or "localhost").lower()
    is_local_host = host in {"localhost", "127.0.0.1", "::1"}
    is_cloud_model = _is_ollama_cloud_model(model)

    if not is_cloud_model and is_local_host:
        return (
            "Data Privacy & Processing Notice — Ollama (Local Offline)",
            "green",
            f"Ollama Local ({endpoint}) · {model}",
            "100% local on this device — zero repository code or prompts leave your "
            "machine; no external cloud API calls are made.",
            "All inference runs locally on your hardware with zero third-party data "
            "retention or training exposure.",
        )

    if is_cloud_model and is_local_host:
        return (
            "Data Privacy & Processing Notice — Ollama Cloud",
            "yellow",
            f"Ollama Cloud (Proxied via {endpoint}) · {model}",
            f"Requests are proxied via your local Ollama daemon to Ollama Cloud infrastructure "
            f"({endpoint}) for inference on '{model}' using your ollama signin account.",
            "Per Ollama's cloud policy, prompts and code are not stored, logged, or used "
            "for model training.",
        )

    if is_cloud_model:
        return (
            "Data Privacy & Processing Notice — Ollama Cloud",
            "yellow",
            f"Ollama Cloud (Proxied via {endpoint}) · {model}",
            f"Requests are proxied via Ollama to Ollama Cloud infrastructure "
            f"({endpoint} on {host}) for inference on '{model}' using your ollama signin account.",
            "Per Ollama's cloud policy, prompts and code are not stored, logged, or used "
            "for model training.",
        )

    destination = (
        f"Remote Ollama endpoint detected ({host}): repository context leaves your "
        f"machine over the network to {endpoint}."
    )
    policy = (
        f"Data handling, transport security, and logging depend on the operator "
        f"and configuration of {host}."
    )

    return (
        "Data Privacy & Processing Notice — Ollama Cloud / Remote",
        "yellow",
        f"Ollama ({endpoint}) · {model}",
        destination,
        policy,
    )


def _build_privacy_notice(
    provider: LLMProviderName,
    model: str,
    review_scope_label: str,
    vertex_project: str | None = None,
    vertex_location: str | None = None,
    ollama_base_url: str | None = None,
    openrouter_zdr: bool = False,
) -> tuple[str, str, str]:
    """Return (title, border_style, rich_body) describing provider data handling."""
    if provider == LLMProviderName.VERTEX_AI:
        title, border_style, prov_label, destination, policy = _format_vertex_privacy(
            model, vertex_project, vertex_location
        )
    elif provider == LLMProviderName.OPENROUTER:
        zdr_guide_url = "https://openrouter.ai/docs/guides/features/zdr"
        provider_log_url = "https://openrouter.ai/docs/guides/privacy/provider-logging"
        data_collection_url = "https://openrouter.ai/docs/guides/privacy/data-collection"
        privacy_settings_url = "https://openrouter.ai/settings/privacy"
        if openrouter_zdr:
            title = "Data Privacy & Processing Notice — OpenRouter (ZDR Enforced)"
            border_style = "green"
            prov_label = f"OpenRouter API (ZDR Enforced: provider.zdr=true) · {model}"
            destination = (
                "Data leaves your machine over HTTPS to OpenRouter (openrouter.ai) "
                "with strict Zero Data Retention routing (provider.zdr: true) — requests "
                "are routed exclusively to ZDR-verified upstream endpoints."
            )
            policy = (
                "Enforced Zero Data Retention (ZDR): OpenRouter restricts routing to endpoints "
                "that have contractually committed to zero prompt logging, zero retention, "
                f"and zero model training. View details on {_format_rich_link(zdr_guide_url)}."
            )
        else:
            is_free = model.strip().lower().endswith(":free")
            title = "Data Privacy & Processing Notice — OpenRouter"
            border_style = "red" if is_free else "yellow"
            prov_label = f"OpenRouter API · {model}"
            destination = (
                "Data leaves your machine over HTTPS to OpenRouter (openrouter.ai) "
                "and is routed to third-party upstream model providers."
            )
            if is_free:
                policy = (
                    "[bold red]Warning (:free route):[/bold red] ':free' OpenRouter models "
                    "typically permit prompt logging and model training by upstream providers. "
                    "Do NOT use with confidential or proprietary code. OpenRouter keeps prompt "
                    "logging off by default, but retains request metadata (token counts, latency) "
                    "and screens traffic in-flight for CSAM.\n"
                    f"[bold]Provider Policies:[/bold] {_format_rich_link(provider_log_url)}\n"
                    f"[bold]Data Collection:[/bold] {_format_rich_link(data_collection_url)}"
                )
            else:
                policy = (
                    "Upstream retention varies by provider (Zero Retention vs. Safety Retention "
                    "vs. 30-day storage). Enforce ZDR globally in account settings, via "
                    'Guardrails, or per request ("zdr": true). OpenRouter keeps prompt/response '
                    "logging off by default, retains request metadata (token counts, latency), "
                    "and screens traffic in-flight for CSAM.\n"
                    f"[bold]Account ZDR Settings:[/bold] "
                    f"{_format_rich_link(privacy_settings_url)}\n"
                    f"[bold]ZDR Guide:[/bold] {_format_rich_link(zdr_guide_url)}\n"
                    f"[bold]Provider Policies:[/bold] {_format_rich_link(provider_log_url)}\n"
                    f"[bold]Data Collection:[/bold] {_format_rich_link(data_collection_url)}"
                )
    elif provider == LLMProviderName.OLLAMA:
        title, border_style, prov_label, destination, policy = _format_ollama_privacy(
            model, ollama_base_url
        )
    else:
        title = "Data Privacy & Processing Notice — Google Gemini"
        border_style = "yellow"
        prov_label = f"Google Gemini (AI Studio / Gemini Developer API) · {model}"
        destination = (
            "Data leaves your machine over HTTPS to Google Gemini API endpoints "
            "(generativelanguage.googleapis.com)."
        )
        gemini_terms_url = "https://aistudio.google.com/docs/terms"
        policy = (
            "On the Free Tier, Google may use prompts and code to improve products "
            "and review for abuse; on Pay-As-You-Go / Paid Billing keys, Google does "
            "not use prompts or responses to train models.\n"
            f"[bold]Terms of Service:[/bold] {_format_rich_link(gemini_terms_url)}"
        )

    scope_text = _format_privacy_scope(review_scope_label)
    secret_line = (
        "[bold]Secret Exclusion:[/bold] Respects .gitignore/.erboardignore, excludes "
        "sensitive credential files (.env, .env.* except templates, *.pem, *.key, "
        "*.p12, *.ppk, *.kdbx, id_rsa*, id_ed25519*, credentials*.json, keys*.json, "
        "secrets.*, service-account*.json, .aws/, .ssh/, .gnupg/), and locally redacts "
        "inline secret literals (<REDACTED_SECRET:...>) before LLM transmission."
    )
    tip_line = (
        "[dim]Tip: Pass -y / --yes / --no-confirmation (or ERB_NO_CONFIRMATION=1) "
        "to skip this prompt in CI/CD workflows.[/dim]"
    )
    body = "\n".join(
        [
            f"[bold]Provider / Model:[/bold] {prov_label}",
            f"[bold]Review Scope:[/bold] {scope_text}",
            f"[bold]Where Data Goes:[/bold] {destination}",
            f"[bold]Retention & Training:[/bold] {policy}",
            secret_line,
            tip_line,
        ]
    )
    return title, border_style, body


def _is_interactive_stdin() -> bool:
    """Return True when standard input is attached to an interactive terminal."""
    return bool(sys.stdin.isatty())


def _read_confirmation_line() -> str:
    """Read a single confirmation response line from standard input."""
    return sys.stdin.readline()


def _confirm_data_processing(
    config: LLMConfig,
    *,
    is_hiring_signals: bool,
    skip_confirmation: bool,
    log_session: LogSession | None = None,
) -> None:
    """Display provider privacy notice and require confirmation on interactive TTYs."""
    if skip_confirmation:
        log_event(
            _cli_logger,
            logging.INFO,
            "privacy_confirmation",
            "Data privacy confirmation skipped via --yes/--no-confirmation or ERB_NO_CONFIRMATION",
            data={"outcome": "skipped", "reason": "flag_or_env"},
        )
        return
    if not _is_interactive_stdin():
        log_event(
            _cli_logger,
            logging.INFO,
            "privacy_confirmation",
            "Data privacy confirmation skipped (non-interactive stdin)",
            data={"outcome": "skipped", "reason": "non_tty"},
        )
        return

    from rich.panel import Panel

    err_console = Console(stderr=True)
    scope_label = "hiring-signals" if is_hiring_signals else "standard"
    title, border_style, body = _build_privacy_notice(
        provider=config.provider,
        model=config.model,
        review_scope_label=scope_label,
        vertex_project=config.vertex_project,
        vertex_location=config.vertex_location,
        ollama_base_url=config.base_url,
        openrouter_zdr=config.openrouter_zdr,
    )
    err_console.print(Panel(body, title=f"[bold]{title}[/bold]", border_style=border_style))

    try:
        sys.stderr.write("Proceed with sending repository context for review? (yes/no) [n]: ")
        sys.stderr.flush()
        response = _read_confirmation_line()
    except KeyboardInterrupt:
        sys.stderr.write("\n")
        err_console.print("Review cancelled — data processing was not confirmed.")
        log_event(
            _cli_logger,
            logging.WARNING,
            "privacy_confirmation",
            "Data privacy confirmation cancelled via KeyboardInterrupt",
            data={"outcome": "cancelled", "reason": "keyboard_interrupt"},
        )
        if log_session is not None:
            log_session.set_exit_status(130, "cancelled")
        raise typer.Exit(code=130) from None
    except EOFError:
        err_console.print("Review cancelled — data processing was not confirmed.")
        log_event(
            _cli_logger,
            logging.WARNING,
            "privacy_confirmation",
            "Data privacy confirmation cancelled due to EOF",
            data={"outcome": "cancelled", "reason": "eof"},
        )
        if log_session is not None:
            log_session.set_exit_status(1, "cancelled")
        raise typer.Exit(code=1) from None

    if response.strip().lower() not in {"y", "yes"}:
        err_console.print("Review cancelled — data processing was not confirmed.")
        log_event(
            _cli_logger,
            logging.WARNING,
            "privacy_confirmation",
            "Data privacy confirmation declined by user",
            data={"outcome": "cancelled", "reason": "declined"},
        )
        if log_session is not None:
            log_session.set_exit_status(1, "cancelled")
        raise typer.Exit(code=1)

    log_event(
        _cli_logger,
        logging.INFO,
        "privacy_confirmation",
        "Data privacy confirmation accepted by user",
        data={"outcome": "proceeded"},
    )


def _resolve_cli_provider_flags(
    *,
    gemini: bool,
    vertex_ai: bool,
    openrouter: bool,
    ollama: bool,
    root_state: dict[str, Any] | None = None,
) -> LLMProviderName | None:
    """Validate mutually exclusive provider flags and resolve the CLI provider."""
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

    if vertex_ai and gemini:
        if root_state is None or not root_state.get("_gemini_vertex_note_printed"):
            err_console = Console(stderr=True)
            err_console.print("Note: --gemini and --vertex-ai both given; using Vertex AI.")
            if root_state is not None:
                root_state["_gemini_vertex_note_printed"] = True
        return LLMProviderName.VERTEX_AI
    if vertex_ai:
        return LLMProviderName.VERTEX_AI
    if gemini:
        return LLMProviderName.GEMINI
    if openrouter:
        return LLMProviderName.OPENROUTER
    if ollama:
        return LLMProviderName.OLLAMA
    return None


@app.callback(invoke_without_command=True)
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
    zdr: bool = typer.Option(
        False,
        "--zdr",
        help=(
            "Enforce OpenRouter Zero Data Retention (provider.zdr: true) routing. "
            "Requires --openrouter and a non-free model."
        ),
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
    no_confirmation: bool = typer.Option(
        False,
        "--no-confirmation",
        "--yes",
        "-y",
        help="Skip interactive data privacy confirmation prompt (for CI/CD workflows).",
    ),
) -> None:
    ctx.ensure_object(dict)
    selected_provider = _resolve_cli_provider_flags(
        gemini=gemini,
        vertex_ai=vertex_ai,
        openrouter=openrouter,
        ollama=ollama,
        root_state=ctx.obj,
    )

    ctx.obj["provider"] = selected_provider
    ctx.obj["zdr"] = zdr
    ctx.obj["model"] = model
    ctx.obj["format"] = format
    ctx.obj["debug"] = debug
    ctx.obj["no_confirmation"] = no_confirmation

    if ctx.invoked_subcommand is None:
        import shutil

        term_cols = shutil.get_terminal_size(fallback=(80, 24)).columns
        if ctx.terminal_width is None:
            ctx.terminal_width = term_cols
        if ctx.max_content_width is None:
            ctx.max_content_width = term_cols
        typer.echo(ctx.get_help(), color=ctx.color)
        raise typer.Exit(code=0)


@app.command()
def version() -> None:
    """Display the ERBoard version."""
    from erboard import __version__

    console.print(
        f"Engineering Review Board {__version__}",
    )


def _render_doctor_report(report: Any) -> None:
    """Render a DoctorReport to the Rich terminal console."""
    from rich.markup import escape

    from erboard.doctor import CheckStatus

    status_badges = {
        CheckStatus.PASS: "[bold green]✓[/bold green]",
        CheckStatus.WARN: "[bold yellow]![/bold yellow]",
        CheckStatus.FAIL: "[bold red]✗[/bold red]",
        CheckStatus.INFO: "[cyan]•[/cyan]",
    }

    console.print(
        f"[bold cyan]ERBoard v{escape(report.erboard_version)} Doctor[/bold cyan]",
        highlight=False,
    )
    console.print(
        f"[dim]Active Provider: {escape(report.active_provider)} · "
        f"Model: {escape(report.active_model)}[/dim]",
        highlight=False,
    )

    categories: list[str] = []
    grouped: dict[str, list[Any]] = {}
    for check in report.checks:
        if check.category not in grouped:
            categories.append(check.category)
            grouped[check.category] = []
        grouped[check.category].append(check)

    for category in categories:
        console.print(f"\n[bold]{escape(category)}[/bold]", highlight=False)
        for check in grouped[category]:
            badge = status_badges.get(check.status, "•")
            console.print(
                f"  {badge} [bold]{escape(check.name)}:[/bold] {escape(check.summary)}",
                highlight=False,
                soft_wrap=True,
            )
            if check.remediation:
                console.print(
                    f"    [dim]Fix:[/dim] {escape(check.remediation)}",
                    highlight=False,
                    soft_wrap=True,
                )

    summary_parts = [
        f"[green]{report.passed} passed[/green]",
        f"[yellow]{report.warnings} warnings[/yellow]",
        f"[red]{report.failed} failed[/red]",
    ]
    if report.info:
        summary_parts.append(f"[cyan]{report.info} info[/cyan]")
    console.print("\n" + ", ".join(summary_parts), highlight=False)

    if not report.ok:
        auth_failed = any(
            c.id == "llm_auth" and c.status == CheckStatus.FAIL for c in report.checks
        )
        if auth_failed:
            console.print(
                "[dim]Next step: Run [bold cyan]erboard setup[/bold cyan] to configure "
                "provider credentials, or resolve the failed checks above.[/dim]",
                highlight=False,
            )
        else:
            console.print(
                "[dim]Next step: Resolve the failed checks above and re-run "
                "[bold cyan]erboard doctor[/bold cyan].[/dim]",
                highlight=False,
            )
    else:
        console.print(
            "[dim]Ready! Run [bold cyan]erboard review .[/bold cyan] to review a repository.[/dim]",
            highlight=False,
        )


@app.command(name="doctor")
def doctor(
    ctx: typer.Context,
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Output diagnostic report as machine-readable JSON to stdout.",
    ),
    gemini: bool = typer.Option(
        False,
        "--gemini",
        help="Diagnose Google Gemini configuration.",
    ),
    vertex_ai: bool = typer.Option(
        False,
        "--vertex-ai",
        "--vertex",
        help="Diagnose Google Cloud Vertex AI configuration.",
    ),
    openrouter: bool = typer.Option(
        False,
        "--openrouter",
        help="Diagnose OpenRouter configuration.",
    ),
    zdr: bool = typer.Option(
        False,
        "--zdr",
        help=(
            "Validate OpenRouter Zero Data Retention (provider.zdr: true) compatibility. "
            "Requires --openrouter and a non-free model."
        ),
    ),
    ollama: bool = typer.Option(
        False,
        "--ollama",
        help="Diagnose Ollama configuration.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="Override LLM model for diagnostic validation.",
        autocompletion=complete_model,
    ),
) -> None:
    """Run environment diagnostics and verify configuration/auth health."""
    from erboard.doctor import run_doctor

    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    cmd_provider = _resolve_cli_provider_flags(
        gemini=gemini,
        vertex_ai=vertex_ai,
        openrouter=openrouter,
        ollama=ollama,
        root_state=root_state,
    )
    selected_provider = cmd_provider if cmd_provider else root_state.get("provider")
    selected_zdr = zdr or bool(root_state.get("zdr", False))
    selected_model = model or root_state.get("model")
    use_json = json_output or (root_state.get("format") == OutputFormat.JSON)

    try:
        report = run_doctor(
            provider=selected_provider,
            model=selected_model,
            zdr=selected_zdr,
        )
    except LLMConfigurationError as exc:
        err_console = Console(stderr=True)
        err_console.print(f"Error: {exc}", highlight=False, soft_wrap=True)
        raise typer.Exit(code=2) from None

    if use_json:
        sys.stdout.write(report.model_dump_json(indent=2) + "\n")
        sys.stdout.flush()
    else:
        _render_doctor_report(report)

    if not report.ok:
        raise typer.Exit(code=1)


@app.command(name="setup")
def setup(
    ctx: typer.Context,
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
    """Interactively configure ~/.erboard/.env with provider credentials and defaults."""
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    _run_setup(
        provider=provider,
        api_key=api_key,
        model=model,
        vertex_project=vertex_project,
        vertex_location=vertex_location,
        non_interactive=non_interactive,
        debug=bool(root_state.get("debug", False)),
    )


def _run_setup(
    *,
    provider: str | None,
    api_key: str | None,
    model: str | None,
    vertex_project: str | None,
    vertex_location: str | None,
    non_interactive: bool,
    debug: bool,
) -> None:
    with logging_session("setup", repo_path=None, debug=debug) as log_session:
        try:
            _execute_setup(
                provider=provider,
                api_key=api_key,
                model=model,
                vertex_project=vertex_project,
                vertex_location=vertex_location,
                non_interactive=non_interactive,
            )
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise
        except typer.Exit as exc:
            if exc.exit_code not in (0, 130):
                _emit_crash_footer(log_session)
            raise
        except Exception:
            _emit_crash_footer(log_session)
            raise


def _execute_setup(
    *,
    provider: str | None,
    api_key: str | None,
    model: str | None,
    vertex_project: str | None,
    vertex_location: str | None,
    non_interactive: bool,
) -> None:
    from erboard.llm.defaults import DEFAULT_MODELS
    from erboard.llm.settings import (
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
            try:
                from erboard.completion import refresh_model_catalogs

                refresh_model_catalogs(vertex_ai=True)
            except Exception:
                pass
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
        try:
            from erboard.completion import refresh_model_catalogs

            refresh_model_catalogs(
                gemini=(chosen_provider == "gemini"),
                vertex_ai=(chosen_provider == "vertex-ai"),
                openrouter=(chosen_provider == "openrouter"),
                ollama=(chosen_provider == "ollama"),
            )
        except Exception:
            pass
        console.print(f"Configuration saved to {env_path}")
        return

    try:
        console.print(
            "\n[bold cyan]============================================================[/bold cyan]"
        )
        console.print("[bold cyan]         ERBoard (Engineering Review Board) Setup[/bold cyan]")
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
            mode_choice = (
                typer.prompt("Select authentication mode [1/2]", default="1").strip().lower()
            )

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
                        "~/.erboard/vertex_locations.json):"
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
        # Refresh model cache for the configured provider so <Tab> autocomplete updates immediately
        try:
            from erboard.completion import refresh_model_catalogs

            refresh_model_catalogs(
                gemini=(prov == "gemini"),
                vertex_ai=(prov == "vertex-ai"),
                openrouter=(prov == "openrouter"),
                ollama=(prov == "ollama"),
            )
        except Exception:
            pass
        console.print(f"\n[green]✓ Configuration successfully saved to {env_path}[/green]")
        console.print("\nYou're all set! Run your first review with:")
        console.print("  [bold]erboard review .[/bold]\n")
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
    ctx: typer.Context,
    provider: str | None = typer.Option(None, "--provider", "-p"),
    api_key: str | None = typer.Option(None, "--api-key", "-k"),
    model: str | None = typer.Option(None, "--model", "-m"),
    vertex_project: str | None = typer.Option(None, "--vertex-project"),
    vertex_location: str | None = typer.Option(None, "--vertex-location"),
    non_interactive: bool = typer.Option(False, "--non-interactive"),
) -> None:
    """Alias for erboard setup."""
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    _run_setup(
        provider=provider,
        api_key=api_key,
        model=model,
        vertex_project=vertex_project,
        vertex_location=vertex_location,
        non_interactive=non_interactive,
        debug=bool(root_state.get("debug", False)),
    )


@app.command(name="models")
def models_command(
    ctx: typer.Context,
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Refresh model catalogs from upstream provider endpoints.",
    ),
    gemini: bool = typer.Option(
        False,
        "--gemini",
        help="Filter or refresh Google Gemini models.",
    ),
    vertex_ai: bool = typer.Option(
        False,
        "--vertex-ai",
        "--vertex",
        help="Filter or refresh Google Cloud Vertex AI models.",
    ),
    openrouter: bool = typer.Option(
        False,
        "--openrouter",
        help="Filter or refresh OpenRouter models.",
    ),
    zdr: bool = typer.Option(
        False,
        "--zdr",
        help="Filter for OpenRouter Zero Data Retention models.",
    ),
    ollama: bool = typer.Option(
        False,
        "--ollama",
        help="Filter or refresh local and cloud Ollama models.",
    ),
) -> None:
    """List recommended and cached LLM models or refresh catalogs."""
    from rich.panel import Panel
    from rich.table import Table

    from erboard.completion import (
        RECOMMENDED_GEMINI_MODELS,
        RECOMMENDED_OLLAMA_CLOUD_MODELS,
        RECOMMENDED_OLLAMA_LOCAL_MODELS,
        RECOMMENDED_OPENROUTER_MODELS,
        RECOMMENDED_OPENROUTER_ZDR_MODELS,
        RECOMMENDED_VERTEX_MODELS,
        get_completions_dir,
        load_gemini_models,
        load_ollama_cloud_models,
        load_ollama_local_models,
        load_openrouter_models,
        load_openrouter_zdr_models,
        load_vertex_models,
        refresh_model_catalogs,
        to_ollama_cloud_tag,
    )
    from erboard.llm.settings import load_layered_env

    load_layered_env()
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}

    with logging_session(
        "models", repo_path=None, debug=bool(root_state.get("debug", False))
    ) as log_session:
        try:
            _execute_models_command(
                refresh=refresh,
                gemini=gemini,
                vertex_ai=vertex_ai,
                openrouter=openrouter,
                zdr=zdr,
                ollama=ollama,
                Panel=Panel,
                Table=Table,
                RECOMMENDED_GEMINI_MODELS=RECOMMENDED_GEMINI_MODELS,
                RECOMMENDED_OLLAMA_CLOUD_MODELS=RECOMMENDED_OLLAMA_CLOUD_MODELS,
                RECOMMENDED_OLLAMA_LOCAL_MODELS=RECOMMENDED_OLLAMA_LOCAL_MODELS,
                RECOMMENDED_OPENROUTER_MODELS=RECOMMENDED_OPENROUTER_MODELS,
                RECOMMENDED_OPENROUTER_ZDR_MODELS=RECOMMENDED_OPENROUTER_ZDR_MODELS,
                RECOMMENDED_VERTEX_MODELS=RECOMMENDED_VERTEX_MODELS,
                get_completions_dir=get_completions_dir,
                load_gemini_models=load_gemini_models,
                load_ollama_cloud_models=load_ollama_cloud_models,
                load_ollama_local_models=load_ollama_local_models,
                load_openrouter_models=load_openrouter_models,
                load_openrouter_zdr_models=load_openrouter_zdr_models,
                load_vertex_models=load_vertex_models,
                refresh_model_catalogs=refresh_model_catalogs,
                to_ollama_cloud_tag=to_ollama_cloud_tag,
            )
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise
        except typer.Exit as exc:
            if exc.exit_code not in (0, 130):
                _emit_crash_footer(log_session)
            raise
        except Exception:
            _emit_crash_footer(log_session)
            raise


def _execute_models_command(
    *,
    refresh: bool,
    gemini: bool,
    vertex_ai: bool,
    openrouter: bool,
    zdr: bool,
    ollama: bool,
    Panel: Any,
    Table: Any,
    RECOMMENDED_GEMINI_MODELS: Any,
    RECOMMENDED_OLLAMA_CLOUD_MODELS: Any,
    RECOMMENDED_OLLAMA_LOCAL_MODELS: Any,
    RECOMMENDED_OPENROUTER_MODELS: Any,
    RECOMMENDED_OPENROUTER_ZDR_MODELS: Any,
    RECOMMENDED_VERTEX_MODELS: Any,
    get_completions_dir: Any,
    load_gemini_models: Any,
    load_ollama_cloud_models: Any,
    load_ollama_local_models: Any,
    load_openrouter_models: Any,
    load_openrouter_zdr_models: Any,
    load_vertex_models: Any,
    refresh_model_catalogs: Any,
    to_ollama_cloud_tag: Any,
) -> None:

    if zdr and not openrouter and not gemini and not vertex_ai and not ollama:
        openrouter = True

    all_providers = not (gemini or vertex_ai or openrouter or ollama)

    if refresh:
        results = refresh_model_catalogs(
            gemini=gemini,
            vertex_ai=vertex_ai,
            openrouter=openrouter,
            zdr=zdr,
            ollama=ollama,
        )
        completions_dir = get_completions_dir()
        summary_lines = [
            f"  • [cyan]{prov}:[/cyan] {count} models cached" for prov, count in results.items()
        ]
        console.print(
            Panel(
                f"[green]✓ Refreshed model catalogs in [bold]{completions_dir}[/bold][/green]\n"
                + "\n".join(summary_lines),
                title="[bold]Model Catalog Refresh[/bold]",
                border_style="green",
            )
        )
        if (all_providers or gemini) and not (
            os.getenv("ERB_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")
        ):
            console.print(
                "[dim]Note: Gemini live fetch skipped because "
                "ERB_GEMINI_API_KEY is not set.[/dim]\n"
            )

    def render_model_table(
        title: str,
        rec_models: list[tuple[str, str]],
        all_models: list[tuple[str, str]],
    ) -> None:
        table = Table(title=title, show_lines=False, box=None)
        table.add_column("Model ID", style="bold cyan", no_wrap=True)
        table.add_column("Type", style="bold", no_wrap=True)
        table.add_column("Description", style="dim")

        rec_ids = {m[0] for m in rec_models}
        for model_id, desc in rec_models:
            table.add_row(model_id, "[green]RECOMMENDED[/green]", desc)

        cached_count = 0
        for model_id, desc in all_models:
            if model_id not in rec_ids:
                cached_count += 1
                table.add_row(model_id, "[dim]Available[/dim]", desc)

        if cached_count == 0 and not rec_models:
            table.add_row(
                "(none)", "", "No models cached yet. Run 'erboard models --refresh' to populate."
            )
        console.print(table)
        console.print()

    # 1. Google Gemini
    if all_providers or gemini:
        all_gemini = load_gemini_models()
        render_model_table("Google Gemini Models", RECOMMENDED_GEMINI_MODELS, all_gemini)

    # 2. Google Cloud Vertex AI
    if all_providers or vertex_ai:
        all_vertex = load_vertex_models()
        render_model_table("Google Cloud Vertex AI Models", RECOMMENDED_VERTEX_MODELS, all_vertex)

    # 3. OpenRouter
    if all_providers or openrouter:
        if zdr:
            all_zdr = load_openrouter_zdr_models()
            render_model_table(
                "OpenRouter (Zero Data Retention / ZDR) Models",
                RECOMMENDED_OPENROUTER_ZDR_MODELS,
                all_zdr,
            )
        else:
            all_or = load_openrouter_models()
            render_model_table("OpenRouter Models", RECOMMENDED_OPENROUTER_MODELS, all_or)

    # 4. Ollama (Separate Groups)
    if all_providers or ollama:
        from erboard.completion import is_excluded_ollama_model

        # Group 1: Local Ollama
        local_raw = load_ollama_local_models()
        local_models: list[tuple[str, str]] = []
        for m in local_raw:
            if is_excluded_ollama_model(m):
                continue
            if not (m.lower().endswith("-cloud") or m.lower().endswith(":cloud")):
                local_models.append((m, "[Local] Installed in local Ollama daemon"))
        render_model_table("Ollama [Local] Models", RECOMMENDED_OLLAMA_LOCAL_MODELS, local_models)

        # Group 2: Ollama Cloud
        cloud_raw = load_ollama_cloud_models()
        cloud_local = [
            m
            for m in local_raw
            if not is_excluded_ollama_model(m)
            and (m.lower().endswith("-cloud") or m.lower().endswith(":cloud"))
        ]
        cloud_models: list[tuple[str, str]] = []
        seen_cloud: set[str] = set()
        for m in [*cloud_local, *cloud_raw]:
            if is_excluded_ollama_model(m):
                continue
            norm = to_ollama_cloud_tag(m)
            if not is_excluded_ollama_model(norm) and norm.lower() not in seen_cloud:
                seen_cloud.add(norm.lower())
                cloud_models.append((norm, "[Ollama Cloud] Remote cloud model (via ollama signin)"))
        render_model_table(
            "Ollama [Ollama Cloud] Models", RECOMMENDED_OLLAMA_CLOUD_MODELS, cloud_models
        )


@app.command()
def analyze(
    ctx: typer.Context,
    repository: Path = REPOSITORY_ARGUMENT,
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write JSON output to file instead of stdout.",
    ),
) -> None:
    """Analyze repository structure."""
    from erboard.llm.settings import load_layered_env

    load_layered_env()
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    with logging_session(
        "analyze", repo_path=repository, debug=bool(root_state.get("debug", False))
    ) as log_session:
        try:
            analysis_start = time.monotonic()
            intelligence = RepositoryAnalyzer(
                repository,
            ).analyze()
            analysis_duration = time.monotonic() - analysis_start
            app_ctx = getattr(intelligence, "application_context", None)
            project_types = list(
                getattr(app_ctx, "types", None) or getattr(app_ctx, "application_types", None) or []
            )
            log_event(
                _cli_logger,
                logging.INFO,
                "repository_analysis_complete",
                f"Static repository analysis completed in {analysis_duration:.2f}s",
                data={
                    "project_types": project_types,
                    "file_count": len(getattr(intelligence, "files", []) or []),
                    "languages": list(getattr(intelligence, "languages", {}) or {}),
                    "duration_seconds": round(analysis_duration, 3),
                },
            )

            json_str = intelligence.model_dump_json(
                indent=2,
            )

            if output is not None:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(json_str + "\n", encoding="utf-8")
            elif not sys.stdout.isatty():
                typer.echo(json_str)
            else:
                console.print(JSON(json_str))
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise
        except typer.Exit as exc:
            if exc.exit_code not in (0, 130):
                _emit_crash_footer(log_session)
            raise
        except Exception:
            _emit_crash_footer(log_session)
            raise


@app.command()
def evidence(
    ctx: typer.Context,
    repository: Path = REPOSITORY_ARGUMENT,
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write JSON output to file instead of stdout.",
    ),
) -> None:
    """Display selected repository evidence."""
    from erboard.llm.settings import load_layered_env

    load_layered_env()
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    with logging_session(
        "evidence", repo_path=repository, debug=bool(root_state.get("debug", False))
    ) as log_session:
        try:
            analysis_start = time.monotonic()
            intelligence = RepositoryAnalyzer(
                repository,
            ).analyze()
            analysis_duration = time.monotonic() - analysis_start
            app_ctx = getattr(intelligence, "application_context", None)
            project_types = list(
                getattr(app_ctx, "types", None) or getattr(app_ctx, "application_types", None) or []
            )
            log_event(
                _cli_logger,
                logging.INFO,
                "repository_analysis_complete",
                f"Static repository analysis completed in {analysis_duration:.2f}s",
                data={
                    "project_types": project_types,
                    "file_count": len(getattr(intelligence, "files", []) or []),
                    "languages": list(getattr(intelligence, "languages", {}) or {}),
                    "duration_seconds": round(analysis_duration, 3),
                },
            )

            selector = EvidenceSelector(
                repository,
                debug=bool(root_state.get("debug", False)),
            )
            context = selector.select(
                intelligence,
            )

            total_redactions = (
                sum(selector.redacted_files.values()) if selector.redacted_files else 0
            )
            log_event(
                _cli_logger,
                logging.INFO,
                "evidence_selected",
                f"Selected {len(getattr(context, 'items', []) or [])} evidence item(s)",
                data={
                    "items_count": len(getattr(context, "items", []) or []),
                    "redacted_files_count": len(selector.redacted_files or {}),
                    "total_redactions": total_redactions,
                },
            )

            if selector.redacted_files:
                sys.stderr.write(
                    f"Secret scrubber redacted {total_redactions} inline secret(s) "
                    f"across {len(selector.redacted_files)} file(s) before transmission\n"
                )
                sys.stderr.flush()

            json_str = context.model_dump_json(
                indent=2,
            )

            if output is not None:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(json_str + "\n", encoding="utf-8")
            elif not sys.stdout.isatty():
                typer.echo(json_str)
            else:
                console.print(JSON(json_str))
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise
        except typer.Exit as exc:
            if exc.exit_code not in (0, 130):
                _emit_crash_footer(log_session)
            raise
        except Exception:
            _emit_crash_footer(log_session)
            raise


@app.command(
    help=("Run an AI engineering review (with optional hiring signals assessment)."),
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
    zdr: bool = typer.Option(
        False,
        "--zdr",
        help=(
            "Enforce OpenRouter Zero Data Retention (provider.zdr: true) routing. "
            "Requires --openrouter and a non-free model."
        ),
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
    thinking_level: str | None = typer.Option(
        None,
        "--thinking-level",
        help="Gemini / Vertex AI reasoning depth (minimal, low, medium, high, xhigh).",
        autocompletion=_complete_thinking_level_cli,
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
    trust_repo_env: bool = typer.Option(
        False,
        "--trust-repo-env",
        help=(
            "Opt in to loading safe model/timeout overrides from <repo>/.erboard/.env "
            "or <repo>/.env (API keys, base URLs, and binary paths are always blocked)."
        ),
    ),
    trust_repo_config: bool = typer.Option(
        False,
        "--trust-repo-config",
        help=(
            "Opt in to loading <repo>/.erboard/agent_config.json for --profile auto customization."
        ),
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
    no_confirmation: bool = typer.Option(
        False,
        "--no-confirmation",
        "--yes",
        "-y",
        help="Skip interactive data privacy confirmation prompt (for CI/CD workflows).",
    ),
) -> None:
    """Run an AI engineering review."""

    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    cmd_provider = _resolve_cli_provider_flags(
        gemini=gemini,
        vertex_ai=vertex_ai,
        openrouter=openrouter,
        ollama=ollama,
        root_state=root_state,
    )
    selected_provider = cmd_provider if cmd_provider else root_state.get("provider")
    selected_zdr = zdr or bool(root_state.get("zdr", False))
    selected_model = model or root_state.get("model")
    selected_debug = debug or bool(root_state.get("debug", False))
    selected_format = format or root_state.get("format") or OutputFormat.TERMINAL
    vertex_project_from_cli = bool(vertex_project and vertex_project.strip())
    vertex_location_from_cli = bool(vertex_location and vertex_location.strip())

    from erboard.llm.settings import emit_env_resolved_log, load_layered_env

    load_layered_env(repository, trust_repo_env=trust_repo_env)

    with logging_session("review", repo_path=repository, debug=selected_debug) as log_session:
        emit_env_resolved_log(repository)

        try:
            review_config = resolve_review_config(
                repository=repository,
                format=selected_format,
                fail_on=fail_on,
                output=output,
                provider=selected_provider,
                vertex_project=vertex_project,
                vertex_location=vertex_location,
                zdr=selected_zdr,
                model=selected_model,
                thinking_level=thinking_level,
                profile=profile,
                progress=True,
                debug=selected_debug,
                skip=skip,
                agent_config=agent_config,
                trust_repo_env=trust_repo_env,
                trust_repo_config=trust_repo_config,
                serve=serve,
                refresh_ui=refresh_ui,
                include_hiring_signals=hiring_signals,
            )
        except LLMConfigurationError as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "config_error",
                f"LLM configuration error: {exc}",
                data={"error_type": exc.__class__.__name__},
            )
            err_console = Console(stderr=True)
            err_console.print(f"Error: {exc}", highlight=False, soft_wrap=True)
            _emit_crash_footer(log_session)
            raise typer.Exit(code=2) from None
        except ValueError as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "config_error",
                f"Invalid review parameter: {exc}",
                data={"error_type": exc.__class__.__name__},
            )
            _emit_crash_footer(log_session)
            raise typer.BadParameter(str(exc)) from exc

        try:
            if review_config.thinking_level is not None and review_config.provider in (
                LLMProviderName.OPENROUTER,
                LLMProviderName.OLLAMA,
            ):
                err_console = Console(stderr=True)
                err_console.print(
                    "Warning: --thinking-level applies only to Gemini and Vertex AI providers; "
                    f"ignoring '--thinking-level {review_config.thinking_level}' for "
                    f"{review_config.provider.value}.",
                    highlight=False,
                    soft_wrap=True,
                )
            skip_confirmation = _should_skip_privacy_confirmation(
                no_confirmation=no_confirmation,
                root_state=root_state,
            )
            config = review_config.build_llm_config()
            if (
                config.provider in (LLMProviderName.GEMINI, LLMProviderName.VERTEX_AI)
                and config.thinking_level is not None
            ):
                from erboard.completion import get_model_thinking_info

                thinking_info = get_model_thinking_info(config.model)
                if thinking_info is not None:
                    supported_levels = thinking_info.get("supported_levels", [])
                    if not supported_levels:
                        raise LLMConfigurationError(
                            f"Model '{config.model}' does not support --thinking-level "
                            "(uses thinking_budget on generateContent)."
                        )
                    if config.thinking_level not in supported_levels:
                        supported_str = ", ".join(supported_levels)
                        raise LLMConfigurationError(
                            f"Model '{config.model}' does not support --thinking-level "
                            f"{config.thinking_level}. Supported levels: {supported_str}."
                        )
            is_hiring_signals = (
                hiring_signals is True
                or review_config.include_hiring_signals is True
                or ReviewProfile.HIRING_SIGNALS in review_config.profiles
            )

            settings_data: dict[str, Any] = {
                "provider": str(config.provider),
                "model": config.model,
                "profile": review_config.profile_str,
                "fail_on": str(review_config.fail_on.value),
                "zdr": bool(config.openrouter_zdr),
                "output_format": str(review_config.output_format.value),
                "hiring_signals": is_hiring_signals,
                "fresh": fresh,
                "fail_fast": fail_fast,
            }
            if config.thinking_level is not None:
                settings_data["thinking_level"] = config.thinking_level
            log_event(
                _cli_logger,
                logging.INFO,
                "settings_resolved",
                f"Resolved review settings (provider={config.provider}, model={config.model}, "
                f"profile={review_config.profile_str})",
                data=settings_data,
                provider=str(config.provider),
                model=config.model,
            )

            with log_context(provider=str(config.provider), model=config.model):
                _confirm_data_processing(
                    config,
                    is_hiring_signals=is_hiring_signals,
                    skip_confirmation=skip_confirmation,
                    log_session=log_session,
                )

                startup_console = Console(stderr=True)
                use_startup_spinner = bool(
                    review_config.progress
                    and review_config.output_format != OutputFormat.JSON
                    and startup_console.is_terminal
                )
                provider_labels = {
                    LLMProviderName.GEMINI: "Gemini",
                    LLMProviderName.VERTEX_AI: "Vertex AI",
                    LLMProviderName.OPENROUTER: "OpenRouter",
                    LLMProviderName.OLLAMA: "Ollama",
                }
                provider_label = provider_labels.get(
                    config.provider, str(config.provider).capitalize()
                )
                startup_status = (
                    startup_console.status(
                        f"Initializing {provider_label} client and credentials...",
                        spinner="dots",
                    )
                    if use_startup_spinner
                    else None
                )
                if startup_status is not None:
                    startup_status.start()

                try:
                    if config.provider == LLMProviderName.VERTEX_AI:
                        from erboard.llm.vertex_diagnostics import (
                            format_vertex_unconfigured_panel,
                            resolve_vertex_auth,
                        )

                        v_state = resolve_vertex_auth(
                            config,
                            project_from_cli=vertex_project_from_cli,
                            location_from_cli=vertex_location_from_cli,
                        )
                        if v_state.mode == "none":
                            is_interactive = (
                                sys.stdin.isatty()
                                and sys.stdout.isatty()
                                and "CI" not in os.environ
                                and "PYTEST_CURRENT_TEST" not in os.environ
                            )
                            if is_interactive:
                                if startup_status is not None:
                                    startup_status.stop()
                                from erboard.llm.settings import prompt_and_save_api_key

                                config = prompt_and_save_api_key(config)
                                if startup_status is not None:
                                    startup_status.start()
                                v_state = resolve_vertex_auth(
                                    config,
                                    project_from_cli=vertex_project_from_cli,
                                    location_from_cli=vertex_location_from_cli,
                                )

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
                        if startup_status is not None:
                            startup_status.stop()
                        from erboard.llm.settings import prompt_and_save_api_key

                        config = prompt_and_save_api_key(config)
                        if startup_status is not None:
                            startup_status.start()

                    provider_instance = create_llm_provider(config)

                    if startup_status is not None:
                        startup_status.update("Analyzing repository structure...")
                    analysis_start = time.perf_counter()
                    intelligence = RepositoryAnalyzer(
                        review_config.repository,
                    ).analyze()
                    analysis_duration = time.perf_counter() - analysis_start
                    app_ctx = getattr(intelligence, "application_context", None)
                    analyzed_types = list(
                        getattr(app_ctx, "types", None)
                        or getattr(app_ctx, "application_types", None)
                        or []
                    )
                    log_event(
                        _cli_logger,
                        logging.INFO,
                        "repository_analysis_complete",
                        f"Static repository analysis completed in {analysis_duration:.2f}s",
                        data={
                            "project_types": analyzed_types,
                            "file_count": len(getattr(intelligence, "files", []) or []),
                            "languages": list(getattr(intelligence, "languages", {}) or {}),
                            "duration_seconds": round(analysis_duration, 3),
                        },
                    )

                    if startup_status is not None:
                        startup_status.update("Resolving review plan and checkpoints...")

                    loaded_agent_config = AgentConfigLoader().load(
                        target_repo=review_config.repository,
                        config_path=review_config.agent_config,
                        trust_repo_config=review_config.trust_repo_config,
                    )

                    # Isolated Hiring Signals workflow
                    if is_hiring_signals:
                        if startup_status is not None:
                            startup_status.stop()
                            startup_status = None
                        _run_hiring_signals_workflow(
                            review_config=review_config,
                            intelligence=intelligence,
                            config=config,
                            provider_instance=provider_instance,
                            serve=serve,
                            fresh=fresh,
                            analysis_duration=analysis_duration,
                            log_session=log_session,
                            vertex_project_from_cli=vertex_project_from_cli,
                            vertex_location_from_cli=vertex_location_from_cli,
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
                    requested_agents = [
                        name for name in requested_agents if name != "hiring-signals"
                    ]
                    if parsed_skip:
                        skip_set = set(parsed_skip)
                        requested_agents = [
                            name for name in requested_agents if name not in skip_set
                        ]

                    execution_plan = AgentDependencyResolver(
                        registry.all(),
                    ).resolve(
                        requested_agents,
                    )
                    log_event(
                        _cli_logger,
                        logging.INFO,
                        "execution_plan_resolved",
                        f"Resolved execution plan ({len(execution_plan)} agents)",
                        data={
                            "profile": review_config.profile_str,
                            "agents": [a.name for a in execution_plan],
                            "skipped_agents": list(parsed_skip),
                        },
                    )

                    should_resume = True
                    if fresh:
                        should_resume = False
                    elif "PYTEST_CURRENT_TEST" in os.environ:
                        should_resume = False

                    repo_name = Path(review_config.repository).resolve().name
                    from erboard.reporting.html_dashboard import sanitize_project_name

                    proj_name = sanitize_project_name(
                        intelligence.repository_name if intelligence else repo_name
                    )

                    if fresh:
                        from erboard.review.checkpoint import delete_checkpoint

                        delete_checkpoint(proj_name)

                    progress_reporter = (
                        CLIProgressReporter(debug=review_config.debug)
                        if review_config.progress
                        else None
                    )

                    runner = AgentRunner(
                        agents=execution_plan,
                        llm=provider_instance,
                        provider=str(config.provider),
                        model=config.model,
                        profile=review_config.profile_str,
                        progress=progress_reporter,
                        fail_fast=fail_fast,
                        zdr=config.openrouter_zdr,
                        thinking_level=config.thinking_level,
                        vertex_project_from_cli=vertex_project_from_cli,
                        vertex_location_from_cli=vertex_location_from_cli,
                    )
                finally:
                    if startup_status is not None:
                        startup_status.stop()
                        startup_status = None

                state = runner.run_review(
                    review_config.repository,
                    intelligence=intelligence,
                    resume=should_resume,
                    cleanup_checkpoint=False,
                    analysis_duration_seconds=analysis_duration,
                )
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise typer.Exit(code=130) from None
        except (typer.Exit, typer.BadParameter):
            raise
        except AuthCircuitBreakerError as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "review_failed",
                f"Review aborted due to auth/configuration failure: {exc}",
                data={"error_type": exc.__class__.__name__, "exit_code": 2},
            )
            _emit_crash_footer(log_session)
            raise typer.Exit(code=2) from None
        except VertexConfigurationError as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "config_error",
                f"Vertex AI configuration error: {exc}",
                data={"error_type": exc.__class__.__name__, "exit_code": 2},
            )
            err_console = Console(stderr=True)
            from rich.panel import Panel

            err_console.print(
                Panel(
                    str(exc),
                    title="[bold red]Vertex AI Configuration Error[/bold red]",
                    border_style="red",
                )
            )
            _emit_crash_footer(log_session)
            raise typer.Exit(code=2) from None
        except LLMConfigurationError as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "config_error",
                f"LLM configuration error: {exc}",
                data={"error_type": exc.__class__.__name__, "exit_code": 2},
            )
            err_console = Console(stderr=True)
            err_console.print(f"Error: {exc}")
            _emit_crash_footer(log_session)
            raise typer.Exit(code=2) from None
        except ValueError as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "review_failed",
                f"Review failed with ValueError: {exc}",
                data={"error_type": exc.__class__.__name__, "exit_code": 2},
                exc_info=True,
            )
            err_console = Console(stderr=True)
            err_console.print(f"Error: {exc}")
            _emit_crash_footer(log_session)
            raise typer.Exit(code=2) from None
        except Exception as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "review_failed",
                f"Review failed unexpectedly ({exc.__class__.__name__}): {exc}",
                data={"error_type": exc.__class__.__name__, "exit_code": 2},
                exc_info=True,
            )
            err_console = Console(stderr=True)
            stripped_exc = str(exc).strip()
            first_line = stripped_exc.splitlines()[0] if stripped_exc else exc.__class__.__name__
            err_console.print(f"Error: {first_line}")
            if selected_debug and hasattr(exc, "format_debug_details"):
                details = exc.format_debug_details()
                if details:
                    err_console.print(f"[dim]{details}[/dim]")
            _emit_crash_footer(log_session)
            raise typer.Exit(code=2) from None

        try:
            final_report = FinalReviewReport.from_review_state(state)
            policy = ReviewPolicy(fail_on=review_config.fail_on)
            evaluator = ReviewPolicyEvaluator()
            policy_result = evaluator.evaluate(final_report.findings, policy)
            final_report.policy = policy_result

            exit_code_for_gate = 0 if policy_result.passed else 1
            log_event(
                _cli_logger,
                logging.INFO,
                "policy_gate_evaluated",
                f"Policy gate evaluated (fail_on={review_config.fail_on.value}, "
                f"passed={policy_result.passed})",
                data={
                    "fail_on": str(review_config.fail_on.value),
                    "passed": bool(policy_result.passed),
                    "matching_finding_count": len(policy_result.matching_finding_ids),
                    "exit_code": exit_code_for_gate,
                },
            )

            raw_repo_path = str(
                getattr(getattr(state, "execution", None), "repository_path", None)
                or getattr(review_config, "repository", None)
                or "."
            )
            review_target_arg = _format_cli_review_target(raw_repo_path)
            recovery_command = f"erboard review {review_target_arg}"
            is_clean_completion = not final_report.incomplete_review
            if final_report.incomplete_review:
                final_report.recovery_command = recovery_command
                try:
                    from erboard.review.checkpoint import get_checkpoint_path

                    has_chk = get_checkpoint_path(proj_name).is_file()
                except Exception:
                    has_chk = False
                final_report.checkpoint_retained = bool(
                    has_chk
                    or final_report.checkpoint_retained
                    or bool(getattr(state, "agent_results", None))
                )

            # 1. Per-project report persistence in ~/.erboard/reports/<project-name>/
            report_dir: Path | None = None
            try:
                from erboard.reporting.html_dashboard import persist_html_dashboard

                report_dir, _ = persist_html_dashboard(
                    report=final_report,
                    review_config=review_config,
                    refresh_ui=review_config.refresh_ui,
                )
                # Checkpoint is only deleted when all agents and primary synthesis succeed cleanly
                if is_clean_completion:
                    from erboard.review.checkpoint import delete_checkpoint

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
                    # Auto-start only in interactive terminal outside pytest without output redirect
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
                _emit_partial_review_warnings(
                    final_report, state, recovery_command=recovery_command
                )

            if should_serve and report_dir is not None and report_dir.is_dir():
                from erboard.reporting.server import run_dashboard_server

                run_dashboard_server(report_dir, open_browser=True, block=True)

            if not policy_result.passed:
                log_session.set_exit_status(1, "policy_failed")
                raise typer.Exit(code=1)
        except typer.Exit:
            raise
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise typer.Exit(code=130) from None
        except Exception as exc:
            log_event(
                _cli_logger,
                logging.ERROR,
                "report_output_failed",
                f"Failed while generating or writing report: {exc}",
                exc_info=True,
            )
            _emit_crash_footer(log_session)
            raise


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
    from erboard.review.execution import AgentExecutionStatus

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
    from erboard.reporting.html_dashboard import (
        get_project_reports_dir,
        list_available_projects,
        sanitize_project_name,
    )

    # 1. If not specified, list available projects from ~/.erboard/reports/ interactively
    if repository_or_project is None or repository_or_project.strip() == "":
        projects = list_available_projects()
        if not projects:
            err_console = Console(stderr=True)
            err_console.print(
                "Error: No review reports found in ~/.erboard/reports/. "
                "Run 'erboard review <path>' first."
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

    # If it is a local directory, resolve its project name and check ~/.erboard/reports/<repo_name>/
    if candidate_path.is_dir():
        repo_name = sanitize_project_name(candidate_path.resolve().name)
        repo_reports_dir = get_project_reports_dir(repo_name)
        if _dir_has_reports(repo_reports_dir):
            return repo_reports_dir, repo_name

    # Check if name matches project slug in ~/.erboard/reports/<slug>/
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
    analysis_duration: float = 0.42,
    log_session: LogSession | None = None,
    vertex_project_from_cli: bool | None = None,
    vertex_location_from_cli: bool | None = None,
) -> None:
    from erboard.agents.hiring_signals.agent import HiringSignalAgent
    from erboard.core.agent import AgentContext
    from erboard.progress import (
        CLIProgressReporter,
        RepositoryAnalysisCompleted,
        ReviewCompleted,
        ReviewStarted,
    )
    from erboard.reporting.html_dashboard import (
        persist_hiring_signals_dashboard,
        sanitize_project_name,
    )
    from erboard.reporting.models import FinalReviewReport
    from erboard.review.checkpoint import delete_hiring_signals_checkpoint
    from erboard.review.state import ReviewState

    state = ReviewState(repository=intelligence)
    repo_name = (
        intelligence.repository_name
        if intelligence and intelligence.repository_name
        else Path(review_config.repository).resolve().name
    )
    proj_name = sanitize_project_name(repo_name)

    should_resume = True
    if fresh:
        should_resume = False
    elif "PYTEST_CURRENT_TEST" in os.environ:
        should_resume = False

    if fresh:
        delete_hiring_signals_checkpoint(proj_name)

    agent_context = AgentContext(
        repository_path=str(review_config.repository),
        repository_name=repo_name,
        files=intelligence.files if intelligence else [],
        review_state=state,
    )

    agent = HiringSignalAgent(
        llm=provider_instance,
        full_repo_chunked=True,
        provider=str(config.provider),
        model=config.model,
    )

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

        from erboard.llm.vertex_diagnostics import format_auth_line

        auth_line = format_auth_line(
            str(config.provider),
            config=config,
            vertex_project=getattr(provider_instance, "project", None),
            vertex_location=getattr(provider_instance, "location", None),
            api_key=getattr(provider_instance, "api_key", None),
            model=config.model,
            project_from_cli=vertex_project_from_cli,
            location_from_cli=vertex_location_from_cli,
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
                zdr=bool(config.openrouter_zdr),
                thinking_level=config.thinking_level,
            )
        )
        progress_reporter.on_event(RepositoryAnalysisCompleted(duration=analysis_duration))

    start_time = time.monotonic()
    try:
        result = agent.run_chunked(
            agent_context,
            resume=should_resume,
            progress=progress_reporter,
        )
    except Exception as exc:
        prov_str = str(config.provider or "").strip().lower().replace("_", "-")
        is_vertex = (
            prov_str in {"vertex-ai", "vertex", "vertexai"}
            or getattr(provider_instance, "vertexai", False) is True
        )
        is_ollama = (
            prov_str in {"ollama"}
            or getattr(provider_instance, "__class__", type(provider_instance)).__name__
            == "OllamaProvider"
        )
        is_openrouter = (
            prov_str in {"openrouter"}
            or getattr(provider_instance, "__class__", type(provider_instance)).__name__
            == "OpenRouterProvider"
        )
        is_gemini = prov_str in {"gemini"} and not is_vertex
        is_debug = bool(
            getattr(review_config, "debug", False) or getattr(provider_instance, "debug", False)
        )

        is_fatal = False
        panel_title = ""
        error_panel_text = ""
        explanation = None

        if is_vertex:
            from erboard.llm.vertex_diagnostics import (
                explain_vertex_error,
                is_non_retryable_auth_error,
                resolve_vertex_auth,
            )

            if is_non_retryable_auth_error(exc):
                is_fatal = True
                v_state = resolve_vertex_auth(
                    vertex_project=getattr(provider_instance, "project", None),
                    vertex_location=getattr(provider_instance, "location", None),
                    api_key=getattr(provider_instance, "api_key", None),
                    project_from_cli=vertex_project_from_cli,
                    location_from_cli=vertex_location_from_cli,
                )
                explanation = explain_vertex_error(exc, v_state)
                error_panel_text = (
                    explanation.render(state=v_state, debug=is_debug) if explanation else str(exc)
                )
                panel_title = "[bold red]Vertex AI Request Error[/bold red]"
        elif is_ollama:
            from erboard.llm.vertex_diagnostics import check_ollama_fatal_error

            is_fatal, panel_title, error_panel_text = check_ollama_fatal_error(
                exc,
                model=config.model,
                base_url=getattr(provider_instance, "base_url", None),
                debug=is_debug,
            )
        elif is_openrouter:
            from erboard.llm.vertex_diagnostics import check_openrouter_fatal_error

            is_fatal, panel_title, error_panel_text = check_openrouter_fatal_error(
                exc,
                model=config.model,
                api_key=getattr(provider_instance, "api_key", None),
                debug=is_debug,
            )
        elif is_gemini:
            from erboard.llm.vertex_diagnostics import check_gemini_fatal_error

            is_fatal, panel_title, error_panel_text = check_gemini_fatal_error(
                exc,
                model=config.model,
                api_key=getattr(provider_instance, "api_key", None),
                debug=is_debug,
            )

        if is_fatal:
            from rich.panel import Panel

            from erboard.llm.errors import AuthCircuitBreakerError

            err_console = Console(stderr=True)
            err_console.print(
                Panel(
                    error_panel_text,
                    title=panel_title,
                    border_style="red",
                )
            )
            raise AuthCircuitBreakerError(error_panel_text, explanation=explanation) from exc
        raise
    finally:
        if progress_reporter is not None:
            progress_reporter._stop_status()
    session_duration = time.monotonic() - start_time
    restored_chunk_duration = float(
        (getattr(result, "data", None) or {}).get("restored_duration_seconds", 0.0) or 0.0
    )
    duration = restored_chunk_duration + session_duration
    state.add_result(result)

    log_review_summary(
        _cli_logger,
        findings_count=len(result.findings),
        duration_seconds=duration,
        usage=getattr(result, "usage", None),
        agents_completed=1,
        agents_failed=0,
        agents_skipped=0,
        provider=str(config.provider),
        model=config.model,
    )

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

    exit_code_for_gate = 0 if policy_result.passed else 1
    log_event(
        _cli_logger,
        logging.INFO,
        "policy_gate_evaluated",
        f"Policy gate evaluated (fail_on={review_config.fail_on.value}, "
        f"passed={policy_result.passed})",
        data={
            "fail_on": str(review_config.fail_on.value),
            "passed": bool(policy_result.passed),
            "matching_finding_count": len(policy_result.matching_finding_ids),
            "exit_code": exit_code_for_gate,
        },
    )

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
        from erboard.reporting.server import run_dashboard_server

        run_dashboard_server(
            report_dir,
            open_browser=True,
            block=True,
            entry_page="hiring-signals-report.html",
        )

    if not policy_result.passed:
        if log_session is not None:
            log_session.set_exit_status(1, "policy_failed")
        raise typer.Exit(code=1)


@app.command("logs")
def logs_command(
    target: str | None = typer.Argument(
        None,
        help="Optional repository path (e.g., '.'), project name, or '_global'.",
        autocompletion=complete_logs_target,
    ),
    follow: bool = typer.Option(
        False,
        "-f",
        "--follow",
        help="Stream live logs of a currently running ERBoard session.",
    ),
    path_only: bool = typer.Option(
        False,
        "--path",
        help="Print the absolute path to the most recent log file and exit.",
    ),
    list_only: bool = typer.Option(
        False,
        "--list",
        help="Print a plain list of log sessions (newest first) without interactive prompts.",
    ),
    copy_to: Path | None = typer.Option(
        None,
        "--copy",
        help=(
            "Copy the most recent log file to a destination directory or file path "
            "(e.g., --copy .)."
        ),
    ),
    raw: bool = typer.Option(
        False,
        "--raw",
        help="Output raw JSONL lines instead of formatted terminal output.",
    ),
    level: str | None = typer.Option(
        None,
        "--level",
        help="Filter displayed log entries by minimum level (debug, info, warning, error).",
        autocompletion=complete_log_level,
    ),
    agent: str | None = typer.Option(
        None,
        "--agent",
        help="Filter displayed log entries to a specific agent name (e.g., security).",
        autocompletion=complete_log_agent,
    ),
) -> None:
    """Browse, copy, and follow ERBoard diagnostic logs."""
    from erboard.logs_viewer import (
        copy_log_file,
        run_interactive_logs_browser,
        run_live_follow,
        validate_log_level,
    )

    err_console = Console(stderr=True)

    normalized_level: str | None = None
    if level is not None:
        try:
            normalized_level = validate_log_level(level)
        except ValueError as exc:
            err_console.print(f"Error: {exc}", highlight=False, soft_wrap=True)
            raise typer.Exit(code=2) from None

    active_modes = sum(
        [
            bool(follow),
            bool(path_only),
            bool(list_only),
            copy_to is not None,
        ]
    )
    if active_modes > 1:
        err_console.print(
            "Error: --follow (-f), --path, --list, and --copy are mutually exclusive.",
            highlight=False,
            soft_wrap=True,
        )
        raise typer.Exit(code=2)

    if path_only:
        latest = find_latest_log(target)
        if latest is None:
            sys.stderr.write("No ERBoard log files found.\n")
            sys.stderr.flush()
            raise typer.Exit(code=1)
        sys.stdout.write(f"{latest}\n")
        sys.stdout.flush()
        return

    if copy_to is not None:
        latest = find_latest_log(target)
        if latest is None:
            sys.stderr.write("No ERBoard log files found.\n")
            sys.stderr.flush()
            raise typer.Exit(code=1)
        try:
            written = copy_log_file(latest, copy_to, interactive=False)
        except OSError as exc:
            err_console.print(f"Error: Failed to copy log file: {exc}", highlight=False)
            raise typer.Exit(code=1) from None
        sys.stderr.write(f"Copied log to: {written}\n")
        sys.stderr.flush()
        sys.stdout.write(f"{written}\n")
        sys.stdout.flush()
        return

    if follow:
        exit_code = run_live_follow(
            target=target,
            raw=raw,
            level=normalized_level,
            agent=agent,
            console=console,
            err_console=err_console,
        )
        if exit_code != 0:
            raise typer.Exit(code=exit_code)
        return

    exit_code = run_interactive_logs_browser(
        target=target,
        raw=raw,
        level=normalized_level,
        agent=agent,
        list_only=list_only,
        console=console,
        err_console=err_console,
    )
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command(name="dashboard")
def dashboard(
    ctx: typer.Context,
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
        "127.0.0.1",
        "--host",
        help="Host interface to bind HTTP server to (default: 127.0.0.1).",
    ),
    lan: bool = typer.Option(
        False,
        "--lan",
        help="Expose dashboard on your local network (shorthand for --host 0.0.0.0).",
    ),
    qr: bool = typer.Option(
        True,
        "--qr/--no-qr",
        help="Show terminal QR code when sharing on LAN (--lan / --host 0.0.0.0).",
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
        help="Refresh or operate across all available project reports in ~/.erboard/reports/.",
    ),
) -> None:
    """Open or refresh the engineering review report dashboard."""
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    _run_dashboard(
        repository_or_project=repository_or_project,
        hiring_signals=hiring_signals,
        refresh_ui=refresh_ui,
        host=host,
        lan=lan,
        qr=qr,
        port=port,
        open_browser=open_browser,
        serve=serve,
        all_projects=all_projects,
        debug=bool(root_state.get("debug", False)),
    )


def _resolve_dashboard_host(host: str, lan: bool) -> str:
    """Resolve effective HTTP bind host from --host and --lan options."""
    if lan:
        if host not in ("127.0.0.1", "0.0.0.0"):
            err_console = Console(stderr=True)
            err_console.print(
                f"Error: --lan cannot be combined with a custom --host ({host}).",
                highlight=False,
            )
            raise typer.Exit(code=2)
        return "0.0.0.0"
    return host


def _run_dashboard(
    *,
    repository_or_project: str | None,
    hiring_signals: bool,
    refresh_ui: bool,
    host: str,
    lan: bool = False,
    qr: bool = True,
    port: int,
    open_browser: bool,
    serve: bool,
    all_projects: bool,
    debug: bool,
) -> None:
    effective_host = _resolve_dashboard_host(host, lan)
    repo_path: Path | None = None
    pre_resolved: tuple[Path, str] | None = None

    if all_projects or repository_or_project in ("all", "--all"):
        repo_path = None
    elif repository_or_project and Path(repository_or_project).is_dir():
        repo_path = Path(repository_or_project).resolve()
    else:
        pre_resolved = _resolve_dashboard_target(repository_or_project)
        candidate_dir, _ = pre_resolved
        report_json = candidate_dir / "report.json"
        if report_json.is_file():
            try:
                import json as _json

                rdata = _json.loads(report_json.read_text(encoding="utf-8"))
                rpath = rdata.get("repository_path") or rdata.get("repository")
                if rpath and Path(rpath).is_dir():
                    repo_path = Path(rpath).resolve()
            except Exception:
                pass

    with logging_session("dashboard", repo_path=repo_path, debug=debug) as log_session:
        try:
            _execute_dashboard(
                repository_or_project=repository_or_project,
                hiring_signals=hiring_signals,
                refresh_ui=refresh_ui,
                host=effective_host,
                qr=qr,
                port=port,
                open_browser=open_browser,
                serve=serve,
                all_projects=all_projects,
                pre_resolved=pre_resolved,
            )
        except KeyboardInterrupt:
            log_session.set_exit_status(130, "cancelled")
            raise
        except typer.Exit as exc:
            if exc.exit_code not in (0, 130):
                _emit_crash_footer(log_session)
            raise
        except Exception:
            _emit_crash_footer(log_session)
            raise


def _execute_dashboard(
    *,
    repository_or_project: str | None,
    hiring_signals: bool,
    refresh_ui: bool,
    host: str,
    port: int,
    open_browser: bool,
    serve: bool,
    all_projects: bool,
    qr: bool = True,
    pre_resolved: tuple[Path, str] | None = None,
) -> None:
    if all_projects or repository_or_project in ("all", "--all"):
        from erboard.reporting.html_dashboard import refresh_all_dashboards_ui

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

    target_dir, project_name = (
        pre_resolved
        if pre_resolved is not None
        else _resolve_dashboard_target(repository_or_project)
    )

    if not _dir_has_reports(target_dir):
        err_console = Console(stderr=True)
        err_console.print(
            f"Error: No ERBoard reports found for project '{project_name}' in {target_dir}."
        )
        raise typer.Exit(code=2)

    from erboard.reporting.html_dashboard import _ensure_project_docs_json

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
            from erboard.reporting.html_dashboard import refresh_portfolio_dashboard_ui

            refresh_portfolio_dashboard_ui(target_dir, project_name=project_name)
            console.print(f"Refreshed hiring signals dashboard UI assets for '{project_name}'.")
        else:
            from erboard.reporting.html_dashboard import refresh_dashboard_ui

            refresh_dashboard_ui(target_dir, project_name=project_name)
            console.print(f"Refreshed dashboard UI assets for '{project_name}'.")

    if serve:
        from erboard.reporting.server import run_dashboard_server

        server_kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "open_browser": open_browser,
            "block": True,
        }
        if entry_page != "report.html":
            server_kwargs["entry_page"] = entry_page
        if not qr:
            server_kwargs["show_qr"] = False

        run_dashboard_server(
            target_dir,
            **server_kwargs,
        )
    else:
        console.print(f"Dashboard ready at {target_dir} ({entry_page})")


@app.command(name="reports")
def reports(
    ctx: typer.Context,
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
        "127.0.0.1",
        "--host",
        help="Host interface to bind HTTP server to (default: 127.0.0.1).",
    ),
    lan: bool = typer.Option(
        False,
        "--lan",
        help="Expose dashboard on your local network (shorthand for --host 0.0.0.0).",
    ),
    qr: bool = typer.Option(
        True,
        "--qr/--no-qr",
        help="Show terminal QR code when sharing on LAN (--lan / --host 0.0.0.0).",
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
        help="Refresh or operate across all available project reports in ~/.erboard/reports/.",
    ),
) -> None:
    """View and compare historical engineering review reports."""
    root_state = ctx.obj if isinstance(ctx.obj, dict) else {}
    _run_dashboard(
        repository_or_project=repository_or_project,
        hiring_signals=hiring_signals,
        refresh_ui=refresh_ui,
        host=host,
        lan=lan,
        qr=qr,
        port=port,
        open_browser=open_browser,
        serve=serve,
        all_projects=all_projects,
        debug=bool(root_state.get("debug", False)),
    )


completion_app = typer.Typer(
    name="completion",
    help="Install or manage terminal autocomplete scripts (bash, zsh, fish, powershell).",
)
app.add_typer(completion_app)


@completion_app.command(name="install")
def completion_install(
    shell: str | None = typer.Argument(
        None,
        help=(
            "Target shell (bash, zsh, fish, powershell; pwsh alias accepted). "
            "Auto-detected if omitted."
        ),
    ),
    profile_path: Path | None = typer.Option(
        None,
        "--profile-path",
        help="Explicit PowerShell profile file path to update.",
        hidden=True,
    ),
) -> None:
    """Install ERBoard terminal autocomplete scripts."""
    norm_shell = normalize_shell_name(shell)
    if norm_shell is not None and norm_shell not in SUPPORTED_SHELLS:
        err_console = Console(stderr=True)
        err_console.print(
            f"[red]Unsupported shell:[/red] {shell}. Choose one of: {', '.join(SUPPORTED_SHELLS)}."
        )
        raise typer.Exit(code=2)

    installed = install_completion(shell=norm_shell, explicit_profile=profile_path)
    effective_shell = norm_shell or detect_shell()
    target = norm_shell or "detected shell(s)"
    console.print(
        f"[green]\\[OK][/green] Installed blue-themed autocomplete for {target} "
        f"({len(installed)} files written)."
    )
    if effective_shell == "powershell":
        console.print("Restart PowerShell or run '. $PROFILE' to activate.")
    else:
        console.print("Run 'source ~/.<shell>rc' or open a new terminal session to activate.")


@completion_app.command(name="show")
def completion_show(
    shell: str = typer.Argument(
        "bash",
        help="Shell script to display (bash, zsh, fish, powershell; pwsh alias accepted).",
    ),
) -> None:
    """Display generated ERBoard terminal autocomplete script on stdout."""
    norm_shell = normalize_shell_name(shell) or "bash"
    if norm_shell not in SUPPORTED_SHELLS:
        err_console = Console(stderr=True)
        err_console.print(
            f"[red]Unsupported shell:[/red] {shell}. Choose one of: {', '.join(SUPPORTED_SHELLS)}."
        )
        raise typer.Exit(code=2)

    sys.stdout.write(generate_completion_script(norm_shell))
    sys.stdout.flush()


@completion_app.command(name="uninstall")
def completion_uninstall() -> None:
    """Uninstall ERBoard terminal autocomplete scripts and remove configuration hooks."""
    removed = uninstall_completion()
    console.print(
        f"[green]\\[OK][/green] Uninstalled ERBoard autocomplete scripts and cleaned up "
        f"shell configurations ({len(removed)} paths updated/removed)."
    )


@app.command(name="_complete", hidden=True)
def cli_complete(
    cword: int = typer.Option(1, "--cword", help="Current word index"),
    words: list[str] = typer.Argument(None, help="Command line words"),
) -> None:
    """Internal fast completion helper."""
    cmd_words = words or ["erboard"]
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
