from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Relevance-Ordered Subcommands & Options Specifications
# ---------------------------------------------------------------------------

SUBCOMMAND_SPECS: list[tuple[str, str]] = [
    ("review", "Execute an AI engineering review on the target directory"),
    ("dashboard", "Open or serve the local HTML report dashboard"),
    ("reports", "Alias for dashboard - view and compare historical evaluation reports"),
    ("setup", "Interactive setup for LLM provider API keys and default models"),
    ("configure", "Alias for setup - configure LLM provider credentials"),
    ("analyze", "Perform static repository analysis and output intelligence as JSON"),
    ("evidence", "Extract and display structured repository evidence items as JSON"),
    ("completion", "Install or display shell autocomplete scripts (bash, zsh, fish)"),
    ("version", "Display the installed ERB version"),
    ("hello", "Verify CLI availability and configuration"),
]

REVIEW_OPTION_SPECS: list[tuple[str, str]] = [
    ("--profile", "Review profile to execute (auto, full, quality, security, ...)"),
    ("--hiring-signals", "Run isolated full-repository Hiring Signals assessment"),
    ("--skip", "Skip individual specialist agents (comma-separated or repeatable)"),
    ("--fail-on", "Fail with exit code 1 when findings meet or exceed severity"),
    ("--format", "Output report format (terminal, json, text)"),
    ("--output", "Write report to file path instead of stdout"),
    ("--model", "Override the default LLM model name"),
    ("--gemini", "Use Google Gemini provider (default)"),
    ("--vertex-ai", "Use Google Cloud Vertex AI provider"),
    ("--vertex", "Alias for --vertex-ai"),
    ("--vertex-project", "Google Cloud Project ID for Vertex AI"),
    ("--vertex-location", "Vertex AI region / location (e.g. global, us-central1)"),
    ("--openrouter", "Use OpenRouter provider"),
    ("--zdr", "Enforce OpenRouter Zero Data Retention (provider.zdr: true)"),
    ("--ollama", "Use local Ollama provider"),
    ("--serve", "Serve HTML dashboard locally and open in browser"),
    ("--no-serve", "Do not launch the local HTTP server after review"),
    ("--refresh-ui", "Force regenerate HTML/CSS/JS dashboard assets"),
    ("--resume", "Resume review from a previous checkpoint if available"),
    ("--fresh", "Discard existing checkpoint and start a fresh review"),
    ("--fail-fast", "Abort review immediately if any specialist agent fails"),
    ("--agent-config", "Path to a custom agent_config.json file"),
    ("--no-confirmation", "Skip interactive data privacy confirmation prompt (-y / --yes)"),
    ("-y", "Skip interactive data privacy confirmation prompt"),
    ("--debug", "Emit provider timing, retry events, and diagnostics to stderr"),
]

REVIEW_OPTIONS_ORDERED = REVIEW_OPTION_SPECS

PROFILE_SPECS: list[tuple[str, str]] = [
    ("auto", "Default context-aware dynamic agent selection"),
    ("full", "All 24 defect detection agents"),
    ("quality", "Quality suite (architecture, code-quality, maintainability, api-design)"),
    ("security", "Application and code security vulnerability review"),
    ("architecture", "System architecture and component design review"),
    ("performance", "Performance optimization and latency bottlenecks"),
    ("reliability", "Fault tolerance, resilience, and error handling"),
    ("hiring-signals", "Code author craftsmanship and engineering hiring signals"),
    ("testing", "Test coverage, suite quality, and testability"),
    ("code-quality", "Code clarity, standards, and refactoring opportunities"),
    ("api-design", "REST, GraphQL, and internal API contract design"),
    ("data-architecture", "Data modeling, schema, and persistence design"),
    ("caching", "Cache strategy, invalidation, and storage tiering"),
    ("dependency-security", "Third-party dependencies, supply chain, and vulnerabilities"),
    ("observability", "Telemetry, logging, metrics, and tracing instrumentation"),
    ("devops", "CI/CD pipelines, containerization, and build scripts"),
    ("production-readiness", "Deployment checklists, configurations, and operability"),
    ("infrastructure-cost", "Cloud resources, hosting efficiency, and cost optimization"),
    ("documentation", "Code comments, READMEs, and technical documentation"),
    ("developer-experience", "Local tooling, developer workflows, and developer productivity"),
    ("product-engineering", "Feature completeness, UX edge cases, and user workflows"),
    ("frontend-engineering", "Client-side architecture, responsiveness, and state management"),
    ("ai-llm-engineering", "LLM prompts, AI safety, embeddings, and agent orchestration"),
]

# Specialist agents excluding foundation prerequisite repository-analyst
SPECIALIST_AGENT_SPECS: list[tuple[str, str]] = [
    ("architecture", "Module boundaries, dependencies, layering, and structural integrity"),
    ("api-design", "API contracts, endpoint design, HTTP semantics, and versioning"),
    ("code-quality", "Code readability, complexity, duplication, and local code smells"),
    ("maintainability", "Coupling, cohesion, change amplification, and technical debt"),
    ("performance", "Algorithms, I/O, database access, concurrency, and bottlenecks"),
    ("scalability", "Horizontal scaling, workload distribution, and concurrency"),
    ("reliability", "Timeouts, retries, failure handling, and graceful degradation"),
    ("distributed-systems", "Distributed state, network boundaries, and remote-call semantics"),
    ("event-driven-systems", "Event contracts, producers, consumers, and message delivery"),
    ("data-architecture", "Data models, persistence boundaries, and schema evolution"),
    ("caching", "Caching architecture, invalidation, consistency, and TTLs"),
    ("security", "Application security, authentication, authorization, and secrets"),
    ("dependency-security", "Supply chain security, lockfiles, and dependency integrity"),
    ("testing", "Test strategy, behavioral coverage, test isolation, and test quality"),
    ("observability", "Logging, metrics, tracing, health visibility, and diagnostics"),
    ("devops", "CI/CD, build, release, deployment, and delivery practices"),
    ("production-readiness", "Production safeguards, health checks, and operational safety"),
    ("infrastructure-cost", "Resource allocation, cloud hosting, and cost efficiency"),
    ("documentation", "Technical documentation, setup guides, and README clarity"),
    ("developer-experience", "Repository onboarding, tooling, and developer workflows"),
    ("product-engineering", "Product workflows, domain rules, and user-visible behavior"),
    ("frontend-engineering", "Frontend architecture, component design, and UI performance"),
    ("ai-llm-engineering", "LLM integration, prompt engineering, and model guardrails"),
    ("hiring-signals", "Engineering seniority indicators and craft signals"),
]

FAIL_ON_SPECS: list[tuple[str, str]] = [
    ("high", "Fail on HIGH or CRITICAL findings (Recommended CI gate)"),
    ("critical", "Fail on CRITICAL findings only"),
    ("medium", "Fail on MEDIUM, HIGH, or CRITICAL findings"),
    ("low", "Fail on LOW or higher severity findings"),
    ("info", "Fail on any finding (INFO or higher)"),
    ("none", "Never fail quality gate - always exit 0 (default)"),
]

OUTPUT_FORMAT_SPECS: list[tuple[str, str]] = [
    ("terminal", "Rich interactive terminal display (default)"),
    ("json", "Machine-readable JSON report for CI/CD"),
    ("text", "Plain text report"),
]

PROVIDER_SPECS: list[tuple[str, str]] = [
    ("gemini", "Google Gemini cloud inference (default)"),
    ("vertex-ai", "Google Cloud Vertex AI enterprise inference"),
    ("openrouter", "OpenRouter multi-model inference"),
    ("ollama", "Local Ollama inference"),
]

MODEL_SPECS_GEMINI: list[tuple[str, str]] = [
    ("gemini-3.5-flash-lite", "Fast, cost-efficient Gemini flash-lite model"),
    ("gemini-2.5-flash", "Standard Google Gemini flash model"),
    ("gemini-2.5-pro", "High-capability Gemini pro reasoning model"),
]

MODEL_SPECS_OPENROUTER: list[tuple[str, str]] = [
    ("google/gemini-2.5-flash", "Gemini flash via OpenRouter"),
    ("anthropic/claude-3.5-sonnet", "Claude 3.5 Sonnet via OpenRouter"),
    ("meta-llama/llama-3.3-70b-instruct", "Llama 3.3 70B Instruct via OpenRouter"),
]

MODEL_SPECS_OLLAMA: list[tuple[str, str]] = [
    ("qwen3.5:9b", "Qwen 3.5 9B local model"),
    ("qwen3.5:4b", "Qwen 3.5 4B lightweight local model"),
    ("llama3.2:latest", "Llama 3.2 local model"),
]

MODEL_SPECS_ALL: list[tuple[str, str]] = [
    ("gemini-3.5-flash-lite", "Default Google Gemini model"),
    ("gemini-2.5-flash", "Standard Google Gemini flash model"),
    ("google/gemini-2.5-flash", "OpenRouter Gemini flash model"),
    ("anthropic/claude-3.5-sonnet", "OpenRouter Claude 3.5 Sonnet"),
    ("qwen3.5:9b", "Local Ollama Qwen 3.5 9B model"),
    ("qwen3.5:4b", "Local Ollama Qwen 3.5 4B lightweight model"),
]

DASHBOARD_OPTION_SPECS: list[tuple[str, str]] = [
    ("--hiring-signals", "Open the Hiring Signals dashboard (hiring-signals-report.html)"),
    ("--refresh-ui", "Regenerate HTML dashboard templates without running LLM review"),
    ("--all", "Refresh or operate across all available project reports in ~/.erb/reports/"),
    ("--serve", "Run the dashboard HTTP server (default)"),
    ("--no-serve", "Do not run the dashboard HTTP server"),
    ("--open", "Automatically open report dashboard in the default browser"),
    ("--no-open", "Do not open report dashboard in the default browser"),
    ("--host", "Host interface to bind HTTP server to (default: 0.0.0.0)"),
    ("--port", "Port for local report dashboard HTTP server (default: 8765)"),
]

ANALYZE_OPTION_SPECS: list[tuple[str, str]] = [
    ("--output", "Write JSON output to file instead of stdout"),
]

EVIDENCE_OPTION_SPECS: list[tuple[str, str]] = [
    ("--output", "Write JSON output to file instead of stdout"),
]

SETUP_OPTION_SPECS: list[tuple[str, str]] = [
    ("--provider", "LLM provider to configure (gemini, vertex-ai, openrouter, ollama)"),
    ("-p", "Short alias for --provider"),
    ("--api-key", "API key for chosen provider"),
    ("-k", "Short alias for --api-key"),
    ("--model", "Default model override"),
    ("-m", "Short alias for --model"),
    ("--vertex-project", "Google Cloud Project ID for Vertex AI"),
    ("--vertex-location", "Vertex AI region / location (e.g. global, us-central1)"),
]


# ---------------------------------------------------------------------------
# Dynamic Value Completers
# ---------------------------------------------------------------------------


def complete_profile(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete review profiles ordered by relevance, excluding already chosen."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
        ctx = None

    already_selected: set[str] = set()
    if ctx is not None and hasattr(ctx, "params") and isinstance(ctx.params, dict):
        existing = ctx.params.get("profile")
        if isinstance(existing, (list, tuple, set)):
            for p in existing:
                for item in str(getattr(p, "value", p)).split(","):
                    if item.strip():
                        already_selected.add(item.strip().lower())
        elif isinstance(existing, str):
            for item in existing.split(","):
                if item.strip():
                    already_selected.add(item.strip().lower())

    prefix = ""
    frag = incomplete
    if "," in incomplete:
        prefix, frag = incomplete.rsplit(",", 1)
        for item in prefix.split(","):
            if item.strip():
                already_selected.add(item.strip().lower())

    frag_lower = frag.lower()
    results: list[tuple[str, str]] = []
    for val, desc in PROFILE_SPECS:
        if val.lower() in already_selected:
            continue
        if val.lower().startswith(frag_lower):
            full_val = f"{prefix},{val}" if prefix else val
            results.append((full_val, desc))
    return results


def complete_skip_agents(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete specialist agents for skipping (excluding repository-analyst)."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
        ctx = None

    already_skipped: set[str] = set()
    if ctx is not None and hasattr(ctx, "params") and isinstance(ctx.params, dict):
        existing = ctx.params.get("skip")
        if isinstance(existing, (list, tuple, set)):
            for s in existing:
                for item in str(s).split(","):
                    if item.strip():
                        already_skipped.add(item.strip().lower())
        elif isinstance(existing, str):
            for item in existing.split(","):
                if item.strip():
                    already_skipped.add(item.strip().lower())

    prefix = ""
    frag = incomplete
    if "," in incomplete:
        prefix, frag = incomplete.rsplit(",", 1)
        for item in prefix.split(","):
            if item.strip():
                already_skipped.add(item.strip().lower())

    frag_lower = frag.lower()
    results: list[tuple[str, str]] = []
    for val, desc in SPECIALIST_AGENT_SPECS:
        if val == "repository-analyst":
            continue
        if val.lower() in already_skipped:
            continue
        if val.lower().startswith(frag_lower):
            full_val = f"{prefix},{val}" if prefix else val
            results.append((full_val, desc))
    return results


def complete_fail_on(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete fail-on severity threshold ordered by CI relevance."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()
    return [(val, desc) for val, desc in FAIL_ON_SPECS if val.lower().startswith(inc_lower)]


def complete_output_format(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete output formats ordered by relevance."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()
    return [(val, desc) for val, desc in OUTPUT_FORMAT_SPECS if val.lower().startswith(inc_lower)]


def complete_provider(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete LLM providers."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()
    return [(val, desc) for val, desc in PROVIDER_SPECS if val.lower().startswith(inc_lower)]


def complete_vertex_location(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete Vertex AI region / location slugs ordered by recommendation priority."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()

    from erb.llm.settings import load_vertex_locations

    locations = load_vertex_locations()
    results: list[tuple[str, str]] = []
    for loc in locations:
        slug = str(loc.get("slug", "")).strip()
        name = str(loc.get("name", "")).strip()
        if not slug:
            continue
        # Ensure pure ASCII descriptions for terminal autocompletion compatibility
        ascii_name = name.replace("é", "e").encode("ascii", "ignore").decode("ascii").strip()
        if slug.lower().startswith(inc_lower):
            results.append((slug, ascii_name))
    return results


def _is_openrouter_zdr_env_enabled() -> bool:
    return os.getenv("ERB_OPENROUTER_ZDR", "").strip().lower() in ("1", "true", "yes")


def _is_free_model(model_id: str) -> bool:
    normalized = model_id.strip().lower()
    return normalized.endswith(":free") or normalized == "openrouter/free"


def _to_ascii(text: str) -> str:
    return text.replace("é", "e").encode("ascii", "ignore").decode("ascii").strip()


def _load_openrouter_zdr_models() -> list[tuple[str, str]]:
    """Load ZDR-compatible OpenRouter models from ~/.erb/completions/openrouter__zdr_models.json."""
    erb_home = (
        Path(os.environ["ERB_HOME"]) / ".erb"
        if os.environ.get("ERB_HOME")
        else _get_home_dir() / ".erb"
    )
    catalog_path = erb_home / "completions" / "openrouter__zdr_models.json"
    if not catalog_path.is_file():
        return []

    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return []

    if isinstance(raw, dict):
        entries = raw.get("models")
        if not isinstance(entries, list):
            entries = raw.get("data")
    elif isinstance(raw, list):
        entries = raw
    else:
        entries = None

    if not isinstance(entries, list):
        return []

    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    for entry in entries:
        if isinstance(entry, str):
            val = entry.strip()
            desc = "OpenRouter ZDR-verified model"
        elif isinstance(entry, dict):
            val = str(entry.get("id") or entry.get("model") or entry.get("slug") or "").strip()
            desc_raw = str(
                entry.get("description") or entry.get("name") or "OpenRouter ZDR-verified model"
            )
            desc = _to_ascii(desc_raw) or "OpenRouter ZDR-verified model"
        else:
            continue

        if not val or _is_free_model(val) or val in seen:
            continue
        seen.add(val)
        results.append((val, desc))
    return results


def _resolve_model_specs(
    *,
    is_ollama: bool,
    is_openrouter: bool,
    is_gemini: bool,
    is_vertex: bool,
    is_zdr: bool,
) -> list[tuple[str, str]]:
    if is_ollama:
        return MODEL_SPECS_OLLAMA
    if is_openrouter:
        if not is_zdr:
            return MODEL_SPECS_OPENROUTER
        zdr_catalog = _load_openrouter_zdr_models()
        merged: list[tuple[str, str]] = []
        seen: set[str] = set()
        for val, desc in [*zdr_catalog, *MODEL_SPECS_OPENROUTER]:
            if _is_free_model(val) or val in seen:
                continue
            seen.add(val)
            merged.append((val, desc))
        return merged
    if is_gemini or is_vertex:
        return MODEL_SPECS_GEMINI
    if is_zdr:
        return [(val, desc) for val, desc in MODEL_SPECS_ALL if not _is_free_model(val)]
    return MODEL_SPECS_ALL


def complete_model(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete model name based on selected or contextual provider."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
        ctx = None

    inc_lower = incomplete.lower()
    params: dict[str, Any] = {}
    if ctx is not None and hasattr(ctx, "params") and isinstance(ctx.params, dict):
        params = ctx.params

    provider_name = str(params.get("provider", "")).lower()
    is_gemini = bool(params.get("gemini") or provider_name == "gemini")
    is_vertex = bool(
        params.get("vertex_ai")
        or params.get("vertex")
        or provider_name in ("vertex-ai", "vertex", "vertexai")
    )
    is_openrouter = bool(params.get("openrouter") or provider_name == "openrouter")
    is_ollama = bool(params.get("ollama") or provider_name == "ollama")
    is_zdr = bool(params.get("zdr") or "--zdr" in sys.argv or _is_openrouter_zdr_env_enabled())

    specs = _resolve_model_specs(
        is_ollama=is_ollama,
        is_openrouter=is_openrouter,
        is_gemini=is_gemini,
        is_vertex=is_vertex,
        is_zdr=is_zdr,
    )

    return [(val, desc) for val, desc in specs if val.lower().startswith(inc_lower)]


def complete_dashboard_target(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete dashboard target: '.' cwd, saved projects, or 'all'."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx

    inc_lower = incomplete.lower()
    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    # 1. Current directory
    if ".".startswith(inc_lower):
        results.append((".", "Current working directory repository"))
        seen.add(".")

    # 2. Saved projects in ~/.erb/reports/
    try:
        from erb.reporting.html_dashboard import list_available_projects

        for proj in list_available_projects():
            p_name = proj.get("project_name") or proj.get("dir_name") or ""
            if p_name and p_name not in seen and p_name.lower().startswith(inc_lower):
                results.append((p_name, "Saved project report in ~/.erb/reports/"))
                seen.add(p_name)
    except Exception:
        pass

    # 3. All target
    if "all".startswith(inc_lower) and "all" not in seen:
        results.append(("all", "Target all saved projects (use with --refresh-ui)"))
        seen.add("all")

    return results


# ---------------------------------------------------------------------------
# CLI Fast Completion Resolver
# ---------------------------------------------------------------------------

_VALUE_TAKING_OPTIONS: frozenset[str] = frozenset({
    "--profile",
    "--skip",
    "--fail-on",
    "--format",
    "--output-format",
    "--output",
    "-o",
    "--model",
    "-m",
    "--provider",
    "-p",
    "--api-key",
    "-k",
    "--vertex-project",
    "--vertex-location",
    "--agent-config",
    "--host",
    "--port",
})


def _has_positional_target(words: list[str], start_idx: int, end_idx: int) -> bool:
    """Return True if a positional target argument has already been provided."""
    skip_next = False
    for word in words[start_idx:end_idx]:
        if skip_next:
            skip_next = False
            continue
        if not word or not word.strip():
            continue
        if word.startswith("-"):
            if word in _VALUE_TAKING_OPTIONS:
                skip_next = True
            continue
        return True
    return False


def _complete_target_and_options(
    words: list[str],
    subcmd_idx: int,
    cword: int,
    incomplete: str,
    option_specs: list[tuple[str, str]],
    *,
    is_dashboard: bool = False,
) -> list[tuple[str, str]]:
    """Return target suggestions (if no positional target yet) followed by matching --options."""
    if incomplete.startswith("-"):
        return [(v, d) for v, d in option_specs if v.startswith(incomplete)]

    results: list[tuple[str, str]] = []
    if not _has_positional_target(words, subcmd_idx + 1, cword):
        if is_dashboard:
            results.extend(complete_dashboard_target(incomplete=incomplete))
        elif ".".startswith(incomplete.lower()):
            results.append((".", "Current working directory repository"))

    for v, d in option_specs:
        if v.startswith(incomplete):
            results.append((v, d))
    return results


def resolve_cli_completions(
    words: list[str],
    cword: int,
    incomplete: str,
) -> list[tuple[str, str]]:
    """Zero-latency, relevance-ordered command completion resolver for shell completion scripts.

    Returns a list of (value, description) pairs in strict priority order.
    """
    if cword < 0:
        cword = 0
    if incomplete is None:
        incomplete = ""

    inc = incomplete.lower()

    # Normalizing words list
    clean_words = list(words)
    if not clean_words:
        return [(val, desc) for val, desc in SUBCOMMAND_SPECS if val.lower().startswith(inc)]

    # If cursor index is 1 (or 0 if user just typing erb), complete subcommands
    if cword <= 1:
        return [(val, desc) for val, desc in SUBCOMMAND_SPECS if val.lower().startswith(inc)]

    # Locate subcommand (first non-option argument after 'erb')
    subcmd: str | None = None
    subcmd_idx = -1
    for idx in range(1, len(clean_words)):
        w = clean_words[idx]
        if not w.startswith("-") and idx < cword:
            subcmd = w.lower()
            subcmd_idx = idx
            break

    # If no subcommand found yet or cursor is right on the subcommand position
    if subcmd is None or subcmd_idx == cword:
        return [(val, desc) for val, desc in SUBCOMMAND_SPECS if val.lower().startswith(inc)]

    # Determine previous word
    prev_word = clean_words[cword - 1] if cword - 1 < len(clean_words) else ""

    # Option value completions based on previous flag
    if prev_word == "--profile":
        existing_profiles: list[str] = []
        for i in range(1, cword - 1):
            if clean_words[i] == "--profile" and i + 1 < len(clean_words):
                existing_profiles.append(clean_words[i + 1])

        class _ProfileCtx:
            params = {"profile": existing_profiles}

        return complete_profile(ctx=_ProfileCtx(), incomplete=incomplete)
    if prev_word == "--skip":
        existing_skips: list[str] = []
        for i in range(1, cword - 1):
            if clean_words[i] == "--skip" and i + 1 < len(clean_words):
                existing_skips.append(clean_words[i + 1])

        class _SkipCtx:
            params = {"skip": existing_skips}

        return complete_skip_agents(ctx=_SkipCtx(), incomplete=incomplete)
    if prev_word == "--fail-on":
        return complete_fail_on(incomplete=incomplete)
    if prev_word in ("--format", "--output-format"):
        return complete_output_format(incomplete=incomplete)
    if prev_word in ("--provider", "-p"):
        return complete_provider(incomplete=incomplete)
    if prev_word == "--vertex-location":
        return complete_vertex_location(incomplete=incomplete)
    if prev_word in ("--model", "-m"):
        is_gemini = "--gemini" in clean_words
        is_vertex = "--vertex-ai" in clean_words or "--vertex" in clean_words
        is_openrouter = "--openrouter" in clean_words
        is_ollama = "--ollama" in clean_words
        is_zdr = ("--zdr" in clean_words) or _is_openrouter_zdr_env_enabled()
        specs = _resolve_model_specs(
            is_ollama=is_ollama,
            is_openrouter=is_openrouter,
            is_gemini=is_gemini,
            is_vertex=is_vertex,
            is_zdr=is_zdr,
        )
        return [(v, d) for v, d in specs if v.lower().startswith(inc)]
    if prev_word in (
        "--output",
        "-o",
        "--agent-config",
        "--vertex-project",
        "--host",
        "--port",
        "--api-key",
        "-k",
    ):
        return []

    target_command_specs: dict[str, tuple[list[tuple[str, str]], bool]] = {
        "review": (REVIEW_OPTION_SPECS, False),
        "analyze": (ANALYZE_OPTION_SPECS, False),
        "evidence": (EVIDENCE_OPTION_SPECS, False),
        "dashboard": (DASHBOARD_OPTION_SPECS, True),
        "reports": (DASHBOARD_OPTION_SPECS, True),
    }
    if subcmd in target_command_specs:
        option_specs, is_dashboard = target_command_specs[subcmd]
        return _complete_target_and_options(
            clean_words,
            subcmd_idx,
            cword,
            incomplete,
            option_specs,
            is_dashboard=is_dashboard,
        )

    # Setup & configure commands completions
    if subcmd in ("setup", "configure"):
        if incomplete.startswith("-"):
            return [(v, d) for v, d in SETUP_OPTION_SPECS if v.startswith(incomplete)]
        return complete_provider(incomplete=incomplete)

    # Completion command completions
    if subcmd == "completion":
        actions = [
            w
            for i, w in enumerate(clean_words[subcmd_idx + 1 : cword])
            if not w.startswith("-") and w.strip()
        ]
        if not actions:
            actions_list = [
                ("install", "Install shell autocomplete script into rc file"),
                ("show", "Display shell autocomplete script on stdout"),
                ("uninstall", "Remove shell autocomplete script and shell configuration"),
            ]
            return [(v, d) for v, d in actions_list if v.startswith(inc)]
        action = actions[0].lower()
        if action in ("install", "show"):
            shells = [
                ("bash", "Bash completion script"),
                ("zsh", "Zsh completion script"),
                ("fish", "Fish completion script"),
            ]
            return [(v, d) for v, d in shells if v.startswith(inc)]
        return []

    return []


def run_cli_completion(args: list[str]) -> int:
    """Internal fast entrypoint for `erb _complete --cword <N> -- <words...>`."""
    cword = 1
    words: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--cword" and i + 1 < len(args):
            try:
                cword = int(args[i + 1])
            except ValueError:
                cword = 1
            i += 2
        elif arg.startswith("--cword="):
            try:
                cword = int(arg.split("=", 1)[1])
            except ValueError:
                cword = 1
            i += 1
        elif arg == "--":
            words = args[i + 1 :]
            break
        else:
            words.append(arg)
            i += 1

    incomplete = ""
    if 0 <= cword < len(words):
        incomplete = words[cword]
    else:
        incomplete = ""

    completions = resolve_cli_completions(words, cword, incomplete)
    for val, desc in completions:
        if desc:
            sys.stdout.write(f"{val}\t{desc}\n")
        else:
            sys.stdout.write(f"{val}\n")
    sys.stdout.flush()
    return 0


# ---------------------------------------------------------------------------
# Shell Script Generators (Zsh, Bash, Fish)
# ---------------------------------------------------------------------------


def generate_zsh_completion() -> str:
    """Generate Zsh completion script with Royal Blue theme and Space trigger."""
    return """#compdef erb
# ==============================================================================
#  ERB Zsh Autocompletion Script
#  Theme: Royal Blue (#2563eb / 48;5;25) selection highlight
#  Order: Strict relevance ordering via compadd -V (unsorted)
#  Trigger: <Tab> and <Space> on 'erb' commands
# ==============================================================================

zmodload zsh/complist 2>/dev/null || true
zstyle ':completion:*:*:erb:*' menu yes select
zstyle ':completion:*:*:erb:*' group-name ''
zstyle ':completion:*:*:erb:*:default' list-colors \
  '=(#b)([a-zA-Z0-9_.,/-]#)( *-- *)=0=1;38;5;39=38;5;245' \
  'ma=48;5;25;38;5;255;1'

_erb() {
  local -a raw_values display_descriptions
  local val desc

  local cword=$((CURRENT - 1))
  while IFS=$'\t' read -r val desc; do
    [[ -z "$val" ]] && continue
    raw_values+=("$val")
    if [[ -n "$desc" ]]; then
      display_descriptions+=("$(printf '%-14s -- %s' "$val" "$desc")")
    else
      display_descriptions+=("$val")
    fi
  done < <(erb _complete --cword "$cword" -- "${words[@]}" 2>/dev/null)

  if [[ ${#raw_values[@]} -gt 0 ]]; then
    compadd -Q -V erb_suggestions -d display_descriptions -a raw_values
  fi
}

compdef _erb erb 2>/dev/null || true

_erb_magic_space() {
  zle self-insert
  local flag_pat="^[[:space:]]*erb[[:space:]]+(--profile|--skip|--fail-on|"
  flag_pat+="--format|--output-format|--provider|--model|--vertex-location|"
  flag_pat+="dashboard|reports|setup|configure|completion)[[:space:]]+$"
  if [[ "$LBUFFER" =~ ^[[:space:]]*erb[[:space:]]+$ ]] || \
     [[ "$LBUFFER" =~ $flag_pat ]] || \
     [[ "$LBUFFER" =~ ^[[:space:]]*erb[[:space:]]+.*[[:space:]]+$ ]]; then
    zle expand-or-complete
  fi
}
zle -N _erb_magic_space
bindkey " " _erb_magic_space
"""


def generate_bash_completion() -> str:
    """Generate Bash completion script with Royal Blue interactive menu and Space trigger."""
    return """# ==============================================================================
#  ERB Bash Autocompletion Script
#  Theme: Royal Blue (#2563eb / 48;5;25) selection highlight
#  Order: Strict relevance ordering (never sorted alphabetically)
#  Trigger: <Tab> and <Space> on 'erb' commands with interactive arrow keys
# ==============================================================================

_erb_draw_menu() {
  local sel_idx="$1"
  shift
  local -a items=("$@")
  local n=${#items[@]}
  [[ $n -eq 0 ]] && return

  local max_cmd_len=16
  local max_desc_len=0
  for entry in "${items[@]}"; do
    local v="${entry%%$'\\t'*}"
    local d="${entry#*$'\\t'}"
    [[ "$v" == "$d" ]] && d=""
    (( ${#v} > max_cmd_len )) && max_cmd_len=${#v}
    (( ${#d} > max_desc_len )) && max_desc_len=${#d}
  done

  local term_cols="${COLUMNS:-$(tput cols 2>/dev/null || echo 120)}"
  [[ -z "$term_cols" || "$term_cols" -lt 40 ]] && term_cols=120
  local avail_desc=$(( term_cols - max_cmd_len - 10 ))
  [[ $avail_desc -lt 20 ]] && avail_desc=20

  local desc_width=$max_desc_len
  if (( max_desc_len > avail_desc )); then
    desc_width=$avail_desc
  fi

  local inner_width=$(( max_cmd_len + desc_width + 5 ))
  local dashes
  printf -v dashes '%*s' "$inner_width" ''
  dashes="${dashes// /─}"

  local BLUE_BG=$'\\033[48;5;25;38;5;255;1m'
  local BRIGHT_BLUE=$'\\033[1;38;5;39m'
  local SLATE=$'\\033[38;5;245m'
  local RESET=$'\\033[0m'

  printf "\\n" >&2
  printf "┌%s┐\\n" "$dashes" >&2
  local i=0
  for entry in "${items[@]}"; do
    local val="${entry%%$'\\t'*}"
    local desc="${entry#*$'\\t'}"
    [[ "$val" == "$desc" ]] && desc=""
    local cmd_pad="$val"
    if (( ${#cmd_pad} > max_cmd_len )); then
      cmd_pad="${val:0:$max_cmd_len}"
    fi
    local desc_pad="$desc"
    if (( ${#desc_pad} > desc_width )); then
      desc_pad="${desc:0:$(( desc_width - 3 ))}..."
    fi

    if [[ $i -eq $sel_idx ]]; then
      printf "│ %s▸ %-*s%s %s%-*s%s │\\n" \\
        "$BLUE_BG" "$max_cmd_len" "$cmd_pad" "$RESET" \\
        "$SLATE" "$desc_width" "$desc_pad" "$RESET" >&2
    else
      printf "│   %s%-*s%s %s%-*s%s │\\n" \\
        "$BRIGHT_BLUE" "$max_cmd_len" "$cmd_pad" "$RESET" \\
        "$SLATE" "$desc_width" "$desc_pad" "$RESET" >&2
    fi
    ((i++))
  done
  printf "└%s┘\\n" "$dashes" >&2
  local first_val="${items[$sel_idx]%%$'\\t'*}"
  printf "\\r%s(Press <Tab> to insert '%s', or use ↑/↓ arrows to select)%s\\n" \\
    "$SLATE" "$first_val" "$RESET" >&2
}

_erb_interactive_menu() {
  local -a items=("$@")
  local n=${#items[@]}
  [[ $n -eq 0 ]] && return 0

  local selected_idx=0
  _erb_draw_menu "$selected_idx" "${items[@]}"

  local key rest
  while true; do
    IFS= read -rsn1 key < /dev/tty || break
    if [[ "$key" == $'\\x1b' ]]; then
      read -rsn2 -t 0.05 rest < /dev/tty || rest=""
      if [[ "$rest" == "[B" ]]; then
        selected_idx=$(( (selected_idx + 1) % n ))
        printf "\\033[%dA\\r\\033[J" "$((n + 4))" >&2
        _erb_draw_menu "$selected_idx" "${items[@]}"
      elif [[ "$rest" == "[A" ]]; then
        selected_idx=$(( (selected_idx - 1 + n) % n ))
        printf "\\033[%dA\\r\\033[J" "$((n + 4))" >&2
        _erb_draw_menu "$selected_idx" "${items[@]}"
      else
        printf "\\033[%dA\\r\\033[J" "$((n + 4))" >&2
        break
      fi
    elif [[ "$key" == $'\\t' || "$key" == "" || "$key" == $'\\n' || "$key" == $'\\r' ]]; then
      printf "\\033[%dA\\r\\033[J" "$((n + 4))" >&2
      local sel_entry="${items[$selected_idx]}"
      local sel_val="${sel_entry%%$'\\t'*}"
      local line_before="${READLINE_LINE:0:$READLINE_POINT}"
      local line_after="${READLINE_LINE:$READLINE_POINT}"
      if [[ "$line_before" =~ ([^[:space:]]+)$ ]]; then
        local cur_word="${BASH_REMATCH[1]}"
        line_before="${line_before:0:$(( ${#line_before} - ${#cur_word} ))}"
      fi
      local suffix=" "
      if [[ "$sel_val" == *, || "$sel_val" == *= ]]; then
        suffix=""
      fi
      READLINE_LINE="${line_before}${sel_val}${suffix}${line_after}"
      READLINE_POINT=$(( ${#line_before} + ${#sel_val} + ${#suffix} ))
      break
    elif [[ "$key" == $'\\x7f' || "$key" == $'\\b' ]]; then
      printf "\\033[%dA\\r\\033[J" "$((n + 4))" >&2
      if (( READLINE_POINT > 0 )); then
        READLINE_LINE="${READLINE_LINE:0:$((READLINE_POINT - 1))}${READLINE_LINE:$READLINE_POINT}"
        READLINE_POINT=$((READLINE_POINT - 1))
      fi
      break
    else
      printf "\\033[%dA\\r\\033[J" "$((n + 4))" >&2
      READLINE_LINE="${READLINE_LINE:0:$READLINE_POINT}${key}${READLINE_LINE:$READLINE_POINT}"
      READLINE_POINT=$((READLINE_POINT + ${#key}))
      break
    fi
  done
}

_erb_completion() {
  local cur cword
  COMPREPLY=()
  cword=$COMP_CWORD
  cur="${COMP_WORDS[cword]}"

  local -a raw_items=()
  local -a matches=()
  while IFS= read -r line; do
    [[ -n "$line" ]] && raw_items+=("$line")
  done < <(erb _complete --cword "$cword" -- "${COMP_WORDS[@]}" 2>/dev/null)

  [[ ${#raw_items[@]} -eq 0 ]] && return 0

  for item in "${raw_items[@]}"; do
    local val="${item%%$'\\t'*}"
    matches+=("$val")
  done

  local top_match="${matches[0]}"

  if [[ ${#matches[@]} -eq 1 ]]; then
    COMPREPLY=("${top_match}")
  else
    COMPREPLY=("${top_match}")
  fi
  return 0
}

_erb_magic_space() {
  local line="${READLINE_LINE:0:$READLINE_POINT}"
  READLINE_LINE="${READLINE_LINE:0:$READLINE_POINT} ${READLINE_LINE:$READLINE_POINT}"
  READLINE_POINT=$((READLINE_POINT + 1))
  if [[ "$line" =~ ^[[:space:]]*erb$ ]] || [[ "$line" =~ ^[[:space:]]*erb[[:space:]]+.* ]]; then
    local -a comp_words=($READLINE_LINE)
    local cword=${#comp_words[@]}
    local -a raw_items=()
    while IFS= read -r l; do
      [[ -n "$l" ]] && raw_items+=("$l")
    done < <(erb _complete --cword "$cword" -- "${comp_words[@]}" 2>/dev/null)
    if [[ ${#raw_items[@]} -gt 0 && -t 2 && -r /dev/tty ]]; then
      _erb_interactive_menu "${raw_items[@]}"
    fi
  fi
}

if [[ $- == *i* ]]; then
  bind -x '" ": _erb_magic_space' 2>/dev/null || true
fi
complete -o default -F _erb_completion erb
"""


def generate_fish_completion() -> str:
    """Generate Fish completion script with Royal Blue pager theme (-k) and Space trigger."""
    return """# ==============================================================================
#  ERB Fish Autocompletion Script
#  Theme: Royal Blue (1d4ed8) pager highlight
#  Order: Strict relevance ordering (-k)
#  Trigger: <Tab> and <Space> on 'erb' commands
# ==============================================================================

set -g fish_pager_color_selected_background --background=1d4ed8
set -g fish_pager_color_selected_completion ffffff --bold
set -g fish_pager_color_completion 38bdf8
set -g fish_pager_color_description 94a3b8

function __erb_complete
    set -l cmd (commandline -cop)
    set -l cword (count $cmd)
    erb _complete --cword $cword -- $cmd 2>/dev/null
end

complete -c erb -f -k -a "(__erb_complete)"

function _erb_magic_space
    commandline -i ' '
    set -l cmd (commandline -b)
    if string match -r '^\\s*erb\\s*$' "$cmd" >/dev/null
        commandline -f complete
    else if string match -r '^\\s*erb\\s+.*' "$cmd" >/dev/null
        commandline -f complete
    end
end

bind ' ' _erb_magic_space
"""


# ---------------------------------------------------------------------------
# Installation and Uninstallation Logic
# ---------------------------------------------------------------------------

AUTOCOMPLETE_HEADER = "# ERB CLI Autocomplete"


def _get_home_dir(home: Path | None = None) -> Path:
    if home is not None:
        return home
    env_home = os.environ.get("HOME")
    if env_home:
        return Path(env_home)
    return Path.home()


def install_completion(
    shell: str | None = None,
    home: Path | None = None,
) -> list[Path]:
    """Install shell autocomplete script to ~/.erb/completions/ and update shell rc files."""
    home_dir = _get_home_dir(home)
    completions_dir = home_dir / ".erb" / "completions"
    completions_dir.mkdir(parents=True, exist_ok=True)

    installed_files: list[Path] = []
    target_shells: set[str] = set()

    if shell:
        target_shells.add(shell.lower())
    else:
        # Detect login shell
        login_shell = Path(os.environ.get("SHELL", "bash")).name.lower()
        if login_shell in ("bash", "zsh", "fish"):
            target_shells.add(login_shell)
        # Also check existing rc files
        if (home_dir / ".bashrc").exists():
            target_shells.add("bash")
        if (home_dir / ".zshrc").exists():
            target_shells.add("zsh")
        if (home_dir / ".config" / "fish").exists():
            target_shells.add("fish")
        if not target_shells:
            target_shells.update(["bash", "zsh"])

    # 1. Bash
    if "bash" in target_shells:
        bash_script = completions_dir / "erb.bash"
        bash_script.write_text(generate_bash_completion(), encoding="utf-8")
        installed_files.append(bash_script)

        bashrc = home_dir / ".bashrc"
        source_line = (
            '[ -f "$HOME/.erb/completions/erb.bash" ] && source "$HOME/.erb/completions/erb.bash"'
        )
        content = bashrc.read_text(encoding="utf-8") if bashrc.exists() else ""
        if AUTOCOMPLETE_HEADER not in content and "erb.bash" not in content:
            new_content = content.rstrip() + f"\n\n{AUTOCOMPLETE_HEADER}\n{source_line}\n"
            bashrc.write_text(new_content, encoding="utf-8")

    # 2. Zsh
    if "zsh" in target_shells:
        zsh_script = completions_dir / "erb.zsh"
        zsh_script.write_text(generate_zsh_completion(), encoding="utf-8")
        installed_files.append(zsh_script)

        zshrc = home_dir / ".zshrc"
        source_line = (
            '[ -f "$HOME/.erb/completions/erb.zsh" ] && source "$HOME/.erb/completions/erb.zsh"'
        )
        content = zshrc.read_text(encoding="utf-8") if zshrc.exists() else ""
        if AUTOCOMPLETE_HEADER not in content and "erb.zsh" not in content:
            new_content = content.rstrip() + f"\n\n{AUTOCOMPLETE_HEADER}\n{source_line}\n"
            zshrc.write_text(new_content, encoding="utf-8")

    # 3. Fish
    if "fish" in target_shells:
        fish_script = completions_dir / "erb.fish"
        fish_content = generate_fish_completion()
        fish_script.write_text(fish_content, encoding="utf-8")
        installed_files.append(fish_script)

        fish_user_dir = home_dir / ".config" / "fish" / "completions"
        fish_user_dir.mkdir(parents=True, exist_ok=True)
        fish_user_file = fish_user_dir / "erb.fish"
        fish_user_file.write_text(fish_content, encoding="utf-8")
        installed_files.append(fish_user_file)

    return installed_files


def uninstall_completion(home: Path | None = None) -> list[Path]:
    """Uninstall shell autocomplete scripts and remove configuration hooks from rc files."""
    home_dir = _get_home_dir(home)
    removed_paths: list[Path] = []

    # 1. Remove completions directory
    completions_dir = home_dir / ".erb" / "completions"
    if completions_dir.exists():
        shutil.rmtree(completions_dir, ignore_errors=True)
        removed_paths.append(completions_dir)

    # 2. Remove fish completion file
    fish_user_file = home_dir / ".config" / "fish" / "completions" / "erb.fish"
    if fish_user_file.exists():
        try:
            fish_user_file.unlink()
            removed_paths.append(fish_user_file)
        except OSError:
            pass

    # 3. Clean .bashrc and .zshrc
    for rc_name in (".bashrc", ".zshrc"):
        rc_path = home_dir / rc_name
        if rc_path.is_file():
            try:
                lines = rc_path.read_text(encoding="utf-8").splitlines()
                new_lines: list[str] = []
                skip = False
                for line in lines:
                    if AUTOCOMPLETE_HEADER in line:
                        skip = True
                        continue
                    if skip and (".erb/completions/erb." in line or "source " in line):
                        skip = False
                        continue
                    if ".erb/completions/erb." in line:
                        continue
                    skip = False
                    new_lines.append(line)

                cleaned_content = "\n".join(new_lines).rstrip() + "\n"
                rc_path.write_text(cleaned_content, encoding="utf-8")
                removed_paths.append(rc_path)
            except OSError:
                pass

    return removed_paths
