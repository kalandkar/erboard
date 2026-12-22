from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Relevance-Ordered Subcommands & Options Specifications
# ---------------------------------------------------------------------------

SUPPORTED_SHELLS: tuple[str, ...] = ("bash", "zsh", "fish", "powershell")


def normalize_shell_name(shell: str | None) -> str | None:
    """Normalize shell name and map aliases (e.g. pwsh -> powershell)."""
    if shell is None:
        return None
    cleaned = shell.strip().lower()
    if not cleaned:
        return None
    cleaned_no_ext = cleaned.removesuffix(".exe")
    if cleaned_no_ext in ("pwsh", "powershell"):
        return "powershell"
    return cleaned_no_ext


def detect_shell() -> str:
    """Detect the active terminal shell (bash, zsh, fish, or powershell)."""
    env_shell = os.environ.get("SHELL", "").strip()
    if env_shell:
        shell_name = normalize_shell_name(Path(env_shell).name)
        if shell_name in SUPPORTED_SHELLS:
            return shell_name
    if sys.platform == "win32":
        return "powershell"
    if not env_shell and os.environ.get("PSModulePath"):
        return "powershell"
    return "bash"


SUBCOMMAND_SPECS: list[tuple[str, str]] = [
    ("review", "Execute an AI engineering review on the target directory"),
    ("dashboard", "Open or serve the local HTML report dashboard"),
    ("reports", "Alias for dashboard - view and compare historical evaluation reports"),
    ("setup", "Interactive setup for LLM provider API keys and default models"),
    ("configure", "Alias for setup - configure LLM provider credentials"),
    ("doctor", "Run environment diagnostics and verify configuration/auth health"),
    ("models", "List recommended and cached LLM models or refresh catalogs"),
    ("logs", "Browse, copy, and follow ERBoard diagnostic logs"),
    ("analyze", "Perform static repository analysis and output intelligence as JSON"),
    ("evidence", "Extract and display structured repository evidence items as JSON"),
    ("completion", "Install or display shell autocomplete scripts (bash, zsh, fish, powershell)"),
    ("version", "Display the installed ERBoard version"),
]

REVIEW_OPTION_SPECS: list[tuple[str, str]] = [
    ("--profile", "Review profile to execute (auto, full, quality, security, ...)"),
    ("--hiring-signals", "Run isolated full-repository Hiring Signals assessment"),
    ("--skip", "Skip individual specialist agents (comma-separated or repeatable)"),
    ("--fail-on", "Fail with exit code 1 when findings meet or exceed severity"),
    ("--format", "Output report format (terminal, json, text)"),
    ("--output", "Write report to file path instead of stdout"),
    ("--model", "Override the default LLM model name"),
    ("--thinking-level", "Gemini/Vertex AI reasoning depth (minimal, low, medium, high, xhigh)"),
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
    ("--fresh", "Discard existing checkpoint and start a fresh review"),
    ("--fail-fast", "Abort review immediately if any specialist agent fails"),
    ("--agent-config", "Path to a custom agent_config.json file"),
    ("--trust-repo-env", "Allow loading safe model/timeout overrides from target repository .env"),
    ("--trust-repo-config", "Allow loading <repo>/.erboard/agent_config.json for --profile auto"),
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

THINKING_LEVEL_SPECS: list[tuple[str, str]] = [
    ("medium", "Balanced reasoning depth and latency (recommended default)"),
    ("low", "Faster reasoning for quick multi-agent reviews"),
    ("high", "Deep reasoning for thorough architecture and security audits"),
    ("minimal", "Minimal reasoning overhead for maximum speed"),
    ("xhigh", "Maximum reasoning depth for critical deep audits"),
]

MODELS_OPTION_SPECS: list[tuple[str, str]] = [
    ("--refresh", "Refresh model catalogs from upstream provider endpoints"),
    ("--gemini", "Filter or refresh Google Gemini models"),
    ("--vertex-ai", "Filter or refresh Google Cloud Vertex AI models"),
    ("--openrouter", "Filter or refresh OpenRouter models"),
    ("--zdr", "Enforce OpenRouter Zero Data Retention catalog"),
    ("--ollama", "Filter or refresh local and cloud Ollama models"),
]

GEMINI_MODELS_CACHE = "gemini_models.json"
VERTEX_MODELS_CACHE = "vertex_models.json"
OPENROUTER_MODELS_CACHE = "openrouter_models.json"
OPENROUTER_ZDR_MODELS_CACHE = "openrouter_zdr_models.json"
OPENROUTER_LEGACY_ZDR_MODELS_CACHE = "openrouter__zdr_models.json"
OLLAMA_LOCAL_MODELS_CACHE = "ollama_local_models.json"
OLLAMA_CLOUD_MODELS_CACHE = "ollama_cloud_models.json"

RECOMMENDED_GEMINI_MODELS: list[tuple[str, str]] = [
    ("gemini-3.5-flash-lite", "[RECOMMENDED] Default fast Gemini model (250k TPM free tier)"),
    ("gemini-3.8-flash", "[RECOMMENDED] Balanced speed and deep software engineering reasoning"),
    ("gemini-4-hydrogen", "[RECOMMENDED] Frontier reasoning for complex architecture & security"),
    ("gemini-4-neon", "[RECOMMENDED] Fast frontier reasoning between Hydrogen and Carbon"),
    ("gemini-4-carbon", "[RECOMMENDED] Most capable Gemini 4 model for deep pre-release audits"),
]

RECOMMENDED_VERTEX_MODELS: list[tuple[str, str]] = [
    ("gemini-3.5-flash-lite", "[RECOMMENDED] Default fast Vertex AI model"),
    ("gemini-3.8-flash", "[RECOMMENDED] Balanced Vertex AI software engineering model"),
    ("gemini-4-hydrogen", "[RECOMMENDED] Frontier Vertex AI reasoning model"),
    ("gemini-4-neon", "[RECOMMENDED] Fast frontier reasoning between Hydrogen and Carbon"),
    ("gemini-4-carbon", "[RECOMMENDED] Most capable Vertex AI audit model"),
]

RECOMMENDED_OPENROUTER_MODELS: list[tuple[str, str]] = [
    (
        "cohere/north-mini-code:free",
        "[RECOMMENDED] Default free coding MoE (256k context, JSON schema)",
    ),
    (
        "nvidia/nemotron-3.5-lightning:free",
        "[RECOMMENDED] High-throughput free MoE (1M context)",
    ),
    (
        "recursive/flint:free",
        "[RECOMMENDED] Fast free codebase analysis model (262k context)",
    ),
    ("openrouter/free", "[RECOMMENDED] Smart free router with structured outputs"),
    (
        "google/gemini-3.5-flash-lite",
        "[RECOMMENDED] Fast low-cost structured-output model",
    ),
]

RECOMMENDED_OPENROUTER_ZDR_MODELS: list[tuple[str, str]] = [
    ("google/gemini-3.5-flash-lite", "[RECOMMENDED ZDR] Fast low-cost ZDR model"),
    ("openai/gpt-6-luna", "[RECOMMENDED ZDR] Ultra-budget zero-violation ZDR model"),
    ("openai/gpt-6.2-sol", "[RECOMMENDED ZDR] Frontier code review ZDR model"),
    ("anthropic/claude-sonnet-5.5", "[RECOMMENDED ZDR] High-precision code review ZDR model"),
]

RECOMMENDED_OLLAMA_LOCAL_MODELS: list[tuple[str, str]] = [
    ("qwen3.5:9b", "[RECOMMENDED Local] Default local model (8-12GB VRAM, 256k context)"),
    ("gemma4:26b", "[RECOMMENDED Local] Best 24GB VRAM / 32GB Mac MoE model (100% recall)"),
    ("qwen3.5:4b", "[RECOMMENDED Local] Lightweight local model (6-8GB VRAM, 256k context)"),
]

RECOMMENDED_OLLAMA_CLOUD_MODELS: list[tuple[str, str]] = [
    ("gemma4:31b-cloud", "[RECOMMENDED Ollama Cloud] Default cloud model (via ollama signin)"),
    ("gpt-oss:120b-cloud", "[RECOMMENDED Ollama Cloud] Fast low-cost cloud model"),
    ("kimi-k3.1-pro:cloud", "[RECOMMENDED Ollama Cloud] Frontier precision cloud model"),
]

VERTEX_FALLBACK_MODELS: list[str] = [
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

GEMINI_DEPRECATIONS_DOC_URL = "https://aistudio.google.com/docs/deprecations.md"
GEMINI_THINKING_DOC_URL = "https://aistudio.google.com/docs/thinking.md"
GEMINI_THINKING_LEVELS_CACHE = "gemini_thinking_levels.json"

_ALLOWED_THINKING_LEVELS: tuple[str, ...] = ("minimal", "low", "medium", "high", "xhigh")

_LEGACY_THINKING_BUDGET_PREFIXES: tuple[str, ...] = (
    "gemini-2.5-",
    "gemini-2.0-",
    "gemini-1.5-",
    "gemini-1.0-",
)

_THINKING_NON_TEXT_EXCLUDES: tuple[str, ...] = (
    "nano-banana",
    "image",
    "robotics",
    "live",
    "tts",
    "transcribe",
    "omni",
    "genie",
    "lyria",
    "embedding",
    "decision",
)

GEMINI_MODEL_ALIASES: dict[str, str] = {
    "gemini-4-helium": "gemini-helium",
}

_THINKING_MODEL_ALIASES = GEMINI_MODEL_ALIASES

DEFAULT_GEMINI_THINKING_LEVELS: dict[str, dict[str, Any]] = {
    "gemini-4-carbon": {
        "enabled_by_default": True,
        "default_level": "medium",
        "supported_levels": ["low", "medium", "high"],
    },
    "gemini-4-neon": {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["low", "medium", "high", "xhigh"],
    },
    "gemini-helium": {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["minimal", "low", "medium", "high", "xhigh"],
    },
    "gemini-4-hydrogen": {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["low", "medium", "high", "xhigh"],
    },
    "gemini-3.8-flash": {
        "enabled_by_default": True,
        "default_level": "medium",
        "supported_levels": ["low", "medium", "high"],
    },
    "gemini-3.6-flash": {
        "enabled_by_default": True,
        "default_level": "medium",
        "supported_levels": ["minimal", "low", "medium", "high"],
    },
    "gemini-3.5-flash-lite": {
        "enabled_by_default": True,
        "default_level": "minimal",
        "supported_levels": ["minimal", "low", "medium", "high"],
    },
    "gemini-3.1-pro-preview": {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["low", "medium", "high"],
    },
    "gemini-3.1-flash-lite": {
        "enabled_by_default": True,
        "default_level": "minimal",
        "supported_levels": ["minimal", "low", "medium", "high"],
    },
    "gemini-3-flash-preview": {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["minimal", "low", "medium", "high"],
    },
    "gemini-3-pro-preview": {
        "enabled_by_default": True,
        "default_level": "high",
        "supported_levels": ["low", "high"],
    },
    "gemini-2.5-flash-lite": {
        "enabled_by_default": False,
        "default_level": None,
        "supported_levels": [],
    },
}

KNOWN_DEPRECATED_GEMINI_MODELS: frozenset[str] = frozenset(
    {
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-3-pro-preview",
        "gemini-3.1-flash-lite-preview",
        "gemini-3.5-flash",
        "gemini-3.7-flash",
        "gemini-4-argon",
        "gemini-pro",
        "gemini-pro-vision",
        "gemini-ultra",
    }
)

_LEGACY_GEMINI_FAMILY_PREFIXES: tuple[str, ...] = (
    "gemini-1.0-",
    "gemini-1.5-",
    "gemini-2.0-",
    "gemini-2.5-pro-",
    "gemini-2.5-flash-preview-",
    "gemini-2.5-flash-lite-preview-",
    "gemini-live-",
    "gemini-omni-",
    "gemini-nano-banana",
)

_NON_TEXT_GEMINI_SUBSTRINGS: tuple[str, ...] = (
    "embedding",
    "imagen",
    "veo",
    "aqa",
    "bisheng",
    "learnlm",
    "-tts",
    "-live",
    "-image",
    "-transcribe",
    "-audio",
    "computer-use",
    "robotics",
    "nano-banana",
    "omni",
)

_LEGACY_GEMINI_SUFFIXES: tuple[str, ...] = ("-001", "-002", "-latest", "-exp")

_DEPRECATED_DESC_PHRASES: tuple[str, ...] = (
    "deprecated",
    "discontinued",
    "shut down",
    "shutdown",
    "automatically route",
    "no longer available",
    "legacy ",
)

_GEMINI_MODEL_ID_RE = re.compile(r"\b(gemini-[a-z0-9][a-z0-9.-]*)\b")
_TABLE_SEPARATOR_RE = re.compile(r"^\|(?:\s*:?-{2,}:?\s*\|)+\s*$")
_SUBJECT_DEPRECATION_RE = re.compile(
    r"\b(gemini-[a-z0-9.-]+)\b`?\s+(?:is|was|will\s+be)\s+(?:deprecated|discontinued|shut\s*down)\b",
    re.IGNORECASE,
)
_NOT_DEPRECATED_RE = re.compile(r"\b(?:is|are|was|were)\s+not\s+deprecated\b", re.IGNORECASE)


def is_deprecated_or_non_review_gemini_model(
    model_id: str,
    *,
    description: str = "",
    extra_deprecated: set[str] | frozenset[str] = frozenset(),
) -> bool:
    """Return True if a Gemini model ID is deprecated, legacy, auto-routed, or non-text."""
    clean = (
        model_id.removeprefix("publishers/google/models/").removeprefix("models/").strip().lower()
    )
    if not clean or not clean.startswith("gemini-"):
        return True

    if extra_deprecated:
        extra_norm = {
            m.removeprefix("publishers/google/models/").removeprefix("models/").strip().lower()
            for m in extra_deprecated
        }
        if clean in extra_norm:
            return True

    if clean in KNOWN_DEPRECATED_GEMINI_MODELS:
        return True

    if clean in GEMINI_MODEL_ALIASES:
        return True

    if clean.startswith(_LEGACY_GEMINI_FAMILY_PREFIXES):
        return True

    if any(sub in clean for sub in _NON_TEXT_GEMINI_SUBSTRINGS):
        return True

    if clean.endswith(_LEGACY_GEMINI_SUFFIXES) or "-exp-" in clean:
        return True

    if description:
        desc_lower = description.lower()
        if any(phrase in desc_lower for phrase in _DEPRECATED_DESC_PHRASES):
            return True

    return False


_is_excluded_gemini_model = is_deprecated_or_non_review_gemini_model


def _extract_gemini_ids(text: str) -> list[str]:
    return [m.rstrip(".,;:") for m in _GEMINI_MODEL_ID_RE.findall(text.lower())]


def _protected_active_gemini_models() -> set[str]:
    return (
        {m[0].lower() for m in RECOMMENDED_GEMINI_MODELS}
        | {m[0].lower() for m in RECOMMENDED_VERTEX_MODELS}
        | {"gemini-4-neon"}
    )


def _parse_deprecated_gemini_models_from_markdown(markdown_text: str) -> set[str]:
    """Extract deprecated Gemini model IDs from AI Studio deprecations/models Markdown."""
    if not markdown_text:
        return set()

    deprecated: set[str] = set()
    lines = markdown_text.splitlines()
    current_heading = ""
    in_table_body = False
    is_deprecation_table = False

    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped:
            in_table_body = False
            is_deprecation_table = False
            continue

        if stripped.startswith("#"):
            current_heading = stripped.lstrip("#").strip()
            in_table_body = False
            is_deprecation_table = False
            if not _NOT_DEPRECATED_RE.search(current_heading):
                for match in _SUBJECT_DEPRECATION_RE.finditer(current_heading):
                    deprecated.add(match.group(1).rstrip(".,;:").lower())
            continue

        if stripped.startswith("|"):
            if _TABLE_SEPARATOR_RE.match(stripped):
                in_table_body = True
                continue

            cells = [c.strip() for c in stripped.strip("|").split("|")]
            next_line = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
            if _TABLE_SEPARATOR_RE.match(next_line):
                in_table_body = False
                header_lower = " ".join(cells).lower()
                heading_lower = current_heading.lower()
                is_deprecation_table = any(
                    kw in header_lower or kw in heading_lower
                    for kw in (
                        "deprecated",
                        "deprecation",
                        "shutdown",
                        "shut down",
                        "discontinued",
                    )
                )
                continue

            if in_table_body and is_deprecation_table and cells:
                first_cell = cells[0]
                if not _NOT_DEPRECATED_RE.search(stripped):
                    deprecated.update(_extract_gemini_ids(first_cell))
            continue

        in_table_body = False
        is_deprecation_table = False

        # Only match exact subject-verb deprecation statements, never prose replacement mentions.
        for match in _SUBJECT_DEPRECATION_RE.finditer(stripped):
            deprecated.add(match.group(1).rstrip(".,;:").lower())

    return deprecated - _protected_active_gemini_models()


def _fetch_gemini_deprecated_models(timeout: float = 5.0) -> set[str]:
    """Best-effort fetch of deprecated Gemini model IDs from Google AI Studio docs."""
    import urllib.request

    try:
        req = urllib.request.Request(
            GEMINI_DEPRECATIONS_DOC_URL,
            headers={"User-Agent": "erboard-cli"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            md_text = resp.read().decode("utf-8", errors="replace")
        return _parse_deprecated_gemini_models_from_markdown(md_text) - (
            _protected_active_gemini_models()
        )
    except Exception:
        return set()


_THINKING_SECTION_RE = re.compile(r"^##\s+Controlling thinking\b.*$", re.IGNORECASE)
_THINKING_DEFAULT_ON_RE = re.compile(r"\bon\s*\(\s*([a-z]+)\s*\)", re.IGNORECASE)


def _normalize_gemini_model_id(model_id: str) -> str:
    return (
        model_id.removeprefix("publishers/google/models/").removeprefix("models/").strip().lower()
    )


def _is_non_text_thinking_model(model_id: str) -> bool:
    if not model_id.startswith("gemini-"):
        return True
    if any(sub in model_id for sub in _THINKING_NON_TEXT_EXCLUDES):
        return True
    return any(sub in model_id for sub in _NON_TEXT_GEMINI_SUBSTRINGS)


def _copy_thinking_info(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "enabled_by_default": bool(entry.get("enabled_by_default", False)),
        "default_level": (
            str(entry["default_level"]).lower() if entry.get("default_level") else None
        ),
        "supported_levels": [
            str(lvl).lower()
            for lvl in entry.get("supported_levels", [])
            if str(lvl).lower() in _ALLOWED_THINKING_LEVELS
        ],
    }


def parse_thinking_levels_from_markdown(md_text: str) -> dict[str, dict[str, Any]]:
    """Parse per-model thinking_level support from Google AI Studio thinking.md."""
    if not md_text:
        return {}

    lines = md_text.splitlines()
    section_start: int | None = None
    for idx, raw_line in enumerate(lines):
        if _THINKING_SECTION_RE.match(raw_line.strip()):
            section_start = idx + 1
            break

    if section_start is None:
        return {}

    in_table_body = False
    is_thinking_table = False
    parsed: dict[str, dict[str, Any]] = {}

    for idx in range(section_start, len(lines)):
        stripped = lines[idx].strip()
        if re.match(r"^#{2,3}\s+", stripped):
            break
        if not stripped:
            if in_table_body and parsed:
                break
            continue

        if not stripped.startswith("|"):
            if in_table_body and parsed:
                break
            continue

        if _TABLE_SEPARATOR_RE.match(stripped):
            if is_thinking_table:
                in_table_body = True
            continue

        cells = [c.strip() for c in stripped.strip("|").split("|")]
        next_line = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
        if not in_table_body and _TABLE_SEPARATOR_RE.match(next_line):
            header_lower = " ".join(cells).lower()
            is_thinking_table = (
                "model" in header_lower and "default" in header_lower and "level" in header_lower
            )
            continue

        if not in_table_body or not is_thinking_table or len(cells) < 3:
            continue

        model_match = _GEMINI_MODEL_ID_RE.search(cells[0].lower())
        if model_match is None:
            continue
        model_id = _normalize_gemini_model_id(model_match.group(1).rstrip(".,;:"))
        if _is_non_text_thinking_model(model_id):
            continue

        default_cell = cells[1].strip("`").strip()
        default_lower = default_cell.lower()
        on_match = _THINKING_DEFAULT_ON_RE.search(default_lower)
        if on_match:
            enabled_by_default = True
            lvl = on_match.group(1).lower()
            default_level: str | None = lvl if lvl in _ALLOWED_THINKING_LEVELS else None
        elif default_lower.startswith("on"):
            enabled_by_default = True
            default_level = None
        else:
            enabled_by_default = False
            default_level = None

        # generateContent rejects thinking_level on Gemini 2.5 and earlier (thinking_budget only).
        if model_id.startswith(_LEGACY_THINKING_BUDGET_PREFIXES):
            enabled_by_default = False
            default_level = None
            supported_levels: list[str] = []
        else:
            supported_levels = []
            seen_levels: set[str] = set()
            for raw_lvl in cells[2].split(","):
                clean_lvl = raw_lvl.strip().strip("`*").strip().lower()
                if clean_lvl in _ALLOWED_THINKING_LEVELS and clean_lvl not in seen_levels:
                    seen_levels.add(clean_lvl)
                    supported_levels.append(clean_lvl)
            if default_level is not None and default_level not in supported_levels:
                default_level = None

        parsed[model_id] = {
            "enabled_by_default": enabled_by_default,
            "default_level": default_level,
            "supported_levels": supported_levels,
        }

    return parsed


def _write_thinking_levels_cache(cache_path: Path, data: dict[str, dict[str, Any]]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _read_thinking_levels_cache_file(cache_path: Path) -> dict[str, dict[str, Any]] | None:
    if not cache_path.is_file():
        return None
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict) or not raw:
        return None
    cleaned: dict[str, dict[str, Any]] = {}
    for key, val in raw.items():
        if (
            isinstance(key, str)
            and isinstance(val, dict)
            and isinstance(val.get("supported_levels"), list)
        ):
            cleaned[_normalize_gemini_model_id(key)] = _copy_thinking_info(val)
    return cleaned or None


def load_gemini_thinking_levels() -> dict[str, dict[str, Any]]:
    """Load cached per-model Gemini thinking levels, falling back to built-in defaults."""
    cache_path = get_completions_dir() / GEMINI_THINKING_LEVELS_CACHE
    cached = _read_thinking_levels_cache_file(cache_path)
    if cached is not None:
        return cached
    return {k: _copy_thinking_info(v) for k, v in DEFAULT_GEMINI_THINKING_LEVELS.items()}


def get_model_thinking_info(model_id: str | None) -> dict[str, Any] | None:
    """Look up thinking_level metadata for a Gemini/Vertex AI model ID.

    Returns None (fail-open) for unknown future models or empty inputs.
    """
    if not model_id or not isinstance(model_id, str):
        return None
    clean = _normalize_gemini_model_id(model_id)
    if not clean:
        return None

    levels = load_gemini_thinking_levels()
    if clean in levels:
        return _copy_thinking_info(levels[clean])

    alias_target = _THINKING_MODEL_ALIASES.get(clean)
    if alias_target and alias_target in levels:
        return _copy_thinking_info(levels[alias_target])

    if clean.endswith("-customtools"):
        base = clean.removesuffix("-customtools")
        if base in levels:
            return _copy_thinking_info(levels[base])
        base_alias = _THINKING_MODEL_ALIASES.get(base)
        if base_alias and base_alias in levels:
            return _copy_thinking_info(levels[base_alias])

    if clean.startswith(_LEGACY_THINKING_BUDGET_PREFIXES):
        return {
            "enabled_by_default": False,
            "default_level": None,
            "supported_levels": [],
        }

    return None


def refresh_gemini_thinking_levels_catalog(timeout: float = 10.0) -> tuple[int, str]:
    """Fetch and cache per-model Gemini thinking levels from aistudio.google.com."""
    import urllib.request

    cache_path = get_completions_dir() / GEMINI_THINKING_LEVELS_CACHE
    is_pytest = "PYTEST_CURRENT_TEST" in os.environ
    is_urlopen_mocked = _is_mocked(urllib.request.urlopen, "urllib.request")

    parsed: dict[str, dict[str, Any]] = {}
    if not is_pytest or is_urlopen_mocked:
        try:
            req = urllib.request.Request(
                GEMINI_THINKING_DOC_URL,
                headers={"User-Agent": "erboard-cli"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                md_text = resp.read().decode("utf-8", errors="replace")
            parsed = parse_thinking_levels_from_markdown(md_text)
        except Exception:
            parsed = {}

    if parsed:
        _write_thinking_levels_cache(cache_path, parsed)
        return (
            len(parsed),
            f"Successfully cached thinking levels for {len(parsed)} Gemini models",
        )

    existing = _read_thinking_levels_cache_file(cache_path)
    if existing is not None:
        return (
            len(existing),
            f"Preserved existing thinking levels cache ({len(existing)} models)",
        )

    fallback = {k: _copy_thinking_info(v) for k, v in DEFAULT_GEMINI_THINKING_LEVELS.items()}
    try:
        _write_thinking_levels_cache(cache_path, fallback)
    except OSError:
        pass
    return (
        len(fallback),
        f"Cached built-in fallback thinking levels for {len(fallback)} Gemini models",
    )


_OPENROUTER_EXCLUDED_NAMESPACES: tuple[str, ...] = (
    "elevenlabs/",
    "deepgram/",
    "assemblyai/",
    "speechify/",
    "krea/",
    "hexgrad/",
    "canopylabs/",
    "sesame/",
    "sentence-transformers/",
    "baai/",
    "thenlper/",
    "intfloat/",
    "moondream/",
)

_OPENROUTER_EXCLUDED_SUBSTRINGS: tuple[str, ...] = (
    "embed",
    "rerank",
    "bge-",
    "gte-",
    "-tts",
    "-stt",
    "-asr",
    "transcribe",
    "whisper",
    "parakeet",
    "voxtral",
    "voice",
    "audio",
    "lyria",
    "chirp",
    "omni",
    "-image",
    "nano-banana",
    "imagen",
    "veo",
    "-edit",
    "llama-guard",
    "safeguard",
    "-guard",
    "classify",
    "decider",
    "-decide",
    "-decisions",
    "/hy-mt",
    "bodybuilder",
    "scaledown/summarize",
    "scaledown/extract",
    "relace/relace-apply",
    "relace/relace-search",
)

_NON_TEXT_OUTPUT_MODALITIES: frozenset[str] = frozenset({"image", "audio", "video", "embeddings"})


def is_excluded_openrouter_model(
    model_id: str,
    *,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Return True if an OpenRouter model ID or metadata is non-text, alias, batch, or utility."""
    raw = model_id.strip()
    if not raw:
        return True

    if raw.startswith("~"):
        return True

    lower = raw.lower()
    if lower.endswith(":batch"):
        return True

    if lower.startswith(_OPENROUTER_EXCLUDED_NAMESPACES):
        return True

    if any(sub in lower for sub in _OPENROUTER_EXCLUDED_SUBSTRINGS):
        return True

    if lower.startswith("google/gemini-"):
        gemini_slug = lower.removeprefix("google/").split(":", 1)[0]
        if is_deprecated_or_non_review_gemini_model(gemini_slug):
            return True

    if isinstance(metadata, dict):
        arch = metadata.get("architecture")
        if isinstance(arch, dict):
            input_mods = arch.get("input_modalities")
            if isinstance(input_mods, list) and input_mods:
                in_set = {str(m).strip().lower() for m in input_mods if m}
                if in_set and "text" not in in_set:
                    return True

            output_mods = arch.get("output_modalities")
            if isinstance(output_mods, list) and output_mods:
                out_set = {str(m).strip().lower() for m in output_mods if m}
                if out_set:
                    if "text" not in out_set:
                        return True
                    if out_set & _NON_TEXT_OUTPUT_MODALITIES:
                        return True

            modality = arch.get("modality")
            if isinstance(modality, str) and "->" in modality:
                out_side = modality.split("->", 1)[1].strip().lower()
                if "text" not in out_side or any(
                    k in out_side for k in ("image", "audio", "video", "embed")
                ):
                    return True

    return False


MODEL_SPECS_GEMINI: list[tuple[str, str]] = RECOMMENDED_GEMINI_MODELS

MODEL_SPECS_OPENROUTER: list[tuple[str, str]] = [
    *RECOMMENDED_OPENROUTER_MODELS,
    ("anthropic/claude-sonnet-5.5", "OpenRouter model"),
    ("meta-llama/llama-3.3-70b-instruct", "OpenRouter model"),
]

MODEL_SPECS_OLLAMA: list[tuple[str, str]] = [
    *RECOMMENDED_OLLAMA_LOCAL_MODELS,
    *RECOMMENDED_OLLAMA_CLOUD_MODELS,
]

MODEL_SPECS_ALL: list[tuple[str, str]] = [
    *RECOMMENDED_GEMINI_MODELS,
    ("google/gemini-3.5-flash-lite", "OpenRouter model"),
    ("anthropic/claude-sonnet-5.5", "OpenRouter model"),
    *RECOMMENDED_OLLAMA_LOCAL_MODELS,
    *RECOMMENDED_OLLAMA_CLOUD_MODELS,
]

DASHBOARD_OPTION_SPECS: list[tuple[str, str]] = [
    ("--hiring-signals", "Open the Hiring Signals dashboard (hiring-signals-report.html)"),
    ("--refresh-ui", "Regenerate HTML dashboard templates without running LLM review"),
    ("--all", "Refresh or operate across all available project reports in ~/.erboard/reports/"),
    ("--serve", "Run the dashboard HTTP server (default)"),
    ("--no-serve", "Do not run the dashboard HTTP server"),
    ("--open", "Automatically open report dashboard in the default browser"),
    ("--no-open", "Do not open report dashboard in the default browser"),
    ("--lan", "Expose dashboard on your local network (shorthand for --host 0.0.0.0)"),
    ("--no-qr", "Disable terminal QR code when sharing on LAN (--lan)"),
    ("--host", "Host interface to bind HTTP server to (default: 127.0.0.1)"),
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

DOCTOR_OPTION_SPECS: list[tuple[str, str]] = [
    ("--json", "Output diagnostic report as machine-readable JSON to stdout"),
    ("--gemini", "Diagnose Google Gemini configuration"),
    ("--vertex-ai", "Diagnose Google Cloud Vertex AI configuration"),
    ("--openrouter", "Diagnose OpenRouter configuration"),
    ("--zdr", "Validate OpenRouter Zero Data Retention compatibility"),
    ("--ollama", "Diagnose Ollama configuration"),
    ("--model", "Override LLM model for diagnostic validation"),
    ("--help", "Show this message and exit"),
]

LOGS_OPTION_SPECS: list[tuple[str, str]] = [
    ("-f", "Stream live logs of a currently running ERBoard session"),
    ("--follow", "Stream live logs of a currently running ERBoard session"),
    ("--path", "Print the absolute path to the most recent log file and exit"),
    ("--list", "Print a plain list of log sessions without interactive prompts"),
    ("--copy", "Copy the most recent log file to a destination directory or file path"),
    ("--raw", "Output raw JSONL lines instead of formatted terminal output"),
    ("--level", "Filter displayed log entries by minimum level (debug, info, warning, error)"),
    ("--agent", "Filter displayed log entries to a specific agent name"),
    ("--help", "Show this message and exit"),
]

LOG_LEVEL_SPECS: list[tuple[str, str]] = [
    ("debug", "Include DEBUG, INFO, WARNING, and ERROR entries"),
    ("info", "Include INFO, WARNING, and ERROR entries"),
    ("warning", "Include WARNING and ERROR entries"),
    ("error", "Include ERROR and CRITICAL entries only"),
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


def complete_thinking_level(
    ctx: Any = None,
    incomplete: str = "",
    *,
    model: str | None = None,
) -> list[tuple[str, str]]:
    """Complete Gemini / Vertex AI thinking levels, filtered by model support when known."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
        ctx = None

    if model is None and ctx is not None and hasattr(ctx, "params"):
        params = ctx.params
        if isinstance(params, dict):
            raw_model = params.get("model")
            if isinstance(raw_model, str) and raw_model.strip():
                model = raw_model.strip()

    inc_lower = incomplete.lower()
    info = get_model_thinking_info(model)
    if info is not None:
        supported = {str(lvl).lower() for lvl in info.get("supported_levels", [])}
        if not supported:
            return []
        default_lvl = str(info["default_level"]).lower() if info.get("default_level") else None
        results: list[tuple[str, str]] = []
        for val, desc in THINKING_LEVEL_SPECS:
            if val.lower() not in supported:
                continue
            if not val.lower().startswith(inc_lower):
                continue
            if default_lvl and val.lower() == default_lvl and "[model default]" not in desc.lower():
                desc = f"{desc} [model default]"
            results.append((val, desc))
        return results

    return [(val, desc) for val, desc in THINKING_LEVEL_SPECS if val.lower().startswith(inc_lower)]


def complete_vertex_location(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete Vertex AI region / location slugs ordered by recommendation priority."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()

    from erboard.llm.settings import load_vertex_locations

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


def get_completions_dir() -> Path:
    """Return the Path to ~/.erboard/completions/."""
    if "PYTEST_CURRENT_TEST" in os.environ and "ERB_HOME" not in os.environ:
        return Path("/nonexistent/erboard/completions")
    from erboard.llm.settings import get_erb_home

    return get_erb_home() / "completions"


def to_ollama_cloud_tag(raw_name: str) -> str:
    """Deterministic :cloud / -cloud tag normalizer for Ollama models."""
    name = raw_name.strip()
    if not name:
        return name
    lower = name.lower()
    # 1. Already ends with -cloud or :cloud -> keep exact
    if lower.endswith("-cloud") or lower.endswith(":cloud"):
        return name
    # 2. Has a ':size' or ':variant' tag (e.g. 'gemma4:31b', 'qwen3-coder:480b') -> append '-cloud'
    if ":" in name:
        return f"{name}-cloud"
    # 3. No colon at all (e.g. 'nemotron-3-super', 'kimi-k2.5') -> append ':cloud'
    return f"{name}:cloud"


def load_gemini_models() -> list[tuple[str, str]]:
    """Return pinned Gemini models followed by deduplicated models from gemini_models.json."""
    results: list[tuple[str, str]] = list(RECOMMENDED_GEMINI_MODELS)
    seen: set[str] = {m[0].lower() for m in results}

    catalog_path = get_completions_dir() / GEMINI_MODELS_CACHE
    if not catalog_path.is_file():
        return results

    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return results

    entries = raw.get("models") if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        return results

    for entry in entries:
        desc = ""
        if isinstance(entry, dict):
            name = str(entry.get("name", "")).strip()
            desc = str(entry.get("description", "") or "")
            methods = entry.get("supportedGenerationMethods", [])
            if methods and "generateContent" not in methods:
                continue
            val = name.removeprefix("models/").strip()
        elif isinstance(entry, str):
            val = entry.removeprefix("models/").strip()
        else:
            continue

        if not val or is_deprecated_or_non_review_gemini_model(val, description=desc):
            continue
        if val.lower() in seen:
            continue
        seen.add(val.lower())
        results.append((val, "Google Gemini model"))

    return results


def load_vertex_models() -> list[tuple[str, str]]:
    """Return pinned Vertex models followed by deduplicated models from vertex_models.json."""
    results: list[tuple[str, str]] = list(RECOMMENDED_VERTEX_MODELS)
    seen: set[str] = {m[0].lower() for m in results}

    catalog_path = get_completions_dir() / VERTEX_MODELS_CACHE
    if not catalog_path.is_file():
        return results

    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return results

    entries = None
    if isinstance(raw, dict):
        entries = raw.get("models") or raw.get("publisherModels") or raw.get("data")
    elif isinstance(raw, list):
        entries = raw

    if not isinstance(entries, list):
        return results

    for entry in entries:
        desc = ""
        if isinstance(entry, dict):
            name = str(entry.get("name") or entry.get("id") or entry.get("model") or "").strip()
            desc = str(entry.get("description", "") or "")
        elif isinstance(entry, str):
            name = entry.strip()
        else:
            continue

        clean = name.removeprefix("publishers/google/models/").removeprefix("models/").strip()
        if not clean or is_deprecated_or_non_review_gemini_model(clean, description=desc):
            continue
        if clean.lower() in seen:
            continue
        seen.add(clean.lower())
        results.append((clean, "Vertex AI publisher model"))

    return results


def load_openrouter_models() -> list[tuple[str, str]]:
    """Return pinned standard OpenRouter models followed by models from openrouter_models.json."""
    results: list[tuple[str, str]] = list(RECOMMENDED_OPENROUTER_MODELS)
    seen: set[str] = {m[0].lower() for m in results}

    catalog_path = get_completions_dir() / OPENROUTER_MODELS_CACHE
    if not catalog_path.is_file():
        for val, desc in [
            ("anthropic/claude-sonnet-5.5", "OpenRouter model"),
            ("meta-llama/llama-3.3-70b-instruct", "OpenRouter model"),
        ]:
            if val.lower() not in seen:
                seen.add(val.lower())
                results.append((val, desc))
        return results

    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return results

    entries = None
    if isinstance(raw, dict):
        entries = raw.get("data") or raw.get("models")
    elif isinstance(raw, list):
        entries = raw

    if not isinstance(entries, list):
        return results

    for entry in entries:
        meta = entry if isinstance(entry, dict) else None
        if isinstance(entry, dict):
            val = str(entry.get("id") or entry.get("name") or entry.get("model") or "").strip()
        elif isinstance(entry, str):
            val = entry.strip()
        else:
            continue

        if not val or is_excluded_openrouter_model(val, metadata=meta) or val.lower() in seen:
            continue
        seen.add(val.lower())
        if _is_free_model(val):
            desc = "[Free] OpenRouter model"
        else:
            desc = "OpenRouter model"
        results.append((val, desc))

    return results


def load_openrouter_zdr_models() -> list[tuple[str, str]]:
    """Return pinned ZDR models followed by models from openrouter_zdr_models.json."""
    results: list[tuple[str, str]] = list(RECOMMENDED_OPENROUTER_ZDR_MODELS)
    seen: set[str] = {m[0].lower() for m in results}

    completions_dir = get_completions_dir()
    catalog_path = completions_dir / OPENROUTER_ZDR_MODELS_CACHE
    if not catalog_path.is_file():
        legacy_path = completions_dir / OPENROUTER_LEGACY_ZDR_MODELS_CACHE
        if legacy_path.is_file():
            catalog_path = legacy_path

    if not catalog_path.is_file():
        return results

    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return results

    entries = None
    if isinstance(raw, dict):
        entries = raw.get("data") or raw.get("models")
    elif isinstance(raw, list):
        entries = raw

    if not isinstance(entries, list):
        return results

    for entry in entries:
        meta = entry if isinstance(entry, dict) else None
        if isinstance(entry, dict):
            val = str(
                entry.get("model_id")
                or entry.get("model")
                or entry.get("id")
                or entry.get("slug")
                or ""
            ).strip()
        elif isinstance(entry, str):
            val = entry.strip()
        else:
            continue

        if "|" in val:
            val = val.split("|")[-1].strip()

        if (
            not val
            or _is_free_model(val)
            or is_excluded_openrouter_model(val, metadata=meta)
            or val.lower() in seen
        ):
            continue
        seen.add(val.lower())
        results.append((val, "[ZDR] Zero Data Retention OpenRouter model"))

    return results


def _parse_ollama_models(raw: Any) -> list[str]:
    entries: list[Any] = []
    if isinstance(raw, dict):
        if "data" in raw and isinstance(raw["data"], list):
            entries = raw["data"]
        elif "models" in raw and isinstance(raw["models"], list):
            entries = raw["models"]
    elif isinstance(raw, list):
        entries = raw

    result: list[str] = []
    for item in entries:
        if isinstance(item, str):
            val = item.strip()
        elif isinstance(item, dict):
            val = str(item.get("id") or item.get("name") or item.get("model") or "").strip()
        else:
            continue
        if val and val not in result:
            result.append(val)
    return result


_OLLAMA_EXCLUDED_SUBSTRINGS: tuple[str, ...] = (
    "embed",
    "rerank",
    "bge-",
    "gte-",
    "e5-",
    "all-minilm",
    "paraphrase-",
    "-tts",
    "-stt",
    "-asr",
    "whisper",
    "transcribe",
)


def is_excluded_ollama_model(model_id: str) -> bool:
    """Return True if an Ollama model ID is an embedding, reranker, or audio/TTS/ASR model."""
    lower = model_id.strip().lower()
    if not lower:
        return True
    return any(sub in lower for sub in _OLLAMA_EXCLUDED_SUBSTRINGS)


def load_ollama_local_models() -> list[str]:
    """Load local Ollama models from ollama_local_models.json."""
    catalog_path = get_completions_dir() / OLLAMA_LOCAL_MODELS_CACHE
    if not catalog_path.is_file():
        return []
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
        return [m for m in _parse_ollama_models(raw) if not is_excluded_ollama_model(m)]
    except Exception:
        return []


def load_ollama_cloud_models() -> list[str]:
    """Load normalized Ollama Cloud models from ollama_cloud_models.json."""
    catalog_path = get_completions_dir() / OLLAMA_CLOUD_MODELS_CACHE
    if not catalog_path.is_file():
        return []
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
        models = _parse_ollama_models(raw)
        return [to_ollama_cloud_tag(m) for m in models if m and not is_excluded_ollama_model(m)]
    except Exception:
        return []


def _is_mocked(obj: Any, original_prefix: str) -> bool:
    import unittest.mock

    if isinstance(obj, unittest.mock.Mock) or hasattr(obj, "mock_calls"):
        return True
    mod = getattr(obj, "__module__", original_prefix)
    return not mod.startswith(original_prefix)


def _quick_check_ollama_local(base_url: str) -> None:
    """Fast 0.3s live check to localhost:11434/v1/models to update ollama_local_models.json."""
    import urllib.request

    if "PYTEST_CURRENT_TEST" in os.environ and not _is_mocked(
        urllib.request.urlopen, "urllib.request"
    ):
        return

    url = f"{base_url.rstrip('/')}/v1/models"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "erboard-cli"})
        with urllib.request.urlopen(req, timeout=0.3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [m for m in _parse_ollama_models(data) if not is_excluded_ollama_model(m)]
            cache_file = get_completions_dir() / OLLAMA_LOCAL_MODELS_CACHE
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"models": models}, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_ollama_models_grouped() -> list[tuple[str, str]]:
    """Return sequential Group 1 (Local) then Group 2 (Ollama Cloud) model tuples."""
    # Group 1: Local Ollama Models
    group1: list[tuple[str, str]] = list(RECOMMENDED_OLLAMA_LOCAL_MODELS)
    seen_local: set[str] = {m[0].lower() for m in group1}

    local_models = load_ollama_local_models()
    for m in local_models:
        if is_excluded_ollama_model(m):
            continue
        lower = m.lower()
        if lower.endswith("-cloud") or lower.endswith(":cloud"):
            continue
        if lower not in seen_local:
            seen_local.add(lower)
            group1.append((m, "[Local] Installed in local Ollama daemon"))

    # Group 2: Ollama Cloud Models
    group2: list[tuple[str, str]] = list(RECOMMENDED_OLLAMA_CLOUD_MODELS)
    seen_cloud: set[str] = {m[0].lower() for m in group2}

    for m in local_models:
        if is_excluded_ollama_model(m):
            continue
        lower = m.lower()
        if lower.endswith("-cloud") or lower.endswith(":cloud"):
            norm = to_ollama_cloud_tag(m)
            if norm.lower() not in seen_cloud:
                seen_cloud.add(norm.lower())
                group2.append((norm, "[Ollama Cloud] Remote cloud model (via ollama signin)"))

    cloud_models = load_ollama_cloud_models()
    for m in cloud_models:
        if is_excluded_ollama_model(m):
            continue
        norm = to_ollama_cloud_tag(m)
        if norm.lower() not in seen_cloud:
            seen_cloud.add(norm.lower())
            group2.append((norm, "[Ollama Cloud] Remote cloud model (via ollama signin)"))

    return group1 + group2


def refresh_gemini_catalog(api_key: str | None = None) -> tuple[int, str]:
    """Fetch and cache Gemini models into gemini_models.json."""
    if api_key is None:
        from erboard.llm.settings import load_layered_env

        load_layered_env()
        api_key = os.getenv("ERB_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")

    if not api_key:
        return 0, "Gemini live fetch skipped because ERB_GEMINI_API_KEY is not set"

    base_url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
    headers = {"x-goog-api-key": api_key, "User-Agent": "erboard-cli"}
    import urllib.parse
    import urllib.request

    is_pytest = "PYTEST_CURRENT_TEST" in os.environ
    if not is_pytest or _is_mocked(_fetch_gemini_deprecated_models, __name__):
        extra_deprecated = _fetch_gemini_deprecated_models()
    else:
        extra_deprecated = set()

    models_raw: list[Any] = []
    page_token: str | None = None
    seen_tokens: set[str] = set()
    for _ in range(5):
        url = base_url
        if page_token:
            url = f"{base_url}&pageToken={urllib.parse.quote(page_token, safe='')}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        page_models = raw.get("models", [])
        if isinstance(page_models, list):
            models_raw.extend(page_models)
        next_token = raw.get("nextPageToken")
        if not next_token or not isinstance(next_token, str) or next_token in seen_tokens:
            break
        seen_tokens.add(next_token)
        page_token = next_token

    filtered_models: list[str] = []
    seen_models: set[str] = set()
    for m in models_raw:
        desc = ""
        if isinstance(m, dict):
            name = str(m.get("name", "")).strip()
            desc = str(m.get("description", "") or "")
            methods = m.get("supportedGenerationMethods", [])
            if methods and "generateContent" not in methods:
                continue
            clean_name = name.removeprefix("models/").strip()
        elif isinstance(m, str):
            clean_name = m.removeprefix("models/").strip()
        else:
            continue

        if not clean_name or is_deprecated_or_non_review_gemini_model(
            clean_name, description=desc, extra_deprecated=extra_deprecated
        ):
            continue
        if clean_name.lower() not in seen_models:
            seen_models.add(clean_name.lower())
            filtered_models.append(clean_name)

    cache_path = get_completions_dir() / GEMINI_MODELS_CACHE
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"models": filtered_models}, indent=2), encoding="utf-8")
    return len(filtered_models), f"Successfully cached {len(filtered_models)} Gemini models"


def refresh_vertex_catalog() -> tuple[int, str]:
    """Fetch or fallback and cache Vertex AI models into vertex_models.json."""
    token = None
    adc_project: str | None = None
    import urllib.request

    is_pytest = "PYTEST_CURRENT_TEST" in os.environ
    is_subp_mocked = _is_mocked(subprocess.run, "subprocess")
    is_urlopen_mocked = _is_mocked(urllib.request.urlopen, "urllib.request")

    if not is_pytest or is_subp_mocked or is_urlopen_mocked:
        try:
            res = subprocess.run(
                ["gcloud", "auth", "print-access-token"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5.0,
            )
            stdout = (res.stdout or "").strip()
            if res.returncode == 0 and stdout:
                token = stdout
        except Exception:
            token = None

        if not token and (
            not is_pytest
            or (
                "google.auth" in sys.modules
                and _is_mocked(getattr(sys.modules["google.auth"], "default", None), "google.auth")
            )
        ):
            try:
                import google.auth
                import google.auth.transport.requests

                creds, default_project = google.auth.default()
                request = google.auth.transport.requests.Request()
                creds.refresh(request)
                token = creds.token
                adc_project = getattr(creds, "quota_project_id", None) or default_project
            except Exception:
                token = None

    filtered_models: list[str] = []

    quota_project = (
        os.getenv("ERB_VERTEX_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT") or adc_project or ""
    ).strip()

    if token:
        try:
            location = (os.getenv("ERB_VERTEX_LOCATION") or "global").strip().lower()
            host = (
                "aiplatform.googleapis.com"
                if not location or location == "global"
                else f"{location}-aiplatform.googleapis.com"
            )
            url = f"https://{host}/v1beta1/publishers/google/models?pageSize=200"
            headers = {"Authorization": f"Bearer {token}", "User-Agent": "erboard-cli"}

            if quota_project:
                headers["x-goog-user-project"] = quota_project

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            raw_models = raw.get("publisherModels") or raw.get("models") or []
            for m in raw_models:
                if isinstance(m, dict):
                    name = str(m.get("name", ""))
                    desc = str(m.get("description", "") or "")
                else:
                    name = str(m)
                    desc = ""
                clean = (
                    name.removeprefix("publishers/google/models/").removeprefix("models/").strip()
                )
                if (
                    clean
                    and not is_deprecated_or_non_review_gemini_model(clean, description=desc)
                    and clean not in filtered_models
                ):
                    filtered_models.append(clean)
        except Exception:
            filtered_models = []

    used_fallback = False
    if not filtered_models:
        used_fallback = True
        filtered_models = list(VERTEX_FALLBACK_MODELS)

    cache_path = get_completions_dir() / VERTEX_MODELS_CACHE
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"models": filtered_models}, indent=2), encoding="utf-8")

    if used_fallback and not quota_project:
        return (
            len(filtered_models),
            f"Cached {len(filtered_models)} Vertex AI fallback models "
            "(ERB_VERTEX_PROJECT is not set).",
        )
    return len(filtered_models), f"Successfully cached {len(filtered_models)} Vertex AI models"


_OPENROUTER_CACHE_FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "context_length",
    "architecture",
    "supported_parameters",
)


def refresh_openrouter_catalog() -> tuple[int, str]:
    """Fetch, filter, and cache OpenRouter text models into openrouter_models.json."""
    url = "https://openrouter.ai/api/v1/models"
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "erboard-cli"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    entries = raw.get("data", []) if isinstance(raw, dict) else raw
    filtered_entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict):
                mid = str(entry.get("id") or entry.get("name") or entry.get("model") or "").strip()
                meta: dict[str, Any] | None = entry
            elif isinstance(entry, str):
                mid = entry.strip()
                meta = None
            else:
                continue

            if not mid or is_excluded_openrouter_model(mid, metadata=meta):
                continue
            key = mid.lower()
            if key in seen_ids:
                continue
            seen_ids.add(key)

            if isinstance(entry, dict):
                lean_entry: dict[str, Any] = {
                    k: entry[k] for k in _OPENROUTER_CACHE_FIELDS if k in entry
                }
                lean_entry["id"] = mid
            else:
                lean_entry = {"id": mid}
            filtered_entries.append(lean_entry)

    cache_path = get_completions_dir() / OPENROUTER_MODELS_CACHE
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps({"data": filtered_entries}, indent=2),
        encoding="utf-8",
    )
    count = len(filtered_entries)
    return count, f"Successfully cached {count} OpenRouter models"


def _load_known_openrouter_text_ids() -> set[str]:
    """Load valid text-review OpenRouter model IDs (lowercased) from openrouter_models.json."""
    catalog_path = get_completions_dir() / OPENROUTER_MODELS_CACHE
    if not catalog_path.is_file():
        return set()
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return set()

    entries = None
    if isinstance(raw, dict):
        entries = raw.get("data") or raw.get("models")
    elif isinstance(raw, list):
        entries = raw
    if not isinstance(entries, list):
        return set()

    known: set[str] = set()
    for entry in entries:
        meta = entry if isinstance(entry, dict) else None
        if isinstance(entry, dict):
            mid = str(entry.get("id") or entry.get("name") or entry.get("model") or "").strip()
        elif isinstance(entry, str):
            mid = entry.strip()
        else:
            continue
        if mid and not is_excluded_openrouter_model(mid, metadata=meta):
            known.add(mid.lower())
    return known


def refresh_openrouter_zdr_catalog() -> tuple[int, str]:
    """Fetch, filter, and deduplicate OpenRouter ZDR endpoints into openrouter_zdr_models.json."""
    url = "https://openrouter.ai/api/v1/endpoints/zdr"
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "erboard-cli"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    known_text_models = _load_known_openrouter_text_ids()
    entries = None
    if isinstance(raw, dict):
        entries = raw.get("data") or raw.get("models")
    elif isinstance(raw, list):
        entries = raw

    unique_zdr_ids: list[str] = []
    seen_ids: set[str] = set()
    if isinstance(entries, list):
        for entry in entries:
            meta = entry if isinstance(entry, dict) else None
            if isinstance(entry, dict):
                mid = str(
                    entry.get("model_id")
                    or entry.get("model")
                    or entry.get("id")
                    or entry.get("slug")
                    or ""
                ).strip()
            elif isinstance(entry, str):
                mid = entry.strip()
            else:
                continue

            if "|" in mid:
                mid = mid.split("|")[-1].strip()
            if not mid or _is_free_model(mid) or is_excluded_openrouter_model(mid, metadata=meta):
                continue
            key = mid.lower()
            if known_text_models and key not in known_text_models:
                continue
            if key in seen_ids:
                continue
            seen_ids.add(key)
            unique_zdr_ids.append(mid)

    cache_path = get_completions_dir() / OPENROUTER_ZDR_MODELS_CACHE
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps({"data": [{"id": mid} for mid in unique_zdr_ids]}, indent=2),
        encoding="utf-8",
    )
    count = len(unique_zdr_ids)
    return count, f"Successfully cached {count} OpenRouter ZDR models"


def refresh_ollama_local_catalog(base_url: str | None = None) -> tuple[int, str]:
    """Fetch and cache local Ollama daemon models into ollama_local_models.json."""
    if base_url is None:
        from erboard.llm.settings import load_layered_env

        load_layered_env()
        base_url = os.getenv("ERB_OLLAMA_BASE_URL", "http://localhost:11434")

    url = f"{base_url.rstrip('/')}/v1/models"
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "erboard-cli"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        models = [m for m in _parse_ollama_models(raw) if not is_excluded_ollama_model(m)]
    except Exception as e:
        models = []
        cache_path = get_completions_dir() / OLLAMA_LOCAL_MODELS_CACHE
        if cache_path.is_file():
            try:
                models = [
                    m
                    for m in _parse_ollama_models(
                        json.loads(cache_path.read_text(encoding="utf-8"))
                    )
                    if not is_excluded_ollama_model(m)
                ]
            except Exception:
                pass
        non_cloud_count = sum(
            1 for m in models if not (m.lower().endswith("-cloud") or m.lower().endswith(":cloud"))
        )
        return non_cloud_count, f"Local Ollama daemon unreachable at {base_url}: {e}"

    cache_path = get_completions_dir() / OLLAMA_LOCAL_MODELS_CACHE
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"models": models}, indent=2), encoding="utf-8")
    non_cloud_count = sum(
        1 for m in models if not (m.lower().endswith("-cloud") or m.lower().endswith(":cloud"))
    )
    return non_cloud_count, f"Successfully cached {non_cloud_count} local Ollama models"


def refresh_ollama_cloud_catalog() -> tuple[int, str]:
    """Fetch and cache normalized Ollama Cloud models into ollama_cloud_models.json."""
    url = "https://ollama.com/api/tags"
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "erboard-cli"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    models_raw = _parse_ollama_models(raw)
    normalized: list[str] = []
    for m in models_raw:
        if is_excluded_ollama_model(m):
            continue
        tag = to_ollama_cloud_tag(m)
        if tag and not is_excluded_ollama_model(tag) and tag not in normalized:
            normalized.append(tag)

    cache_path = get_completions_dir() / OLLAMA_CLOUD_MODELS_CACHE
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"models": normalized}, indent=2), encoding="utf-8")
    return len(normalized), f"Successfully cached {len(normalized)} Ollama Cloud models"


def refresh_model_catalogs(
    *,
    gemini: bool = False,
    vertex_ai: bool = False,
    openrouter: bool = False,
    zdr: bool = False,
    ollama: bool = False,
    target_repo: Path | str | None = None,
) -> dict[str, int]:
    """Refresh cached model catalogs in ~/.erboard/completions/."""
    from erboard.llm.settings import load_layered_env

    load_layered_env(target_repo)

    all_providers = not (gemini or vertex_ai or openrouter or ollama)
    results: dict[str, int] = {}

    is_pytest = "PYTEST_CURRENT_TEST" in os.environ
    import urllib.request

    is_mocked = _is_mocked(urllib.request.urlopen, "urllib.request")

    if all_providers or gemini:
        if is_pytest and not is_mocked:
            pass
        else:
            try:
                cnt, _ = refresh_gemini_catalog()
                results["gemini"] = cnt
            except Exception:
                results["gemini"] = 0

    if all_providers or vertex_ai:
        if is_pytest and not is_mocked:
            cache_path = get_completions_dir() / VERTEX_MODELS_CACHE
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps({"models": VERTEX_FALLBACK_MODELS}, indent=2),
                encoding="utf-8",
            )
            results["vertex-ai"] = len(VERTEX_FALLBACK_MODELS)
        else:
            try:
                cnt, _ = refresh_vertex_catalog()
                results["vertex-ai"] = cnt
            except Exception:
                results["vertex-ai"] = 0

    if all_providers or gemini or vertex_ai:
        if not is_pytest or is_mocked:
            try:
                refresh_gemini_thinking_levels_catalog()
            except Exception:
                pass

    if all_providers or openrouter:
        if is_pytest and not is_mocked:
            pass
        else:
            try:
                cnt, _ = refresh_openrouter_catalog()
                results["openrouter"] = cnt
            except Exception:
                results["openrouter"] = 0
            try:
                cnt, _ = refresh_openrouter_zdr_catalog()
                results["openrouter_zdr"] = cnt
            except Exception:
                results["openrouter_zdr"] = 0
    elif zdr:
        if is_pytest and not is_mocked:
            pass
        else:
            try:
                cnt, _ = refresh_openrouter_zdr_catalog()
                results["openrouter_zdr"] = cnt
            except Exception:
                results["openrouter_zdr"] = 0

    if all_providers or ollama:
        if is_pytest and not is_mocked:
            pass
        else:
            try:
                cnt, _ = refresh_ollama_local_catalog()
                results["ollama_local"] = cnt
            except Exception:
                results["ollama_local"] = 0
            try:
                cnt, _ = refresh_ollama_cloud_catalog()
                results["ollama_cloud"] = cnt
            except Exception:
                results["ollama_cloud"] = 0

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
        base_url = os.getenv("ERB_OLLAMA_BASE_URL", "http://localhost:11434")
        _quick_check_ollama_local(base_url)
        return load_ollama_models_grouped()
    if is_openrouter:
        if is_zdr:
            return load_openrouter_zdr_models()
        return load_openrouter_models()
    if is_vertex:
        return load_vertex_models()
    if is_gemini:
        return load_gemini_models()
    if is_zdr:
        return load_openrouter_zdr_models()
    return load_gemini_models()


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

    # 2. Saved projects in ~/.erboard/reports/
    try:
        from erboard.reporting.html_dashboard import list_available_projects

        for proj in list_available_projects():
            p_name = proj.get("project_name") or proj.get("dir_name") or ""
            if p_name and p_name not in seen and p_name.lower().startswith(inc_lower):
                results.append((p_name, "Saved project report in ~/.erboard/reports/"))
                seen.add(p_name)
    except Exception:
        pass

    # 3. All target
    if "all".startswith(inc_lower) and "all" not in seen:
        results.append(("all", "Target all saved projects (use with --refresh-ui)"))
        seen.add("all")

    return results


def complete_logs_target(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete logs target: '.' cwd, discovered project log folders, or '_global'."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx

    inc_lower = incomplete.lower()
    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    if ".".startswith(inc_lower):
        results.append((".", "Current working directory repository"))
        seen.add(".")

    if "PYTEST_CURRENT_TEST" in os.environ and "ERB_HOME" not in os.environ:
        return results

    try:
        from erboard.logging import get_logs_root

        logs_root = get_logs_root()
        if logs_root.is_dir():
            entries = sorted(logs_root.iterdir(), key=lambda p: p.name)
            for subdir in entries:
                if not subdir.is_dir() or subdir.is_symlink() or subdir.name == "_live":
                    continue
                name = subdir.name
                if name in seen or not name.lower().startswith(inc_lower):
                    continue
                desc = (
                    "Global session logs in ~/.erboard/logs/"
                    if name == "_global"
                    else "Saved project logs in ~/.erboard/logs/"
                )
                results.append((name, desc))
                seen.add(name)
    except OSError:
        pass
    except Exception:
        pass

    return results


def complete_log_level(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete log severity filter levels."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()
    return [(val, desc) for val, desc in LOG_LEVEL_SPECS if val.lower().startswith(inc_lower)]


def complete_log_agent(
    ctx: Any = None,
    incomplete: str = "",
) -> list[tuple[str, str]]:
    """Complete agent names for filtering diagnostic logs."""
    if isinstance(ctx, str) and not incomplete:
        incomplete = ctx
    inc_lower = incomplete.lower()
    all_agents: list[tuple[str, str]] = [
        ("repository-analyst", "Foundation repository analysis agent"),
        *SPECIALIST_AGENT_SPECS,
        ("review-synthesis", "Cross-agent synthesis and deduplication agent"),
    ]
    return [(val, desc) for val, desc in all_agents if val.lower().startswith(inc_lower)]


# ---------------------------------------------------------------------------
# CLI Fast Completion Resolver
# ---------------------------------------------------------------------------

_VALUE_TAKING_OPTIONS: frozenset[str] = frozenset(
    {
        "--profile",
        "--skip",
        "--fail-on",
        "--format",
        "--output-format",
        "--output",
        "-o",
        "--model",
        "-m",
        "--thinking-level",
        "--provider",
        "-p",
        "--api-key",
        "-k",
        "--vertex-project",
        "--vertex-location",
        "--agent-config",
        "--host",
        "--port",
        "--copy",
        "--level",
        "--agent",
    }
)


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

    # If cursor index is 1 (or 0 if user just typing erboard), complete subcommands
    if cword <= 1:
        return [(val, desc) for val, desc in SUBCOMMAND_SPECS if val.lower().startswith(inc)]

    # Locate subcommand (first non-option argument after 'erboard')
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
    if prev_word == "--thinking-level":
        selected_model: str | None = None
        for i in range(1, cword - 1):
            word = clean_words[i]
            if word in ("--model", "-m") and i + 1 < len(clean_words):
                candidate = clean_words[i + 1].strip()
                if candidate and not candidate.startswith("-"):
                    selected_model = candidate
            elif word.startswith("--model="):
                candidate = word.split("=", 1)[1].strip()
                if candidate:
                    selected_model = candidate
        return complete_thinking_level(incomplete=incomplete, model=selected_model)
    if prev_word == "--level":
        return complete_log_level(incomplete=incomplete)
    if prev_word == "--agent":
        return complete_log_agent(incomplete=incomplete)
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
        "--copy",
    ):
        return []

    if subcmd == "logs":
        if incomplete.startswith("-"):
            return [(v, d) for v, d in LOGS_OPTION_SPECS if v.startswith(incomplete)]
        results: list[tuple[str, str]] = []
        if not _has_positional_target(clean_words, subcmd_idx + 1, cword):
            results.extend(complete_logs_target(incomplete=incomplete))
        for v, d in LOGS_OPTION_SPECS:
            if v.startswith(incomplete):
                results.append((v, d))
        return results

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

    # Doctor command completions
    if subcmd == "doctor":
        return [(v, d) for v, d in DOCTOR_OPTION_SPECS if v.startswith(incomplete)]

    # Models command completions
    if subcmd == "models":
        return [(v, d) for v, d in MODELS_OPTION_SPECS if v.startswith(incomplete)]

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
                ("powershell", "PowerShell 5.1 and PowerShell 7+ (pwsh) completion script"),
            ]
            return [(v, d) for v, d in shells if v.startswith(inc)]
        return []

    return []


def run_cli_completion(args: list[str]) -> int:
    """Internal fast entrypoint for `erboard _complete --cword <N> -- <words...>`."""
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
# Shell Script Generators (Zsh, Bash, Fish, PowerShell)
# ---------------------------------------------------------------------------


def generate_zsh_completion() -> str:
    """Generate Zsh completion script with Royal Blue theme and Space trigger."""
    return """#compdef erboard
# ==============================================================================
#  ERBOARD Zsh Autocompletion Script
#  Theme: Royal Blue (#2563eb / 48;5;25) selection highlight
#  Order: Strict relevance ordering via compadd -V (unsorted)
#  Trigger: <Tab> and <Space> on 'erboard' commands
# ==============================================================================

zmodload zsh/complist 2>/dev/null || true
zstyle ':completion:*:*:erboard:*' menu yes select
zstyle ':completion:*:*:erboard:*' group-name ''
zstyle ':completion:*:*:erboard:*:default' list-colors \
  '=(#b)([a-zA-Z0-9_.,/-]#)( *-- *)=0=1;38;5;39=38;5;245' \
  'ma=48;5;25;38;5;255;1'

_erboard() {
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
  done < <(erboard _complete --cword "$cword" -- "${words[@]}" 2>/dev/null)

  if [[ ${#raw_values[@]} -gt 0 ]]; then
    compadd -Q -S '' -V erboard_suggestions -d display_descriptions -a raw_values
  fi
}

compdef _erboard erboard 2>/dev/null || true

_erboard_in_unclosed_quote() {
  local text="$1"
  local len=${#text}
  local i=0 ch quote="" escaped=0
  while (( i < len )); do
    ch="${text:$i:1}"
    if (( escaped )); then
      escaped=0
    elif [[ "$quote" == "'" ]]; then
      [[ "$ch" == "'" ]] && quote=""
    elif [[ "$quote" == '"' ]]; then
      if [[ "$ch" == "\\\\" ]]; then
        escaped=1
      elif [[ "$ch" == '"' ]]; then
        quote=""
      fi
    else
      if [[ "$ch" == "\\\\" ]]; then
        escaped=1
      elif [[ "$ch" == "'" || "$ch" == '"' ]]; then
        quote="$ch"
      fi
    fi
    i=$((i + 1))
  done
  [[ -n "$quote" ]]
}

_erboard_magic_space() {
  local is_erboard=0
  if [[ "$LBUFFER" =~ ^[[:space:]]*erboard($|[[:space:]]) ]]; then
    is_erboard=1
  fi

  if (( is_erboard )) && ! _erboard_in_unclosed_quote "$LBUFFER"; then
    if [[ "$LBUFFER" =~ ^[[:space:]]*erboard([[:space:]]+.*)?[[:space:]]$ ]]; then
      zle expand-or-complete
      return
    fi
  fi

  zle self-insert

  if (( is_erboard )) && ! _erboard_in_unclosed_quote "$LBUFFER"; then
    local flag_pat="^[[:space:]]*erboard[[:space:]]+(--profile|--skip|--fail-on|"
    flag_pat+="--format|--output-format|--provider|--model|--thinking-level|--vertex-location|"
    flag_pat+="--level|--agent|"
    flag_pat+="dashboard|reports|logs|setup|configure|doctor|models|completion)[[:space:]]+$"
    if [[ "$LBUFFER" =~ ^[[:space:]]*erboard[[:space:]]+$ ]] || \
       [[ "$LBUFFER" =~ $flag_pat ]] || \
       [[ "$LBUFFER" =~ ^[[:space:]]*erboard[[:space:]]+.*[[:space:]]+$ ]]; then
      zle expand-or-complete
    fi
  fi
}
zle -N _erboard_magic_space
bindkey " " _erboard_magic_space
"""


def generate_bash_completion() -> str:
    """Generate Bash completion script with Royal Blue interactive menu and Space trigger."""
    return """# ==============================================================================
#  ERBOARD Bash Autocompletion Script
#  Theme: Royal Blue (#2563eb / 48;5;25) selection highlight
#  Order: Strict relevance ordering (never sorted alphabetically)
#  Trigger: <Tab> and <Space> on 'erboard' commands with interactive arrow keys
# ==============================================================================

_erboard_close_menu() {
  (( menu_closed )) && return 0
  menu_closed=1
  printf '%s\\033[%dA\\r\\033[J%s%s' \\
    "$SYNC_START" "$close_up" "$SHOW_CURSOR" "$SYNC_END" >&2
}

_erboard_draw_menu() {
  local is_redraw="$1"
  local sel_idx="$2"
  local scroll_off="$3"
  local end_idx=$(( scroll_off + visible_count ))
  local above=$scroll_off
  local below=$(( n - scroll_off - visible_count ))

  local top_border bottom_border
  if (( above > 0 )); then
    local top_label=" ▲ ${above} more "
    local top_label_len=${#top_label}
    if (( inner_width >= top_label_len + 2 )); then
      local left_len=3
      (( inner_width < top_label_len + 4 )) && left_len=1
      local right_len=$(( inner_width - left_len - top_label_len ))
      local left_d right_d
      printf -v left_d '%*s' "$left_len" ''
      left_d="${left_d// /─}"
      printf -v right_d '%*s' "$right_len" ''
      right_d="${right_d// /─}"
      top_border="┌${left_d}${top_label}${right_d}┐"
    else
      top_border="┌${dashes}┐"
    fi
  else
    top_border="┌${dashes}┐"
  fi

  if (( below > 0 )); then
    local bot_label=" ▼ ${below} more "
    local bot_label_len=${#bot_label}
    if (( inner_width >= bot_label_len + 2 )); then
      local left_len=3
      (( inner_width < bot_label_len + 4 )) && left_len=1
      local right_len=$(( inner_width - left_len - bot_label_len ))
      local left_d right_d
      printf -v left_d '%*s' "$left_len" ''
      left_d="${left_d// /─}"
      printf -v right_d '%*s' "$right_len" ''
      right_d="${right_d// /─}"
      bottom_border="└${left_d}${bot_label}${right_d}┘"
    else
      bottom_border="└${dashes}┘"
    fi
  else
    bottom_border="└${dashes}┘"
  fi

  local frame="" move_up=""
  if (( is_redraw )); then
    frame+="${SYNC_START}"
    printf -v move_up '\\033[%dA\\r' "$redraw_up"
    frame+="${move_up}"
  else
    frame+="${HIDE_CURSOR}${SYNC_START}"$'\\n'
  fi

  frame+="${top_border}${CLR_EOL}"$'\\n'

  local i
  for (( i = scroll_off; i < end_idx; i++ )); do
    if (( desc_width > 0 )); then
      if [[ $i -eq $sel_idx ]]; then
        frame+="│ ${BLUE_BG}▸ ${cmd_pads[$i]}${RESET} "
        frame+="${SLATE}${desc_pads[$i]}${RESET} │${CLR_EOL}"$'\\n'
      else
        frame+="│   ${BRIGHT_BLUE}${cmd_pads[$i]}${RESET} "
        frame+="${SLATE}${desc_pads[$i]}${RESET} │${CLR_EOL}"$'\\n'
      fi
    else
      if [[ $i -eq $sel_idx ]]; then
        frame+="│ ${BLUE_BG}▸ ${cmd_pads[$i]}${RESET} │${CLR_EOL}"$'\\n'
      else
        frame+="│   ${BRIGHT_BLUE}${cmd_pads[$i]}${RESET} │${CLR_EOL}"$'\\n'
      fi
    fi
  done

  frame+="${bottom_border}${CLR_EOL}"$'\\n'

  local cur_val="${vals[$sel_idx]}"
  local footer_plain=""
  if (( n > visible_count )); then
    printf -v footer_plain \\
      "(Press <Tab> to insert '%s', or use ↑/↓ arrows to select) [%d/%d]" \\
      "$cur_val" "$((sel_idx + 1))" "$n"
  else
    printf -v footer_plain \\
      "(Press <Tab> to insert '%s', or use ↑/↓ arrows to select)" "$cur_val"
  fi
  if (( ${#footer_plain} > max_total_width )); then
    footer_plain="${footer_plain:0:$max_total_width}"
  fi
  frame+=$'\\r'"${SLATE}${footer_plain}${RESET}${CLR_EOL}${SYNC_END}"

  printf '%s' "$frame" >&2
}

_erboard_interactive_menu() {
  local -a items=("$@")
  local n=${#items[@]}
  [[ $n -eq 0 ]] && return 0

  local term_rows="" term_cols="" stty_out=""
  if stty_out=$(stty size < /dev/tty 2>/dev/null); then
    read -r term_rows term_cols <<< "$stty_out"
  fi
  if [[ ! "$term_rows" =~ ^[0-9]+$ || "$term_rows" -le 0 ]]; then
    term_rows="${LINES:-$(tput lines 2>/dev/null || echo 24)}"
  fi
  if [[ ! "$term_cols" =~ ^[0-9]+$ || "$term_cols" -le 0 ]]; then
    term_cols="${COLUMNS:-$(tput cols 2>/dev/null || echo 120)}"
  fi
  [[ ! "$term_rows" =~ ^[0-9]+$ || "$term_rows" -lt 5 ]] && term_rows=24
  [[ ! "$term_cols" =~ ^[0-9]+$ || "$term_cols" -lt 20 ]] && term_cols=120

  local max_total_width=$(( term_cols - 1 ))
  local max_cmd_len=16
  local max_desc_len=0
  local -a vals=() descs=()
  local entry v d
  for entry in "${items[@]}"; do
    v="${entry%%$'\\t'*}"
    d="${entry#*$'\\t'}"
    [[ "$entry" != *$'\\t'* ]] && d=""
    vals+=("$v")
    descs+=("$d")
    (( ${#v} > max_cmd_len )) && max_cmd_len=${#v}
    (( ${#d} > max_desc_len )) && max_desc_len=${#d}
  done

  local avail_desc=$(( term_cols - max_cmd_len - 8 ))
  if (( avail_desc < 10 )); then
    local max_cmd_allowed=$(( max_total_width - 17 ))
    (( max_cmd_allowed < 8 )) && max_cmd_allowed=8
    (( max_cmd_len > max_cmd_allowed )) && max_cmd_len=$max_cmd_allowed
    avail_desc=$(( term_cols - max_cmd_len - 8 ))
    (( avail_desc < 0 )) && avail_desc=0
  fi

  local desc_width=$max_desc_len
  (( desc_width > avail_desc )) && desc_width=$avail_desc
  (( desc_width < 4 )) && desc_width=0

  local inner_width
  if (( desc_width > 0 )); then
    inner_width=$(( max_cmd_len + desc_width + 5 ))
  else
    if (( max_cmd_len + 6 > max_total_width )); then
      max_cmd_len=$(( max_total_width - 6 ))
      (( max_cmd_len < 1 )) && max_cmd_len=1
    fi
    inner_width=$(( max_cmd_len + 4 ))
  fi

  local -a cmd_pads=() desc_pads=()
  local i cmd_s desc_s
  for (( i = 0; i < n; i++ )); do
    cmd_s="${vals[$i]}"
    if (( ${#cmd_s} > max_cmd_len )); then
      if (( max_cmd_len > 3 )); then
        cmd_s="${cmd_s:0:$(( max_cmd_len - 3 ))}..."
      else
        cmd_s="${cmd_s:0:$max_cmd_len}"
      fi
    fi
    printf -v cmd_s '%-*s' "$max_cmd_len" "$cmd_s"
    cmd_pads+=("$cmd_s")

    if (( desc_width > 0 )); then
      desc_s="${descs[$i]}"
      if (( ${#desc_s} > desc_width )); then
        if (( desc_width > 3 )); then
          desc_s="${desc_s:0:$(( desc_width - 3 ))}..."
        else
          desc_s="${desc_s:0:$desc_width}"
        fi
      fi
      printf -v desc_s '%-*s' "$desc_width" "$desc_s"
      desc_pads+=("$desc_s")
    else
      desc_pads+=("")
    fi
  done

  local dashes
  printf -v dashes '%*s' "$inner_width" ''
  dashes="${dashes// /─}"

  local max_visible=$(( term_rows - 6 ))
  if (( term_rows >= 8 )); then
    (( max_visible < 3 )) && max_visible=3
  else
    (( max_visible < 1 )) && max_visible=1
  fi
  if (( term_rows >= 5 && max_visible > term_rows - 4 )); then
    max_visible=$(( term_rows - 4 ))
  fi
  local visible_count=$n
  (( n > max_visible )) && visible_count=$max_visible

  local redraw_up=$(( visible_count + 2 ))
  local close_up=$(( visible_count + 3 ))

  local BLUE_BG=$'\\033[48;5;25;38;5;255;1m'
  local BRIGHT_BLUE=$'\\033[1;38;5;39m'
  local SLATE=$'\\033[38;5;245m'
  local RESET=$'\\033[0m'
  local SYNC_START=$'\\033[?2026h'
  local SYNC_END=$'\\033[?2026l'
  local HIDE_CURSOR=$'\\033[?25l'
  local SHOW_CURSOR=$'\\033[?25h'
  local CLR_EOL=$'\\033[K'

  local selected_idx=0
  local scroll_offset=0
  local menu_closed=0
  local prev_int_trap
  prev_int_trap=$(trap -p INT)
  local int_trap_cmd='_erboard_close_menu; trap - INT; '
  int_trap_cmd+='[[ -n "$prev_int_trap" ]] && eval "$prev_int_trap"'
  trap "$int_trap_cmd" INT

  _erboard_draw_menu 0 "$selected_idx" "$scroll_offset"

  local key rest extra prev_idx prev_off max_scroll
  while true; do
    IFS= read -rsn1 key < /dev/tty || break
    if [[ "$key" == $'\\x1b' ]]; then
      read -rsn2 -t 0.05 rest < /dev/tty || rest=""
      extra=""
      if [[ "$rest" == "[5" || "$rest" == "[6" || "$rest" == "[1" || "$rest" == "[4" ]]; then
        read -rsn1 -t 0.02 extra < /dev/tty || extra=""
      fi
      prev_idx=$selected_idx
      prev_off=$scroll_offset
      if [[ "$rest" == "[B" || "$rest" == "OB" ]]; then
        selected_idx=$(( (selected_idx + 1) % n ))
      elif [[ "$rest" == "[A" || "$rest" == "OA" ]]; then
        selected_idx=$(( (selected_idx - 1 + n) % n ))
      elif [[ "$rest" == "[6" && "$extra" == "~" ]]; then
        selected_idx=$(( selected_idx + visible_count ))
        (( selected_idx >= n )) && selected_idx=$(( n - 1 ))
      elif [[ "$rest" == "[5" && "$extra" == "~" ]]; then
        selected_idx=$(( selected_idx - visible_count ))
        (( selected_idx < 0 )) && selected_idx=0
      elif [[ "$rest" == "[H" || "$rest" == "OH" ]] || \\
           [[ "$rest" == "[1" && "$extra" == "~" ]]; then
        selected_idx=0
      elif [[ "$rest" == "[F" || "$rest" == "OF" ]] || \\
           [[ "$rest" == "[4" && "$extra" == "~" ]]; then
        selected_idx=$(( n - 1 ))
      else
        break
      fi

      if (( selected_idx < scroll_offset )); then
        scroll_offset=$selected_idx
      elif (( selected_idx >= scroll_offset + visible_count )); then
        scroll_offset=$(( selected_idx - visible_count + 1 ))
      fi
      max_scroll=$(( n - visible_count ))
      (( scroll_offset > max_scroll )) && scroll_offset=$max_scroll
      (( scroll_offset < 0 )) && scroll_offset=0

      if (( selected_idx != prev_idx || scroll_offset != prev_off )); then
        _erboard_draw_menu 1 "$selected_idx" "$scroll_offset"
      fi
    elif [[ "$key" == $'\\t' || "$key" == "" || "$key" == $'\\n' || "$key" == $'\\r' ]]; then
      _erboard_close_menu
      local sel_val="${vals[$selected_idx]}"
      local line_before="${READLINE_LINE:0:$READLINE_POINT}"
      local line_after="${READLINE_LINE:$READLINE_POINT}"
      if [[ "$line_before" =~ ([^[:space:]]+)$ ]]; then
        local cur_word="${BASH_REMATCH[1]}"
        line_before="${line_before:0:$(( ${#line_before} - ${#cur_word} ))}"
      fi
      local suffix=""
      READLINE_LINE="${line_before}${sel_val}${suffix}${line_after}"
      READLINE_POINT=$(( ${#line_before} + ${#sel_val} + ${#suffix} ))
      break
    elif [[ "$key" == $'\\x7f' || "$key" == $'\\b' ]]; then
      _erboard_close_menu
      if (( READLINE_POINT > 0 )); then
        READLINE_LINE="${READLINE_LINE:0:$((READLINE_POINT - 1))}${READLINE_LINE:$READLINE_POINT}"
        READLINE_POINT=$((READLINE_POINT - 1))
      fi
      break
    else
      _erboard_close_menu
      READLINE_LINE="${READLINE_LINE:0:$READLINE_POINT}${key}${READLINE_LINE:$READLINE_POINT}"
      READLINE_POINT=$((READLINE_POINT + ${#key}))
      break
    fi
  done

  _erboard_close_menu
  trap - INT
  if [[ -n "$prev_int_trap" ]]; then
    eval "$prev_int_trap"
  fi
}

_erboard_completion() {
  local cur cword
  COMPREPLY=()
  cword=$COMP_CWORD
  cur="${COMP_WORDS[cword]}"

  local -a raw_items=()
  local -a matches=()
  while IFS= read -r line; do
    [[ -n "$line" ]] && raw_items+=("$line")
  done < <(erboard _complete --cword "$cword" -- "${COMP_WORDS[@]}" 2>/dev/null)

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

_erboard_in_unclosed_quote() {
  local text="$1"
  local len=${#text}
  local i=0 ch quote="" escaped=0
  while (( i < len )); do
    ch="${text:i:1}"
    if (( escaped )); then
      escaped=0
    elif [[ "$quote" == "'" ]]; then
      [[ "$ch" == "'" ]] && quote=""
    elif [[ "$quote" == '"' ]]; then
      if [[ "$ch" == "\\\\" ]]; then
        escaped=1
      elif [[ "$ch" == '"' ]]; then
        quote=""
      fi
    else
      if [[ "$ch" == "\\\\" ]]; then
        escaped=1
      elif [[ "$ch" == "'" || "$ch" == '"' ]]; then
        quote="$ch"
      fi
    fi
    i=$((i + 1))
  done
  [[ -n "$quote" ]]
}

_erboard_magic_space() {
  local line_before="${READLINE_LINE:0:$READLINE_POINT}"
  if [[ ! "$line_before" =~ ^[[:space:]]*erboard($|[[:space:]]) ]] || \\
     _erboard_in_unclosed_quote "$line_before"; then
    READLINE_LINE="${line_before} ${READLINE_LINE:$READLINE_POINT}"
    READLINE_POINT=$((READLINE_POINT + 1))
    return 0
  fi

  if [[ "$line_before" != *" " ]]; then
    READLINE_LINE="${line_before} ${READLINE_LINE:$READLINE_POINT}"
    READLINE_POINT=$((READLINE_POINT + 1))
    line_before="${READLINE_LINE:0:$READLINE_POINT}"
  fi

  local -a comp_words=()
  local word="" in_word=0 quote="" escaped=0 ch
  local len=${#line_before}
  local i=0
  while (( i < len )); do
    ch="${line_before:i:1}"
    if (( escaped )); then
      word+="$ch"
      in_word=1
      escaped=0
    elif [[ "$quote" == "'" ]]; then
      if [[ "$ch" == "'" ]]; then
        quote=""
      else
        word+="$ch"
      fi
      in_word=1
    elif [[ "$quote" == '"' ]]; then
      if [[ "$ch" == "\\\\" ]]; then
        escaped=1
      elif [[ "$ch" == '"' ]]; then
        quote=""
      else
        word+="$ch"
      fi
      in_word=1
    else
      if [[ "$ch" == "\\\\" ]]; then
        escaped=1
        in_word=1
      elif [[ "$ch" == "'" || "$ch" == '"' ]]; then
        quote="$ch"
        in_word=1
      elif [[ "$ch" == [[:space:]] ]]; then
        if (( in_word )); then
          comp_words+=("$word")
          word=""
          in_word=0
        fi
      else
        word+="$ch"
        in_word=1
      fi
    fi
    i=$((i + 1))
  done
  if (( in_word )); then
    comp_words+=("$word")
  fi

  local cword=${#comp_words[@]}
  local -a raw_items=()
  while IFS= read -r l; do
    [[ -n "$l" ]] && raw_items+=("$l")
  done < <(erboard _complete --cword "$cword" -- "${comp_words[@]}" 2>/dev/null)
  if [[ ${#raw_items[@]} -gt 0 && -t 2 && -r /dev/tty ]]; then
    _erboard_interactive_menu "${raw_items[@]}"
  fi
}

if [[ $- == *i* ]]; then
  bind -x '" ": _erboard_magic_space' 2>/dev/null || true
fi
complete -o nospace -o default -F _erboard_completion erboard
"""


def generate_fish_completion() -> str:
    """Generate Fish completion script with Royal Blue pager theme (-k) and Space trigger."""
    return """# ==============================================================================
#  ERBOARD Fish Autocompletion Script
#  Theme: Royal Blue (1d4ed8) pager highlight
#  Order: Strict relevance ordering (-k)
#  Trigger: <Tab> and <Space> on 'erboard' commands
# ==============================================================================

set -g fish_pager_color_selected_background --background=1d4ed8
set -g fish_pager_color_selected_completion ffffff --bold
set -g fish_pager_color_completion 38bdf8
set -g fish_pager_color_description 94a3b8

function __erboard_complete
    set -l cmd (commandline -cop)
    set -l cword (count $cmd)
    erboard _complete --cword $cword -- $cmd 2>/dev/null
end

complete -c erboard -f -k -a "(__erboard_complete)"

function _erboard_in_unclosed_quote
    set -l text "$argv[1]"
    set -l chars (string split '' -- "$text")
    set -l quote ""
    set -l escaped 0
    for ch in $chars
        if test $escaped -eq 1
            set escaped 0
        else if test "$quote" = "'"
            if test "$ch" = "'"
                set quote ""
            end
        else if test "$quote" = '"'
            if test "$ch" = '\\\\'
                set escaped 1
            else if test "$ch" = '"'
                set quote ""
            end
        else
            if test "$ch" = '\\\\'
                set escaped 1
            else if test "$ch" = "'" -o "$ch" = '"'
                set quote "$ch"
            end
        end
    end
    test -n "$quote"
end

function _erboard_magic_space
    set -l cmd_before (commandline -cp)
    if string match -qr '^\\s*erboard($|\\s)' -- "$cmd_before"
        if not _erboard_in_unclosed_quote "$cmd_before"
            if string match -qr ' $' -- "$cmd_before"
                commandline -f complete
                return
            end
        end
    end

    commandline -i ' '
    set -l cmd_after (commandline -cp)
    if string match -qr '^\\s*erboard($|\\s)' -- "$cmd_after"
        if not _erboard_in_unclosed_quote "$cmd_after"
            commandline -f complete
        end
    end
end

bind ' ' _erboard_magic_space
"""


def generate_powershell_completion() -> str:
    """Generate pure-ASCII PowerShell 5.1+ and 7+ completion script (Tab and Space)."""
    return r"""# ==============================================================================
#  ERBOARD PowerShell Autocompletion Script (PowerShell 5.1 & PowerShell 7+)
#  Order: Strict relevance ordering preserved via CompletionResult emission
#  Trigger: <Tab> / Ctrl+Space (Native completer) and <Space> (MenuComplete)
# ==============================================================================

function Test-ERBoardInUnclosedQuote {
    param([string]$Line)
    if ([string]::IsNullOrEmpty($Line)) { return $false }
    $quote = $null
    $escaped = $false
    for ($i = 0; $i -lt $Line.Length; $i++) {
        $ch = $Line[$i]
        if ($escaped) {
            $escaped = $false
        } elseif ($quote -eq "'") {
            if ($ch -eq "'") { $quote = $null }
        } elseif ($quote -eq '"') {
            if ($ch -eq '`') {
                $escaped = $true
            } elseif ($ch -eq '"') {
                $quote = $null
            }
        } else {
            if ($ch -eq '`') {
                $escaped = $true
            } elseif ($ch -eq "'" -or $ch -eq '"') {
                $quote = $ch
            }
        }
    }
    return ($null -ne $quote)
}

function Test-ERBoardSpaceTrigger {
    param([string]$Line)
    if ([string]::IsNullOrEmpty($Line)) { return $false }
    if ($Line -notmatch ' $' -or $Line -match '\s{2,}$') { return $false }
    $prefix = '^\s*(?:&\s*)?erboard(?:\.exe|\.cmd)?'
    if ($Line -notmatch ($prefix + '\s+')) { return $false }

    if ($Line -match ($prefix + '\s$')) { return $true }
    $subcmds = (
        'review|analyze|evidence|dashboard|reports|logs|setup|configure|' +
        'doctor|models|completion'
    )
    if ($Line -match ($prefix + '\s+(?:' + $subcmds + ')\s$')) { return $true }
    if ($Line -match ($prefix + '\s+completion\s+(?:install|show)\s$')) { return $true }
    $targetCmds = 'review|analyze|evidence|dashboard|reports|logs'
    if ($Line -match ($prefix + '\s+(?:' + $targetCmds + ')\s+(?!-)\S+\s$')) { return $true }
    $flags = (
        '--profile|--skip|--fail-on|--format|--output-format|--provider|-p|' +
        '--model|-m|--thinking-level|--vertex-location|--level|--agent|--gemini|--vertex-ai|' +
        '--vertex|--openrouter|--ollama|--zdr'
    )
    if ($Line -match ('(?:^|\s)(?:' + $flags + ')\s$')) { return $true }

    return $false
}

$__erboardCompleter = {
    param($wordToComplete, $commandAst, $cursorPosition)

    $words = [System.Collections.Generic.List[string]]::new()
    if ($null -ne $commandAst -and $null -ne $commandAst.CommandElements) {
        foreach ($elem in $commandAst.CommandElements) {
            if ($elem.Extent.StartOffset -lt $cursorPosition) {
                $text = $elem.Extent.Text
                if ($text.Length -ge 2) {
                    $sq = $text.StartsWith("'") -and $text.EndsWith("'")
                    $dq = $text.StartsWith('"') -and $text.EndsWith('"')
                    if ($sq -or $dq) {
                        $text = $text.Substring(1, $text.Length - 2)
                    }
                }
                $words.Add($text)
            }
        }
    }

    if ($words.Count -eq 0) {
        $words.Add('erboard')
    } else {
        $words[0] = 'erboard'
    }

    $cword = 0
    if ([string]::IsNullOrEmpty($wordToComplete)) {
        $words.Add('')
        $cword = $words.Count - 1
    } else {
        $cword = $words.Count - 1
        if ($null -ne $commandAst -and $null -ne $commandAst.CommandElements) {
            $idx = 0
            foreach ($elem in $commandAst.CommandElements) {
                if ($elem.Extent.StartOffset -lt $cursorPosition) {
                    if ($elem.Extent.EndOffset -ge $cursorPosition) {
                        $cword = $idx
                        break
                    }
                    $idx++
                }
            }
        }
        if ($cword -lt $words.Count) {
            $words[$cword] = $wordToComplete
        }
    }

    $cmdToRun = 'erboard'
    if ($null -ne $commandAst) {
        try {
            $astCmd = $commandAst.GetCommandName()
            if (-not [string]::IsNullOrWhiteSpace($astCmd)) {
                $cmdToRun = $astCmd
            }
        } catch {
            $cmdToRun = 'erboard'
        }
    }

    $invokeArgs = @('_complete', '--cword', "$cword", '--') + $words.ToArray()
    $rawLines = @()
    try {
        $rawLines = @( & $cmdToRun @invokeArgs 2>$null )
    } catch {
        return
    }

    foreach ($line in $rawLines) {
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        $parts = $line -split "`t", 2
        $value = $parts[0]
        if ([string]::IsNullOrEmpty($value)) { continue }
        $desc = if ($parts.Count -gt 1) { $parts[1] } else { '' }
        $completionText = if ($value -match '\s') { "'$value'" } else { $value }
        $listItemText = $value
        $toolTip = if ([string]::IsNullOrWhiteSpace($desc)) { $value } else { $desc }
        [System.Management.Automation.CompletionResult]::new(
            $completionText,
            $listItemText,
            [System.Management.Automation.CompletionResultType]::ParameterValue,
            $toolTip
        )
    }
}

$__erboardCmds = @('erboard', 'erboard.exe', 'erboard.cmd')
Register-ArgumentCompleter -Native -CommandName $__erboardCmds -ScriptBlock $__erboardCompleter

if (Get-Module -Name PSReadLine -ErrorAction SilentlyContinue) {
    try {
        Set-PSReadLineKeyHandler `
            -Chord Spacebar `
            -BriefDescription 'ERBoardMagicSpace' `
            -LongDescription 'Show ERBoard interactive completion menu on Space' `
            -ScriptBlock {
            param($key, $arg)
            $null = $key
            $null = $arg
            $line = $null
            $cursor = $null
            [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState([ref]$line, [ref]$cursor)
            $atEnd = ($null -ne $line) -and ($cursor -eq $line.Length)
            $inQuote = if ($null -ne $line) { Test-ERBoardInUnclosedQuote $line } else { $false }
            if ($atEnd -and (-not $inQuote) -and (Test-ERBoardSpaceTrigger $line)) {
                [Microsoft.PowerShell.PSConsoleReadLine]::MenuComplete()
                return
            }
            [Microsoft.PowerShell.PSConsoleReadLine]::Insert(' ')
            $line = $null
            $cursor = $null
            [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState([ref]$line, [ref]$cursor)
            $atEnd = ($null -ne $line) -and ($cursor -eq $line.Length)
            $inQuote = if ($null -ne $line) { Test-ERBoardInUnclosedQuote $line } else { $false }
            if ($atEnd -and (-not $inQuote) -and (Test-ERBoardSpaceTrigger $line)) {
                [Microsoft.PowerShell.PSConsoleReadLine]::MenuComplete()
            }
        }
    } catch {
        # Ignore in non-interactive or restricted hosts
    }
}
"""


def generate_completion_script(shell: str) -> str:
    """Generate completion script for the given shell (bash, zsh, fish, or powershell)."""
    norm = normalize_shell_name(shell)
    if norm == "zsh":
        return generate_zsh_completion()
    if norm == "fish":
        return generate_fish_completion()
    if norm == "powershell":
        return generate_powershell_completion()
    if norm == "bash":
        return generate_bash_completion()
    raise ValueError(
        f"Unsupported shell: {shell!r}. Expected one of: {', '.join(SUPPORTED_SHELLS)}."
    )


# ---------------------------------------------------------------------------
# Installation and Uninstallation Logic
# ---------------------------------------------------------------------------

AUTOCOMPLETE_HEADER = "# ERBOARD CLI Autocomplete"

_POWERSHELL_PROFILE_HOOK = "\n".join(
    [
        AUTOCOMPLETE_HEADER,
        "$_erboardBase = if ($env:ERB_HOME) { Join-Path $env:ERB_HOME '.erboard' } "
        "else { Join-Path $HOME '.erboard' }",
        "$_erboardComp = Join-Path (Join-Path $_erboardBase 'completions') 'erboard.ps1'",
        "if (Test-Path -LiteralPath $_erboardComp) { . $_erboardComp }",
        "Remove-Variable -Name _erboardBase, _erboardComp -ErrorAction SilentlyContinue",
    ]
)


def _get_home_dir(home: Path | None = None) -> Path:
    if home is not None:
        return home
    env_home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if env_home:
        return Path(env_home)
    return Path.home()


def _get_completions_dir_for_install(home: Path | None = None) -> Path:
    if home is not None:
        return home / ".erboard" / "completions"
    erb_home = os.environ.get("ERB_HOME", "").strip()
    if erb_home:
        return Path(erb_home) / ".erboard" / "completions"
    return _get_home_dir(home) / ".erboard" / "completions"


def get_powershell_profile_paths(
    home_dir: Path,
    *,
    explicit_profile: Path | None = None,
) -> list[Path]:
    """Resolve PowerShell 7+ and Windows PowerShell 5.1 profile paths under home_dir."""
    candidates: list[Path] = []

    if explicit_profile is not None:
        candidates.append(explicit_profile)
    else:
        env_profile = os.environ.get("ERB_PWSH_PROFILE", "").strip()
        if env_profile:
            candidates.append(Path(env_profile))

    docs_dir = home_dir / "Documents"
    has_windows_docs_layout = (
        sys.platform == "win32"
        or docs_dir.exists()
        or (docs_dir / "PowerShell").exists()
        or (docs_dir / "WindowsPowerShell").exists()
    )
    if has_windows_docs_layout:
        candidates.append(docs_dir / "PowerShell" / "Microsoft.PowerShell_profile.ps1")
        candidates.append(docs_dir / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1")

    try:
        is_real_home = home_dir.resolve() == Path.home().resolve()
    except OSError:
        is_real_home = False

    if is_real_home and sys.platform == "win32":
        for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            onedrive_root = os.environ.get(env_key, "").strip()
            if not onedrive_root:
                continue
            od_docs = Path(onedrive_root) / "Documents"
            for ps_folder in ("PowerShell", "WindowsPowerShell"):
                if (od_docs / ps_folder).exists():
                    candidates.append(od_docs / ps_folder / "Microsoft.PowerShell_profile.ps1")

    if sys.platform != "win32":
        candidates.append(home_dir / ".config" / "powershell" / "Microsoft.PowerShell_profile.ps1")

    unique: list[Path] = []
    seen: set[str] = set()
    for p in candidates:
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _strip_powershell_autocomplete_lines(lines: list[str]) -> tuple[list[str], bool]:
    """Strip any ERBOARD CLI Autocomplete block or erboard.ps1 hook lines from a PS profile."""
    cleaned: list[str] = []
    in_erb_block = False
    removed_any = False

    for line in lines:
        is_remove_var = "Remove-Variable" in line and (
            "_erboardBase" in line or "_erboardComp" in line
        )
        if AUTOCOMPLETE_HEADER in line:
            in_erb_block = True
            removed_any = True
            continue
        if in_erb_block:
            if (
                "$_erboardBase" in line
                or "$_erboardComp" in line
                or is_remove_var
                or "erboard.ps1" in line
            ):
                removed_any = True
                continue
            in_erb_block = False
        if (
            ".erboard/completions/erboard.ps1" in line
            or ".erboard\\completions\\erboard.ps1" in line
            or "$_erboardBase" in line
            or "$_erboardComp" in line
            or is_remove_var
        ):
            removed_any = True
            continue
        cleaned.append(line)

    return cleaned, removed_any


def _upsert_powershell_profile(profile_path: Path) -> None:
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    content = profile_path.read_text(encoding="utf-8") if profile_path.is_file() else ""
    lines, _ = _strip_powershell_autocomplete_lines(content.splitlines())
    prefix = "\n".join(lines).rstrip()
    if prefix:
        new_content = f"{prefix}\n\n{_POWERSHELL_PROFILE_HOOK}\n"
    else:
        new_content = f"{_POWERSHELL_PROFILE_HOOK}\n"
    profile_path.write_text(new_content, encoding="utf-8")


def install_completion(
    shell: str | None = None,
    home: Path | None = None,
    *,
    explicit_profile: Path | None = None,
) -> list[Path]:
    """Install shell autocomplete script to ~/.erboard/completions/ and update shell rc/profile."""
    home_dir = _get_home_dir(home)
    completions_dir = _get_completions_dir_for_install(home)
    completions_dir.mkdir(parents=True, exist_ok=True)

    installed_files: list[Path] = []
    target_shells: set[str] = set()

    if shell:
        norm = normalize_shell_name(shell)
        if norm not in SUPPORTED_SHELLS:
            raise ValueError(
                f"Unsupported shell: {shell!r}. Expected one of: {', '.join(SUPPORTED_SHELLS)}."
            )
        target_shells.add(norm)
    else:
        # Detect active shell
        detected = detect_shell()
        if detected in SUPPORTED_SHELLS:
            target_shells.add(detected)
        # Also check existing rc / profile directories
        if (home_dir / ".bashrc").exists():
            target_shells.add("bash")
        if (home_dir / ".zshrc").exists():
            target_shells.add("zsh")
        if (home_dir / ".config" / "fish").exists():
            target_shells.add("fish")
        if (
            (home_dir / "Documents" / "PowerShell").exists()
            or (home_dir / "Documents" / "WindowsPowerShell").exists()
            or (home_dir / ".config" / "powershell").exists()
            or explicit_profile is not None
            or bool(os.environ.get("ERB_PWSH_PROFILE", "").strip())
        ):
            target_shells.add("powershell")
        if not target_shells:
            target_shells.update(["bash", "zsh"])

    # 1. Bash
    if "bash" in target_shells:
        bash_script = completions_dir / "erboard.bash"
        bash_script.write_text(generate_bash_completion(), encoding="utf-8")
        installed_files.append(bash_script)

        bashrc = home_dir / ".bashrc"
        source_line = (
            '[ -f "$HOME/.erboard/completions/erboard.bash" ] && '
            'source "$HOME/.erboard/completions/erboard.bash"'
        )
        content = bashrc.read_text(encoding="utf-8") if bashrc.exists() else ""
        if source_line not in content:
            lines = [
                line
                for line in content.splitlines()
                if not (AUTOCOMPLETE_HEADER in line or ".erboard/completions/erboard.bash" in line)
            ]
            new_content = "\n".join(lines).rstrip() + f"\n\n{AUTOCOMPLETE_HEADER}\n{source_line}\n"
            bashrc.write_text(new_content, encoding="utf-8")

    # 2. Zsh
    if "zsh" in target_shells:
        zsh_script = completions_dir / "erboard.zsh"
        zsh_script.write_text(generate_zsh_completion(), encoding="utf-8")
        installed_files.append(zsh_script)

        zshrc = home_dir / ".zshrc"
        source_line = (
            '[ -f "$HOME/.erboard/completions/erboard.zsh" ] && '
            'source "$HOME/.erboard/completions/erboard.zsh"'
        )
        content = zshrc.read_text(encoding="utf-8") if zshrc.exists() else ""
        if source_line not in content:
            lines = [
                line
                for line in content.splitlines()
                if not (AUTOCOMPLETE_HEADER in line or ".erboard/completions/erboard.zsh" in line)
            ]
            new_content = "\n".join(lines).rstrip() + f"\n\n{AUTOCOMPLETE_HEADER}\n{source_line}\n"
            zshrc.write_text(new_content, encoding="utf-8")

    # 3. Fish
    if "fish" in target_shells:
        fish_script = completions_dir / "erboard.fish"
        fish_content = generate_fish_completion()
        fish_script.write_text(fish_content, encoding="utf-8")
        installed_files.append(fish_script)

        fish_user_dir = home_dir / ".config" / "fish" / "completions"
        fish_user_dir.mkdir(parents=True, exist_ok=True)
        fish_user_file = fish_user_dir / "erboard.fish"
        fish_user_file.write_text(fish_content, encoding="utf-8")
        installed_files.append(fish_user_file)

    # 4. PowerShell (5.1 & 7+)
    if "powershell" in target_shells:
        ps_script = completions_dir / "erboard.ps1"
        ps_script.write_text(generate_powershell_completion(), encoding="utf-8")
        installed_files.append(ps_script)

        for profile_path in get_powershell_profile_paths(
            home_dir, explicit_profile=explicit_profile
        ):
            _upsert_powershell_profile(profile_path)
            installed_files.append(profile_path)

    return installed_files


def uninstall_completion(
    home: Path | None = None,
    *,
    explicit_profile: Path | None = None,
) -> list[Path]:
    """Uninstall shell autocomplete scripts and remove configuration hooks from rc/profile."""
    home_dir = _get_home_dir(home)
    removed_paths: list[Path] = []

    # 1. Remove completions directory
    c_dir = _get_completions_dir_for_install(home)
    if c_dir.exists():
        shutil.rmtree(c_dir, ignore_errors=True)
        removed_paths.append(c_dir)

    # 2. Remove fish completion file
    fish_user_file = home_dir / ".config" / "fish" / "completions" / "erboard.fish"
    if fish_user_file.exists():
        try:
            fish_user_file.unlink()
            removed_paths.append(fish_user_file)
        except OSError:
            pass

    # 3. Clean .bashrc, .zshrc, and fish config
    rc_targets = [
        home_dir / ".bashrc",
        home_dir / ".zshrc",
        home_dir / ".config" / "fish" / "config.fish",
    ]
    for rc_path in rc_targets:
        if rc_path.is_file():
            try:
                lines = rc_path.read_text(encoding="utf-8").splitlines()
                new_lines: list[str] = []
                skip = False
                for line in lines:
                    if AUTOCOMPLETE_HEADER in line:
                        skip = True
                        continue
                    if skip and (".erboard/completions/erboard." in line or "source " in line):
                        skip = False
                        continue
                    if ".erboard/completions/erboard." in line:
                        continue
                    skip = False
                    new_lines.append(line)

                cleaned_content = "\n".join(new_lines).rstrip() + "\n"
                rc_path.write_text(cleaned_content, encoding="utf-8")
                removed_paths.append(rc_path)
            except OSError:
                pass

    # 4. Clean PowerShell profiles (PS 7+, PS 5.1, and ERB_PWSH_PROFILE)
    for profile_path in get_powershell_profile_paths(home_dir, explicit_profile=explicit_profile):
        if profile_path.is_file():
            try:
                raw_text = profile_path.read_text(encoding="utf-8")
                cleaned_lines, changed = _strip_powershell_autocomplete_lines(raw_text.splitlines())
                if changed:
                    stripped = "\n".join(cleaned_lines).rstrip()
                    cleaned_content = f"{stripped}\n" if stripped else ""
                    profile_path.write_text(cleaned_content, encoding="utf-8")
                    removed_paths.append(profile_path)
            except OSError:
                pass

    return removed_paths
