from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dotenv import dotenv_values

from erboard.llm.config import LLMProviderName, normalize_thinking_level
from erboard.llm.defaults import (
    DEFAULT_BASE_URLS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MODELS,
    DEFAULT_TIMEOUT_SECONDS,
)
from erboard.llm.errors import LLMConfigurationError

if TYPE_CHECKING:
    from erboard.llm.config import LLMConfig

_LOADED_FROM_GLOBAL_ENV: dict[str, str] = {}
_ENV_SOURCES: dict[str, str] = {}
_ENV_VALUES: dict[str, str] = {}
_LOADED_ENV_FILES: list[str] = []
_LAST_LOGGED_ENV_KEY: tuple[str, str | None, tuple[str, ...]] | None = None
_LAST_LOGGED_BLOCKED_KEYS: set[tuple[str, str | None, str, tuple[str, ...]]] = set()
_LAST_WARNED_BLOCKED_KEYS: set[tuple[str, str | None, str, tuple[str, ...]]] = set()

# Explicit allowlist of non-privileged review-tuning keys permitted from a trusted
# target repository .env file. Secrets, endpoints, binary paths, and state/consent
# overrides are strictly excluded.
REPO_ENV_ALLOWLIST: frozenset[str] = frozenset(
    {
        "ERB_LLM_PROVIDER",
        "ERB_LLM_MODEL",
        "ERB_GEMINI_MODEL",
        "ERB_GEMINI_THINKING_LEVEL",
        "ERB_OPENROUTER_MODEL",
        "ERB_OPENROUTER_ZDR",
        "ERB_OLLAMA_MODEL",
        "ERB_OLLAMA_REASONING_EFFORT",
        "ERB_VERTEX_PROJECT",
        "ERB_VERTEX_LOCATION",
        "ERB_LLM_TIMEOUT_SECONDS",
        "ERB_LLM_MAX_RETRIES",
        "ERB_LOG_LEVEL",
    }
)


def emit_env_resolved_log(target_repo: Path | str | None = None) -> None:
    """Emit an `env_resolved` diagnostic event if logging is active, deduplicating per run.

    First resolution in a run logs at INFO; subsequent/cached loads in the same run with
    identical resolved repo and loaded files log at DEBUG instead of duplicate INFO.
    """
    global _LAST_LOGGED_ENV_KEY
    try:
        import logging

        erboard_root = logging.getLogger("erboard")
        if not erboard_root.handlers:
            return

        from erboard.logging import _ctx_run_id, get_logger, log_event

        run_id = _ctx_run_id.get() or f"handler:{id(erboard_root.handlers[0])}"
        resolved_repo: str | None = None
        if target_repo is not None:
            try:
                resolved_repo = str(Path(target_repo).resolve())
            except Exception:
                resolved_repo = str(target_repo)

        loaded_snapshot = list(_LOADED_ENV_FILES)
        sig = (run_id, resolved_repo, tuple(loaded_snapshot))
        level = logging.DEBUG if _LAST_LOGGED_ENV_KEY == sig else logging.INFO
        _LAST_LOGGED_ENV_KEY = sig

        log_event(
            get_logger(__name__),
            level,
            "env_resolved",
            f"Layered .env resolution complete ({len(loaded_snapshot)} file(s) loaded)",
            data={
                "loaded_env_files": loaded_snapshot,
                "target_repo": resolved_repo,
            },
        )
    except Exception:
        pass


def get_loaded_env_files() -> list[str]:
    """Return the list of .env file paths loaded during layered env resolution."""
    return list(_LOADED_ENV_FILES)


def get_env_source(key: str) -> str | None:
    """Return the source description of an environment variable.

    Returns '~/.erboard/.env' if loaded from global config, '<repo>/.erboard/.env'
    or '<repo>/.env' if loaded from a repository-level .env file (when
    trust_repo_env=True), the env var name itself if set via process environment,
    or None if not present in os.environ.
    """
    if key not in os.environ:
        return None
    if key in _ENV_SOURCES and os.environ.get(key) == _ENV_VALUES.get(key):
        return _ENV_SOURCES[key]
    return key


def get_erb_home() -> Path:
    """Return the base ~/.erboard configuration and state directory.

    Respects ERB_HOME if set, otherwise defaults to ~/.erboard.
    """
    if "ERB_HOME" in os.environ:
        return Path(os.environ["ERB_HOME"]) / ".erboard"
    return Path.home() / ".erboard"


def get_global_env_path() -> Path:
    """Return the absolute path to ~/.erboard/.env."""
    return get_erb_home() / ".env"


def get_packaged_vertex_locations_path() -> Path:
    """Return the Path to the packaged vertex_locations.json inside the erboard.llm package."""
    return Path(__file__).resolve().parent / "vertex_locations.json"


def ensure_vertex_locations_file() -> Path | None:
    """Copy the packaged vertex_locations.json to ~/.erboard/vertex_locations.json if missing.

    Skips writing to real ~/.erboard when PYTEST_CURRENT_TEST is active unless ERB_HOME
    is explicitly redirected. Gracefully handles read-only filesystems.
    """
    if "PYTEST_CURRENT_TEST" in os.environ and "ERB_HOME" not in os.environ:
        return None

    try:
        erb_home = get_erb_home()
        target_path = erb_home / "vertex_locations.json"
        if target_path.exists():
            return target_path

        packaged_path = get_packaged_vertex_locations_path()
        if not packaged_path.is_file():
            return None

        erb_home.mkdir(parents=True, exist_ok=True)
        shutil.copy2(packaged_path, target_path)
        return target_path
    except OSError:
        return None


def load_vertex_locations() -> list[dict[str, Any]]:
    """Load Vertex AI locations from ~/.erboard/vertex_locations.json or packaged fallback."""
    target_path = get_erb_home() / "vertex_locations.json"
    source_path = target_path if target_path.is_file() else get_packaged_vertex_locations_path()

    if source_path.is_file():
        try:
            data = json.loads(source_path.read_text(encoding="utf-8"))
            if (
                isinstance(data, dict)
                and "locations" in data
                and isinstance(data["locations"], list)
            ):
                return data["locations"]
        except Exception:
            pass

    packaged_path = get_packaged_vertex_locations_path()
    if packaged_path.is_file():
        try:
            data = json.loads(packaged_path.read_text(encoding="utf-8"))
            if (
                isinstance(data, dict)
                and "locations" in data
                and isinstance(data["locations"], list)
            ):
                return data["locations"]
        except Exception:
            pass

    return []


def _emit_blocked_repo_env_warning(
    target_repo: Path | str | None,
    src_label: str,
    blocked_keys: set[str],
) -> None:
    """Log blocked repo env key names (never values) and emit a concise stderr warning."""
    if not blocked_keys:
        return

    sorted_blocked = sorted(blocked_keys)
    resolved_repo: str | None = None
    if target_repo is not None:
        try:
            resolved_repo = str(Path(target_repo).resolve())
        except Exception:
            resolved_repo = str(target_repo)

    pytest_id = os.environ.get("PYTEST_CURRENT_TEST", "")
    warn_sig = (pytest_id, resolved_repo, src_label, tuple(sorted_blocked))
    if warn_sig not in _LAST_WARNED_BLOCKED_KEYS:
        _LAST_WARNED_BLOCKED_KEYS.add(warn_sig)
        keys_preview = ", ".join(sorted_blocked)
        sys.stderr.write(
            f"Warning: Blocked non-allowlisted key(s) in {src_label}: {keys_preview}\n"
        )
        sys.stderr.flush()

    try:
        import logging

        erboard_root = logging.getLogger("erboard")
        if not erboard_root.handlers:
            return

        from erboard.logging import _ctx_run_id, get_logger, log_event

        run_id = _ctx_run_id.get() or f"handler:{id(erboard_root.handlers[0])}"
        log_sig = (run_id, resolved_repo, src_label, tuple(sorted_blocked))
        if log_sig in _LAST_LOGGED_BLOCKED_KEYS:
            return
        _LAST_LOGGED_BLOCKED_KEYS.add(log_sig)

        log_event(
            get_logger(__name__),
            logging.WARNING,
            "repo_env_keys_blocked",
            f"Blocked {len(sorted_blocked)} non-allowlisted env key(s) from {src_label}",
            data={
                "blocked_keys": sorted_blocked,
                "source": src_label,
            },
        )
    except Exception:
        pass


def load_layered_env(
    target_repo: Path | str | None = None,
    *,
    trust_repo_env: bool = False,
) -> None:
    """Load environment variables with layered precedence:

    1. Process environment (os.environ): Highest priority; never overridden by files.
    2. Target repository .env (<target_repo>/.erboard/.env and <target_repo>/.env):
       Loaded ONLY when `trust_repo_env=True` and strictly filtered through
       `REPO_ENV_ALLOWLIST`. Overrides global settings, but does not overwrite
       explicit process environment.
    3. Global ~/.erboard/.env:
       Fallback defaults across all runs.
    """
    global _LOADED_FROM_GLOBAL_ENV, _ENV_SOURCES, _ENV_VALUES, _LOADED_ENV_FILES

    loaded_files: list[str] = []

    # 1. Global ~/.erboard/.env
    global_env_path = get_global_env_path()
    if global_env_path.is_file():
        try:
            global_values = dotenv_values(global_env_path)
            loaded_files.append(str(global_env_path))
            for key, val in global_values.items():
                if val is not None and key not in os.environ:
                    os.environ[key] = val
                    _LOADED_FROM_GLOBAL_ENV[key] = val
                    _ENV_SOURCES[key] = "~/.erboard/.env"
                    _ENV_VALUES[key] = val
        except Exception:
            pass

    # 2. Target repository candidate .env files (explicit opt-in + strict allowlist)
    if target_repo is not None and trust_repo_env is True:
        candidates: list[Path] = []
        try:
            repo_path = Path(target_repo).resolve()
            candidates.extend(
                [
                    repo_path / ".erboard" / ".env",
                    repo_path / ".env",
                ]
            )
        except Exception:
            pass

        repo_values: dict[str, tuple[str, str]] = {}
        blocked_by_source: dict[str, set[str]] = {}
        for candidate in candidates:
            if candidate.is_file():
                source_label = (
                    "<repo>/.erboard/.env"
                    if candidate.name == ".env" and candidate.parent.name == ".erboard"
                    else "<repo>/.env"
                )
                try:
                    loaded_files.append(str(candidate))
                    for k, v in dotenv_values(candidate).items():
                        if k not in REPO_ENV_ALLOWLIST:
                            blocked_by_source.setdefault(source_label, set()).add(k)
                            continue
                        if v is not None and k not in repo_values:
                            repo_values[k] = (v, source_label)
                except Exception:
                    pass

        for src_label, blocked_keys in blocked_by_source.items():
            _emit_blocked_repo_env_warning(target_repo, src_label, blocked_keys)

        for key, (val, src_label) in repo_values.items():
            if key not in os.environ or os.environ.get(key) == _LOADED_FROM_GLOBAL_ENV.get(key):
                os.environ[key] = val
                _LOADED_FROM_GLOBAL_ENV.pop(key, None)
                _ENV_SOURCES[key] = src_label
                _ENV_VALUES[key] = val

    _LOADED_ENV_FILES = loaded_files
    emit_env_resolved_log(target_repo)


def save_global_env_vars(mapping: dict[str, str]) -> Path:
    """Save or update environment variables in ~/.erboard/.env.

    Preserves comments and existing unmanaged keys.
    Sets secure permissions (0o600) on the file.
    """
    env_path = get_global_env_path()
    env_path.parent.mkdir(parents=True, exist_ok=True)

    existing_lines: list[str] = []
    if env_path.is_file():
        try:
            existing_lines = env_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            existing_lines = []

    updated_lines: list[str] = []
    updated_keys: set[str] = set()

    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _ = stripped.split("=", 1)
            k = k.strip()
            if k in mapping:
                updated_lines.append(f"{k}={mapping[k]}")
                updated_keys.add(k)
                continue
        updated_lines.append(line)

    for k, v in mapping.items():
        if k not in updated_keys:
            updated_lines.append(f"{k}={v}")

    content = "\n".join(updated_lines).strip() + "\n"
    env_path.write_text(content, encoding="utf-8")
    try:
        env_path.chmod(0o600)
    except OSError:
        pass

    for k, v in mapping.items():
        os.environ[k] = v
        _LOADED_FROM_GLOBAL_ENV[k] = v
        _ENV_SOURCES[k] = "~/.erboard/.env"
        _ENV_VALUES[k] = v

    return env_path


def prompt_and_save_api_key(config: LLMConfig) -> LLMConfig:
    """Interactively prompt for a missing API key and persist it to ~/.erboard/.env."""
    is_interactive = (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and "CI" not in os.environ
        and "PYTEST_CURRENT_TEST" not in os.environ
    )
    if not is_interactive:
        return config

    import typer
    from rich.console import Console
    from rich.panel import Panel

    console = Console(stderr=True)
    provider_name = str(config.provider).lower()

    if provider_name == LLMProviderName.GEMINI:
        key_name = "ERB_GEMINI_API_KEY"
        prompt_text = "Enter Google Gemini API key (from https://aistudio.google.com)"
    elif provider_name in (LLMProviderName.VERTEX_AI, "vertex-ai", "vertex", "vertexai"):
        from erboard.llm.vertex_diagnostics import (
            format_vertex_unconfigured_panel,
            resolve_vertex_auth,
        )

        auth_state = resolve_vertex_auth(config)
        if auth_state.mode != "none":
            return config

        console.print(
            Panel(
                format_vertex_unconfigured_panel(auth_state),
                title="[bold red]Vertex AI Configuration Required[/bold red]",
                border_style="red",
            )
        )
        key_name = "ERB_VERTEX_API_KEY"
        prompt_text = "Enter Vertex AI API key"
    elif provider_name == LLMProviderName.OPENROUTER:
        key_name = "ERB_OPENROUTER_API_KEY"
        prompt_text = "Enter OpenRouter API key (from https://openrouter.ai/keys)"
    else:
        return config

    console.print(f"[bold cyan]No API key found for {provider_name.capitalize()}.[/bold cyan]")
    entered_key = typer.prompt(prompt_text, hide_input=True, default="")
    entered_key = entered_key.strip()
    if entered_key:
        save_global_env_vars({key_name: entered_key})
        console.print(f"[green]✓[/green] Saved {key_name} to {get_global_env_path()}")
        return config.model_copy(update={"api_key": entered_key})

    return config


# Initial load of global and current working directory environment
load_layered_env()


def get_provider_api_key(
    provider: LLMProviderName,
) -> str | None:
    if provider == LLMProviderName.GEMINI:
        return os.getenv("ERB_GEMINI_API_KEY")

    if provider == LLMProviderName.VERTEX_AI:
        return os.getenv("ERB_VERTEX_API_KEY")

    if provider == LLMProviderName.OPENROUTER:
        return os.getenv("ERB_OPENROUTER_API_KEY")

    return None


def get_provider_model(
    provider: LLMProviderName,
) -> str:
    if provider == LLMProviderName.GEMINI:
        value = os.getenv("ERB_GEMINI_MODEL") or os.getenv("ERB_LLM_MODEL")
        if value:
            return value

    if provider == LLMProviderName.VERTEX_AI:
        value = (
            os.getenv("ERB_VERTEX_MODEL")
            or os.getenv("ERB_GEMINI_MODEL")
            or os.getenv("ERB_LLM_MODEL")
        )
        if value:
            return value

    environment_names = {
        LLMProviderName.OPENROUTER: "ERB_OPENROUTER_MODEL",
        LLMProviderName.OLLAMA: "ERB_OLLAMA_MODEL",
    }

    env_name = environment_names.get(provider)
    if env_name:
        value = os.getenv(env_name)
        if value:
            return value

    return DEFAULT_MODELS[provider]


def get_provider_base_url(
    provider: LLMProviderName,
) -> str | None:
    environment_names = {
        LLMProviderName.OPENROUTER: "ERB_OPENROUTER_BASE_URL",
        LLMProviderName.OLLAMA: "ERB_OLLAMA_BASE_URL",
    }

    environment_name = environment_names.get(provider)

    if environment_name:
        value = os.getenv(environment_name)
        if value:
            return value

    return DEFAULT_BASE_URLS.get(provider)


def get_openrouter_zdr() -> bool:
    """Resolve OpenRouter Zero Data Retention (ERB_OPENROUTER_ZDR) from environment."""
    raw = os.getenv("ERB_OPENROUTER_ZDR")
    if raw is None:
        return False
    normalized = raw.strip().lower()
    if normalized in ("1", "true", "yes"):
        return True
    if normalized in ("0", "false", "no", ""):
        return False
    raise LLMConfigurationError(
        f"Invalid ERB_OPENROUTER_ZDR: '{raw}'. Must be a boolean (1/0, true/false, yes/no)."
    )


def get_gemini_thinking_level() -> str | None:
    """Resolve Gemini / Vertex AI thinking level (ERB_GEMINI_THINKING_LEVEL) from environment."""
    raw = os.getenv("ERB_GEMINI_THINKING_LEVEL")
    if raw is None:
        return None
    try:
        return normalize_thinking_level(raw, label="ERB_GEMINI_THINKING_LEVEL")
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc


def get_provider_timeout(
    provider: LLMProviderName,
) -> float:
    raw = os.getenv("ERB_LLM_TIMEOUT_SECONDS")
    if raw is not None and raw.strip():
        try:
            val = float(raw.strip())
            if val <= 0:
                raise ValueError
            return val
        except ValueError as exc:
            raise LLMConfigurationError(
                f"Invalid ERB_LLM_TIMEOUT_SECONDS: '{raw}'. Must be a positive number.",
            ) from exc

    return DEFAULT_TIMEOUT_SECONDS[provider]


def get_provider_max_retries() -> int:
    raw = os.getenv("ERB_LLM_MAX_RETRIES")
    if raw is not None and raw.strip():
        try:
            val = int(raw.strip())
            if val < 0:
                raise ValueError
            return val
        except ValueError as exc:
            raise LLMConfigurationError(
                f"Invalid ERB_LLM_MAX_RETRIES: '{raw}'. Must be a non-negative integer.",
            ) from exc

    return DEFAULT_MAX_RETRIES
