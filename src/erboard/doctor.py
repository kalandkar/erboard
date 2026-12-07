"""Offline environment, configuration, auth, and shell diagnostics for ERBoard."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, computed_field

from erboard.completion import (
    AUTOCOMPLETE_HEADER,
    GEMINI_MODELS_CACHE,
    OLLAMA_CLOUD_MODELS_CACHE,
    OLLAMA_LOCAL_MODELS_CACHE,
    OPENROUTER_MODELS_CACHE,
    OPENROUTER_ZDR_MODELS_CACHE,
    VERTEX_MODELS_CACHE,
    detect_shell,
    get_powershell_profile_paths,
)
from erboard.llm.config import LLMProviderName
from erboard.llm.defaults import DEFAULT_BASE_URLS, DEFAULT_MODELS
from erboard.llm.errors import LLMConfigurationError
from erboard.llm.providers.ollama import is_ollama_cloud_model
from erboard.llm.settings import (
    get_env_source,
    get_erb_home,
    get_global_env_path,
    get_openrouter_zdr,
    get_packaged_vertex_locations_path,
    get_provider_api_key,
    get_provider_base_url,
    get_provider_model,
    load_layered_env,
)
from erboard.llm.vertex_diagnostics import VertexAuthState, mask_key, resolve_vertex_auth
from erboard.logging import get_logs_root, scrub_home_path
from erboard.reporting import (
    find_headless_browser_binary,
    get_reports_root_dir,
    list_available_projects,
)
from erboard.review.config import _NON_OPENROUTER_ZDR_ERROR, is_free_openrouter_model

_MODEL_CATALOG_FILES: tuple[str, ...] = (
    GEMINI_MODELS_CACHE,
    VERTEX_MODELS_CACHE,
    OPENROUTER_MODELS_CACHE,
    OPENROUTER_ZDR_MODELS_CACHE,
    OLLAMA_LOCAL_MODELS_CACHE,
    OLLAMA_CLOUD_MODELS_CACHE,
)


class CheckStatus(StrEnum):
    """Outcome severity for an individual ERBoard diagnostic check."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    INFO = "info"


class DoctorCheck(BaseModel):
    """Single structured diagnostic check result."""

    id: str
    category: str
    name: str
    status: CheckStatus
    summary: str
    remediation: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class DoctorReport(BaseModel):
    """Full diagnostic report emitted by `erboard doctor`."""

    erboard_version: str
    platform: str
    python_version: str
    active_provider: str
    active_model: str
    checks: list[DoctorCheck]

    @computed_field
    @property
    def passed(self) -> int:
        return sum(1 for c in self.checks if c.status == CheckStatus.PASS)

    @computed_field
    @property
    def warnings(self) -> int:
        return sum(1 for c in self.checks if c.status == CheckStatus.WARN)

    @computed_field
    @property
    def failed(self) -> int:
        return sum(1 for c in self.checks if c.status == CheckStatus.FAIL)

    @computed_field
    @property
    def info(self) -> int:
        return sum(1 for c in self.checks if c.status == CheckStatus.INFO)

    @computed_field
    @property
    def ok(self) -> bool:
        return self.failed == 0


def _resolve_home_dir() -> Path:
    env_home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if env_home:
        return Path(env_home)
    return Path.home()


def _resolve_completions_dir() -> Path:
    erb_home_env = os.environ.get("ERB_HOME", "").strip()
    if erb_home_env:
        return Path(erb_home_env) / ".erboard" / "completions"
    return _resolve_home_dir() / ".erboard" / "completions"


def _probe_dir_writable(target_dir: Path) -> tuple[bool, bool, str | None]:
    """Verify whether target_dir (or its nearest existing ancestor) is writable.

    Returns (exists, writable, error_message) without leaving stray files behind.
    """
    exists = target_dir.exists()
    if exists:
        if not target_dir.is_dir():
            return True, False, f"{scrub_home_path(str(target_dir))} exists but is not a directory"
        probe_dir = target_dir
    else:
        ancestor = target_dir.parent
        while not ancestor.exists() and ancestor.parent != ancestor:
            ancestor = ancestor.parent
        if not ancestor.exists() or not ancestor.is_dir():
            return False, False, f"Parent path for {scrub_home_path(str(target_dir))} is missing"
        probe_dir = ancestor

    probe_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=probe_dir,
            prefix=".erboard_doctor_probe_",
            delete=False,
        ) as tmp:
            probe_path = Path(tmp.name)
        return exists, True, None
    except OSError as exc:
        return exists, False, str(exc)
    finally:
        if probe_path is not None:
            try:
                probe_path.unlink(missing_ok=True)
            except OSError:
                pass


def _file_has_completion_hook(path: Path, script_name: str) -> bool:
    if not path.is_file():
        return False
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return AUTOCOMPLETE_HEADER in content or script_name in content


def _check_erboard_executable(version: str) -> DoctorCheck:
    erboard_bin = shutil.which("erboard")
    py_exec = scrub_home_path(sys.executable)
    if erboard_bin:
        scrubbed_bin = scrub_home_path(erboard_bin)
        return DoctorCheck(
            id="erboard_executable",
            category="Runtime & Environment",
            name="ERBoard Executable",
            status=CheckStatus.PASS,
            summary=f"v{version} on PATH at {scrubbed_bin}",
            details={
                "version": version,
                "erboard_bin": scrubbed_bin,
                "python_executable": py_exec,
            },
        )
    return DoctorCheck(
        id="erboard_executable",
        category="Runtime & Environment",
        name="ERBoard Executable",
        status=CheckStatus.WARN,
        summary=f"v{version} running via {py_exec}; 'erboard' not found on PATH",
        remediation=(
            "Ensure your Python/uv scripts directory is on PATH or run "
            "'uv tool install --reinstall --editable .'."
        ),
        details={
            "version": version,
            "erboard_bin": None,
            "python_executable": py_exec,
        },
    )


def _check_python_version() -> DoctorCheck:
    major, minor, micro = sys.version_info[:3]
    py_ver = f"{major}.{minor}.{micro}"
    if (3, 13) <= (major, minor) < (3, 14):
        return DoctorCheck(
            id="python_version",
            category="Runtime & Environment",
            name="Python Compatibility",
            status=CheckStatus.PASS,
            summary=f"Python {py_ver} (satisfies >=3.13,<3.14)",
            details={"version": py_ver, "supported": True},
        )
    if (major, minor) >= (3, 14):
        return DoctorCheck(
            id="python_version",
            category="Runtime & Environment",
            name="Python Compatibility",
            status=CheckStatus.WARN,
            summary=f"Python {py_ver} is newer than tested range (>=3.13,<3.14)",
            remediation=(
                "Use Python 3.13.x (e.g., 'uv python install 3.13') if you hit dependency issues."
            ),
            details={"version": py_ver, "supported": False},
        )
    return DoctorCheck(
        id="python_version",
        category="Runtime & Environment",
        name="Python Compatibility",
        status=CheckStatus.FAIL,
        summary=f"Python {py_ver} is unsupported (requires >=3.13,<3.14)",
        remediation="Install Python 3.13 (e.g., 'uv python install 3.13 && uv sync --group dev').",
        details={"version": py_ver, "supported": False},
    )


def _check_os_and_shell() -> tuple[DoctorCheck, str, str]:
    sys_name = platform.system()
    release = platform.release()
    machine = platform.machine()
    platform_str = f"{sys_name} {release} ({machine})".strip()
    detected_shell = detect_shell()
    check = DoctorCheck(
        id="os_and_shell",
        category="Runtime & Environment",
        name="OS & Shell",
        status=CheckStatus.INFO,
        summary=f"{platform_str} · shell: {detected_shell}",
        details={
            "system": sys_name,
            "release": release,
            "machine": machine,
            "shell": detected_shell,
        },
    )
    return check, platform_str, detected_shell


def _check_git_cli() -> DoctorCheck:
    git_bin = shutil.which("git")
    if not git_bin:
        return DoctorCheck(
            id="git_cli",
            category="Prerequisites",
            name="Git CLI",
            status=CheckStatus.WARN,
            summary="git executable not found on PATH",
            remediation=(
                "Install Git so repository metadata, .gitignore fidelity, "
                "and contributor attribution work properly."
            ),
            details={"installed": False},
        )

    scrubbed_git = scrub_home_path(git_bin)
    try:
        proc = subprocess.run(
            [git_bin, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
            shell=False,
        )
        version_out = (proc.stdout or "").strip()
        if proc.returncode == 0 and version_out:
            return DoctorCheck(
                id="git_cli",
                category="Prerequisites",
                name="Git CLI",
                status=CheckStatus.PASS,
                summary=f"{version_out} ({scrubbed_git})",
                details={"installed": True, "path": scrubbed_git, "version": version_out},
            )
        detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        return DoctorCheck(
            id="git_cli",
            category="Prerequisites",
            name="Git CLI",
            status=CheckStatus.WARN,
            summary=f"git check failed ({detail})",
            remediation=(
                "Verify your Git installation; repository metadata, .gitignore fidelity, "
                "and contributor attribution may be degraded."
            ),
            details={"installed": True, "path": scrubbed_git, "error": detail},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return DoctorCheck(
            id="git_cli",
            category="Prerequisites",
            name="Git CLI",
            status=CheckStatus.WARN,
            summary=f"git check failed: {exc}",
            remediation=(
                "Verify Git works from your terminal; repository metadata, .gitignore fidelity, "
                "and contributor attribution may be degraded."
            ),
            details={"installed": True, "path": scrubbed_git, "error": str(exc)},
        )


def _check_headless_browser() -> DoctorCheck:
    try:
        browser_bin = find_headless_browser_binary()
    except Exception:
        browser_bin = None

    if browser_bin:
        scrubbed_bin = scrub_home_path(browser_bin)
        return DoctorCheck(
            id="headless_browser",
            category="Prerequisites",
            name="Headless Browser (PDF Export)",
            status=CheckStatus.PASS,
            summary=f"Found {Path(browser_bin).name} ({scrubbed_bin})",
            details={"found": True, "binary": scrubbed_bin, "name": Path(browser_bin).name},
        )

    return DoctorCheck(
        id="headless_browser",
        category="Prerequisites",
        name="Headless Browser (PDF Export)",
        status=CheckStatus.INFO,
        summary="No Chromium/Chrome headless browser detected (optional)",
        remediation=(
            "HTML dashboards still work; browser Print-to-PDF remains available. "
            "Install Chromium/Chrome or set ERB_CHROME_BINARY for CLI PDF export."
        ),
        details={"found": False},
    )


def _check_erb_home_writable(erb_home: Path) -> DoctorCheck:
    display_path = scrub_home_path(str(erb_home))
    exists, writable, err = _probe_dir_writable(erb_home)
    if writable:
        state_note = "exists, writable" if exists else "not yet created, parent writable"
        return DoctorCheck(
            id="erb_home_writable",
            category="Configuration & Storage",
            name="ERBoard Home Directory",
            status=CheckStatus.PASS,
            summary=f"{display_path} ({state_note})",
            details={"path": display_path, "exists": exists, "writable": True},
        )

    return DoctorCheck(
        id="erb_home_writable",
        category="Configuration & Storage",
        name="ERBoard Home Directory",
        status=CheckStatus.FAIL,
        summary=f"{display_path} is not writable ({err or 'permission denied'})",
        remediation=(
            f"Ensure write permissions on {display_path} or set ERB_HOME to a writable directory."
        ),
        details={"path": display_path, "exists": exists, "writable": False, "error": err},
    )


def _check_env_files(cwd: Path) -> DoctorCheck:
    global_env = get_global_env_path()
    repo_erboard_env = cwd / ".erboard" / ".env"
    cwd_env = cwd / ".env"

    present: list[str] = []
    for label, candidate in (
        (scrub_home_path(str(global_env)), global_env),
        (scrub_home_path(str(repo_erboard_env)), repo_erboard_env),
        (scrub_home_path(str(cwd_env)), cwd_env),
    ):
        if candidate.is_file():
            present.append(label)

    precedence = "process env > ./.env > ~/.erboard/.env"
    if present:
        summary = f"Found {', '.join(present)} (precedence: {precedence})"
        status = CheckStatus.PASS
    else:
        summary = f"No .env files found (precedence: {precedence})"
        status = CheckStatus.INFO

    return DoctorCheck(
        id="env_files",
        category="Configuration & Storage",
        name="Environment Files (.env)",
        status=status,
        summary=summary,
        details={
            "global_env_exists": global_env.is_file(),
            "global_env_path": scrub_home_path(str(global_env)),
            "cwd_env_exists": cwd_env.is_file(),
            "cwd_env_path": scrub_home_path(str(cwd_env)),
            "repo_erboard_env_exists": repo_erboard_env.is_file(),
            "precedence": precedence,
        },
    )


def _check_storage_and_cache(erb_home: Path) -> list[DoctorCheck]:
    reports_dir = get_reports_root_dir()
    logs_dir = get_logs_root()
    reports_exists, reports_writable, reports_err = _probe_dir_writable(reports_dir)
    logs_exists, logs_writable, logs_err = _probe_dir_writable(logs_dir)

    project_count = 0
    if reports_dir.is_dir():
        try:
            project_count = len(list_available_projects(base_dir=reports_dir))
        except Exception:
            project_count = 0

    storage_issues: list[str] = []
    if not reports_writable:
        storage_issues.append(f"reports/ unwritable ({reports_err or 'permission denied'})")
    if not logs_writable:
        storage_issues.append(f"logs/ unwritable ({logs_err or 'permission denied'})")

    if storage_issues:
        storage_check = DoctorCheck(
            id="storage_subdirs",
            category="Configuration & Storage",
            name="Reports & Logs Storage",
            status=CheckStatus.FAIL,
            summary="; ".join(storage_issues),
            remediation=(
                f"Fix directory permissions under {scrub_home_path(str(erb_home))} "
                "or point ERB_HOME to a writable path."
            ),
            details={
                "reports_dir": scrub_home_path(str(reports_dir)),
                "reports_exists": reports_exists,
                "reports_writable": reports_writable,
                "logs_dir": scrub_home_path(str(logs_dir)),
                "logs_exists": logs_exists,
                "logs_writable": logs_writable,
                "saved_projects": project_count,
            },
        )
    else:
        reports_label = f"{project_count} saved project(s)" if reports_exists else "not yet created"
        logs_label = "ready" if logs_exists else "not yet created"
        storage_check = DoctorCheck(
            id="storage_subdirs",
            category="Configuration & Storage",
            name="Reports & Logs Storage",
            status=CheckStatus.PASS,
            summary=f"reports/ ({reports_label}), logs/ ({logs_label})",
            details={
                "reports_dir": scrub_home_path(str(reports_dir)),
                "reports_exists": reports_exists,
                "reports_writable": reports_writable,
                "logs_dir": scrub_home_path(str(logs_dir)),
                "logs_exists": logs_exists,
                "logs_writable": logs_writable,
                "saved_projects": project_count,
            },
        )

    user_vertex_locs = erb_home / "vertex_locations.json"
    packaged_vertex_locs = get_packaged_vertex_locations_path()
    has_vertex_locs = user_vertex_locs.is_file() or packaged_vertex_locs.is_file()

    completions_dir = _resolve_completions_dir()
    cached_catalogs = [name for name in _MODEL_CATALOG_FILES if (completions_dir / name).is_file()]

    if cached_catalogs:
        cache_status = CheckStatus.PASS
        cache_summary = (
            f"vertex_locations.json {'present' if has_vertex_locs else 'missing'}; "
            f"{len(cached_catalogs)}/{len(_MODEL_CATALOG_FILES)} model catalog(s) cached"
        )
        cache_remediation = None
    else:
        cache_status = CheckStatus.INFO
        cache_summary = (
            f"vertex_locations.json {'present (packaged)' if has_vertex_locs else 'missing'}; "
            "no cached model catalogs yet"
        )
        cache_remediation = "Run 'erboard models --refresh' to cache provider model catalogs."

    cache_check = DoctorCheck(
        id="cached_assets",
        category="Configuration & Storage",
        name="Cached Assets & Model Catalogs",
        status=cache_status,
        summary=cache_summary,
        remediation=cache_remediation,
        details={
            "vertex_locations_user": user_vertex_locs.is_file(),
            "vertex_locations_packaged": packaged_vertex_locs.is_file(),
            "cached_catalogs": cached_catalogs,
        },
    )

    return [storage_check, cache_check]


def _detect_active_provider(
    cli_provider: LLMProviderName | None,
) -> tuple[LLMProviderName | None, str, str | None]:
    """Resolve active provider without mutating state.

    Returns (provider_enum_or_none, provider_label, invalid_raw_env_value).
    """
    if cli_provider is not None:
        return cli_provider, cli_provider.value, None

    raw_env_provider = os.getenv("ERB_LLM_PROVIDER", "").strip()
    if raw_env_provider:
        try:
            parsed = LLMProviderName(raw_env_provider.lower())
            return parsed, parsed.value, None
        except ValueError:
            return None, raw_env_provider, raw_env_provider

    if os.getenv("ERB_GEMINI_API_KEY", "").strip():
        return LLMProviderName.GEMINI, LLMProviderName.GEMINI.value, None
    if (
        os.getenv("ERB_VERTEX_PROJECT", "").strip()
        or os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
        or os.getenv("ERB_VERTEX_API_KEY", "").strip()
    ):
        return LLMProviderName.VERTEX_AI, LLMProviderName.VERTEX_AI.value, None
    if os.getenv("ERB_OPENROUTER_API_KEY", "").strip():
        return LLMProviderName.OPENROUTER, LLMProviderName.OPENROUTER.value, None
    if os.getenv("ERB_OLLAMA_MODEL", "").strip() or os.getenv("ERB_OLLAMA_BASE_URL", "").strip():
        return LLMProviderName.OLLAMA, LLMProviderName.OLLAMA.value, None

    return LLMProviderName.GEMINI, LLMProviderName.GEMINI.value, None


def _check_gemini_auth(active_model: str) -> DoctorCheck:
    key = (get_provider_api_key(LLMProviderName.GEMINI) or "").strip()
    if key:
        masked = mask_key(key)
        src = get_env_source("ERB_GEMINI_API_KEY") or "ERB_GEMINI_API_KEY"
        return DoctorCheck(
            id="llm_auth",
            category="LLM Provider & Auth",
            name="Active Provider Auth (gemini)",
            status=CheckStatus.PASS,
            summary=f"API key {masked} configured (from {src}) · model: {active_model}",
            details={
                "provider": "gemini",
                "model": active_model,
                "masked_key": masked,
                "source": src,
            },
        )
    return DoctorCheck(
        id="llm_auth",
        category="LLM Provider & Auth",
        name="Active Provider Auth (gemini)",
        status=CheckStatus.FAIL,
        summary="Missing ERB_GEMINI_API_KEY for Google Gemini",
        remediation=(
            "Run 'erboard setup --provider gemini' or set 'export ERB_GEMINI_API_KEY=<KEY>'."
        ),
        details={"provider": "gemini", "model": active_model, "configured": False},
    )


def _check_vertex_auth(active_model: str, state: VertexAuthState) -> list[DoctorCheck]:
    checks: list[DoctorCheck] = []
    if state.mode == "adc_project":
        if state.adc_available:
            checks.append(
                DoctorCheck(
                    id="llm_auth",
                    category="LLM Provider & Auth",
                    name="Active Provider Auth (vertex-ai)",
                    status=CheckStatus.PASS,
                    summary=(
                        f"ADC project '{state.project}' @ {state.location} "
                        f"(from {state.project_source}, ADC valid) · model: {active_model}"
                    ),
                    details={
                        "provider": "vertex-ai",
                        "mode": state.mode,
                        "project": state.project,
                        "location": state.location,
                        "adc_available": True,
                        "model": active_model,
                    },
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    id="llm_auth",
                    category="LLM Provider & Auth",
                    name="Active Provider Auth (vertex-ai)",
                    status=CheckStatus.WARN,
                    summary=(
                        f"ADC project '{state.project}' @ {state.location} configured "
                        f"(from {state.project_source}), but ADC credentials not found"
                    ),
                    remediation="Run 'gcloud auth application-default login' to configure ADC.",
                    details={
                        "provider": "vertex-ai",
                        "mode": state.mode,
                        "project": state.project,
                        "location": state.location,
                        "adc_available": False,
                        "model": active_model,
                    },
                )
            )
    elif state.mode == "express_key":
        key = (get_provider_api_key(LLMProviderName.VERTEX_AI) or "").strip()
        masked = mask_key(key)
        src = state.key_source or "ERB_VERTEX_API_KEY"
        checks.append(
            DoctorCheck(
                id="llm_auth",
                category="LLM Provider & Auth",
                name="Active Provider Auth (vertex-ai)",
                status=CheckStatus.PASS,
                summary=(
                    f"Express API key {masked} configured (from {src}, "
                    f"location: {state.location}) · model: {active_model}"
                ),
                details={
                    "provider": "vertex-ai",
                    "mode": state.mode,
                    "masked_key": masked,
                    "source": src,
                    "location": state.location,
                    "model": active_model,
                },
            )
        )
    else:
        gcloud_str = "installed" if state.gcloud_installed else "not found"
        adc_str = "found" if state.adc_available else "not found"
        hint_str = state.gcloud_project_hint or "none"
        checks.append(
            DoctorCheck(
                id="llm_auth",
                category="LLM Provider & Auth",
                name="Active Provider Auth (vertex-ai)",
                status=CheckStatus.FAIL,
                summary=(
                    f"Vertex AI not configured (gcloud: {gcloud_str}, ADC: {adc_str}, "
                    f"gcloud default project: {hint_str})"
                ),
                remediation=(
                    "Run 'erboard setup --provider vertex-ai', or configure "
                    "ERB_VERTEX_PROJECT (with 'gcloud auth application-default login') "
                    "or ERB_VERTEX_API_KEY."
                ),
                details={
                    "provider": "vertex-ai",
                    "mode": "none",
                    "gcloud_installed": state.gcloud_installed,
                    "adc_available": state.adc_available,
                    "gcloud_project_hint": state.gcloud_project_hint,
                    "model": active_model,
                },
            )
        )

    if state.ignored_gemini_key:
        checks.append(
            DoctorCheck(
                id="vertex_ignored_gemini_key",
                category="LLM Provider & Auth",
                name="Vertex AI Key Precedence",
                status=CheckStatus.WARN,
                summary=(
                    "ERB_GEMINI_API_KEY is set, but Google AI Studio keys are never used "
                    "with Vertex AI"
                ),
                remediation="Use ERB_VERTEX_PROJECT (ADC) or ERB_VERTEX_API_KEY for Vertex AI.",
            )
        )

    if state.mode == "adc_project" and state.key_source:
        checks.append(
            DoctorCheck(
                id="vertex_project_overrides_key",
                category="LLM Provider & Auth",
                name="Vertex AI Mode Precedence",
                status=CheckStatus.WARN,
                summary=(
                    f"Both Vertex project ({state.project_source}) and API key "
                    f"({state.key_source}) are set; ADC project mode takes precedence"
                ),
                remediation="Unset ERB_VERTEX_API_KEY or ERB_VERTEX_PROJECT to avoid ambiguity.",
            )
        )

    return checks


def _check_openrouter_auth(active_model: str, *, cli_zdr: bool) -> list[DoctorCheck]:
    checks: list[DoctorCheck] = []
    key = (get_provider_api_key(LLMProviderName.OPENROUTER) or "").strip()

    zdr_error: str | None = None
    try:
        effective_zdr = bool(cli_zdr or get_openrouter_zdr())
    except LLMConfigurationError as exc:
        effective_zdr = bool(cli_zdr)
        zdr_error = str(exc)

    if key:
        masked = mask_key(key)
        src = get_env_source("ERB_OPENROUTER_API_KEY") or "ERB_OPENROUTER_API_KEY"
        zdr_label = " [ZDR enforced]" if effective_zdr else ""
        checks.append(
            DoctorCheck(
                id="llm_auth",
                category="LLM Provider & Auth",
                name="Active Provider Auth (openrouter)",
                status=CheckStatus.PASS,
                summary=(
                    f"API key {masked} configured (from {src}){zdr_label} · model: {active_model}"
                ),
                details={
                    "provider": "openrouter",
                    "model": active_model,
                    "masked_key": masked,
                    "source": src,
                    "zdr": effective_zdr,
                },
            )
        )
    else:
        checks.append(
            DoctorCheck(
                id="llm_auth",
                category="LLM Provider & Auth",
                name="Active Provider Auth (openrouter)",
                status=CheckStatus.FAIL,
                summary="Missing ERB_OPENROUTER_API_KEY for OpenRouter",
                remediation=(
                    "Run 'erboard setup --provider openrouter' or set "
                    "'export ERB_OPENROUTER_API_KEY=<KEY>'."
                ),
                details={
                    "provider": "openrouter",
                    "model": active_model,
                    "configured": False,
                    "zdr": effective_zdr,
                },
            )
        )

    if zdr_error is not None:
        checks.append(
            DoctorCheck(
                id="openrouter_zdr",
                category="LLM Provider & Auth",
                name="OpenRouter ZDR Policy",
                status=CheckStatus.FAIL,
                summary=zdr_error,
                remediation="Set ERB_OPENROUTER_ZDR to true/false or 1/0.",
            )
        )
    elif effective_zdr:
        if is_free_openrouter_model(active_model):
            checks.append(
                DoctorCheck(
                    id="openrouter_zdr",
                    category="LLM Provider & Auth",
                    name="OpenRouter ZDR Policy",
                    status=CheckStatus.FAIL,
                    summary=(
                        f"OpenRouter ZDR (--zdr) cannot be used with free model '{active_model}'"
                    ),
                    remediation=(
                        "Specify a paid ZDR-compatible model via '--model <model>' "
                        "(e.g., 'google/gemini-3.5-flash-lite' or 'anthropic/claude-sonnet-5.5')."
                    ),
                    details={"model": active_model, "zdr": True, "compatible": False},
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    id="openrouter_zdr",
                    category="LLM Provider & Auth",
                    name="OpenRouter ZDR Policy",
                    status=CheckStatus.PASS,
                    summary=f"ZDR enforced with compatible model '{active_model}'",
                    details={"model": active_model, "zdr": True, "compatible": True},
                )
            )

    return checks


def _check_ollama_auth(active_model: str) -> DoctorCheck:
    base_url = (
        get_provider_base_url(LLMProviderName.OLLAMA)
        or DEFAULT_BASE_URLS[LLMProviderName.OLLAMA]
        or "http://localhost:11434"
    )
    is_cloud = is_ollama_cloud_model(active_model)
    parsed = urlparse(base_url if "://" in base_url else f"http://{base_url}")
    host = (parsed.hostname or "localhost").lower()
    is_local_host = host in {"localhost", "127.0.0.1", "::1"}

    ollama_key = (os.getenv("OLLAMA_API_KEY") or os.getenv("ERB_OLLAMA_API_KEY") or "").strip()
    ollama_bin = shutil.which("ollama")
    mode_label = "cloud" if is_cloud else "local"

    if ollama_key:
        key_var = (
            "OLLAMA_API_KEY" if os.getenv("OLLAMA_API_KEY", "").strip() else "ERB_OLLAMA_API_KEY"
        )
        src = get_env_source(key_var) or key_var
        masked = mask_key(ollama_key)
        return DoctorCheck(
            id="llm_auth",
            category="LLM Provider & Auth",
            name="Active Provider Auth (ollama)",
            status=CheckStatus.PASS,
            summary=(
                f"Endpoint {base_url} ({mode_label}) · API key {masked} (from {src}) "
                f"· model: {active_model}"
            ),
            details={
                "provider": "ollama",
                "base_url": base_url,
                "mode": mode_label,
                "model": active_model,
                "masked_key": masked,
                "source": src,
                "ollama_bin": scrub_home_path(ollama_bin) if ollama_bin else None,
            },
        )

    if ollama_bin or not is_local_host:
        bin_note = f"CLI at {scrub_home_path(ollama_bin)}" if ollama_bin else "remote endpoint"
        return DoctorCheck(
            id="llm_auth",
            category="LLM Provider & Auth",
            name="Active Provider Auth (ollama)",
            status=CheckStatus.PASS,
            summary=f"Endpoint {base_url} ({mode_label}, {bin_note}) · model: {active_model}",
            details={
                "provider": "ollama",
                "base_url": base_url,
                "mode": mode_label,
                "model": active_model,
                "ollama_bin": scrub_home_path(ollama_bin) if ollama_bin else None,
            },
        )

    return DoctorCheck(
        id="llm_auth",
        category="LLM Provider & Auth",
        name="Active Provider Auth (ollama)",
        status=CheckStatus.WARN,
        summary=f"'ollama' binary not found on PATH for local endpoint {base_url}",
        remediation=(
            "Install Ollama (https://ollama.ai/) and verify 'ollama' is on PATH, "
            "or set ERB_OLLAMA_BASE_URL to a remote Ollama server."
        ),
        details={
            "provider": "ollama",
            "base_url": base_url,
            "mode": mode_label,
            "model": active_model,
            "ollama_bin": None,
        },
    )


def _check_all_providers_overview(vertex_state: VertexAuthState) -> DoctorCheck:
    gemini_key = (get_provider_api_key(LLMProviderName.GEMINI) or "").strip()
    openrouter_key = (get_provider_api_key(LLMProviderName.OPENROUTER) or "").strip()
    vertex_key = (get_provider_api_key(LLMProviderName.VERTEX_AI) or "").strip()
    ollama_key = (os.getenv("OLLAMA_API_KEY") or os.getenv("ERB_OLLAMA_API_KEY") or "").strip()
    ollama_bin = shutil.which("ollama")
    ollama_url = os.getenv("ERB_OLLAMA_BASE_URL", "").strip()
    ollama_model = os.getenv("ERB_OLLAMA_MODEL", "").strip()

    providers: dict[str, dict[str, Any]] = {}

    if gemini_key:
        providers["gemini"] = {
            "ready": True,
            "masked_key": mask_key(gemini_key),
            "source": get_env_source("ERB_GEMINI_API_KEY") or "ERB_GEMINI_API_KEY",
        }
    else:
        providers["gemini"] = {"ready": False}

    if vertex_state.mode == "adc_project" and vertex_state.adc_available:
        providers["vertex-ai"] = {
            "ready": True,
            "mode": "adc_project",
            "project": vertex_state.project,
            "location": vertex_state.location,
            "source": vertex_state.project_source,
        }
    elif vertex_state.mode == "express_key" and vertex_key:
        providers["vertex-ai"] = {
            "ready": True,
            "mode": "express_key",
            "masked_key": mask_key(vertex_key),
            "source": vertex_state.key_source or "ERB_VERTEX_API_KEY",
        }
    else:
        providers["vertex-ai"] = {
            "ready": False,
            "mode": vertex_state.mode,
        }

    if openrouter_key:
        providers["openrouter"] = {
            "ready": True,
            "masked_key": mask_key(openrouter_key),
            "source": get_env_source("ERB_OPENROUTER_API_KEY") or "ERB_OPENROUTER_API_KEY",
        }
    else:
        providers["openrouter"] = {"ready": False}

    if ollama_key or ollama_bin or ollama_url or ollama_model:
        ollama_info: dict[str, Any] = {
            "ready": True,
            "base_url": ollama_url or DEFAULT_BASE_URLS[LLMProviderName.OLLAMA],
        }
        if ollama_key:
            ollama_info["masked_key"] = mask_key(ollama_key)
        providers["ollama"] = ollama_info
    else:
        providers["ollama"] = {"ready": False}

    ready_names = [name for name, info in providers.items() if info["ready"]]
    unready_names = [name for name, info in providers.items() if not info["ready"]]
    ready_str = ", ".join(ready_names) if ready_names else "none"
    unready_str = ", ".join(unready_names) if unready_names else "none"

    return DoctorCheck(
        id="providers_overview",
        category="LLM Provider & Auth",
        name="Configured Providers Overview",
        status=CheckStatus.INFO,
        summary=f"Ready: {ready_str} | Not configured: {unready_str}",
        details={"providers": providers},
    )


def _check_shell_completion(detected_shell: str) -> DoctorCheck:
    home_dir = _resolve_home_dir()
    completions_dir = _resolve_completions_dir()

    script_exists = False
    hook_installed = False
    checked_paths: list[str] = []

    if detected_shell == "bash":
        script_path = completions_dir / "erboard.bash"
        rc_path = home_dir / ".bashrc"
        script_exists = script_path.is_file()
        hook_installed = _file_has_completion_hook(rc_path, "erboard.bash")
        checked_paths = [scrub_home_path(str(script_path)), scrub_home_path(str(rc_path))]
    elif detected_shell == "zsh":
        script_path = completions_dir / "erboard.zsh"
        rc_path = home_dir / ".zshrc"
        script_exists = script_path.is_file()
        hook_installed = _file_has_completion_hook(rc_path, "erboard.zsh")
        checked_paths = [scrub_home_path(str(script_path)), scrub_home_path(str(rc_path))]
    elif detected_shell == "fish":
        erb_script = completions_dir / "erboard.fish"
        fish_autoload = home_dir / ".config" / "fish" / "completions" / "erboard.fish"
        fish_config = home_dir / ".config" / "fish" / "config.fish"
        script_exists = erb_script.is_file() or fish_autoload.is_file()
        hook_installed = fish_autoload.is_file() or _file_has_completion_hook(
            fish_config, "erboard.fish"
        )
        checked_paths = [
            scrub_home_path(str(erb_script)),
            scrub_home_path(str(fish_autoload)),
        ]
    elif detected_shell == "powershell":
        script_path = completions_dir / "erboard.ps1"
        profile_paths = get_powershell_profile_paths(home_dir)
        script_exists = script_path.is_file()
        hook_installed = any(
            _file_has_completion_hook(profile_path, "erboard.ps1") for profile_path in profile_paths
        )
        checked_paths = [
            scrub_home_path(str(script_path)),
            *[scrub_home_path(str(p)) for p in profile_paths],
        ]

    if script_exists and hook_installed:
        return DoctorCheck(
            id="shell_completion",
            category="Shell Integration",
            name=f"Shell Autocomplete ({detected_shell})",
            status=CheckStatus.PASS,
            summary=f"Autocomplete script and {detected_shell} profile hook installed",
            details={
                "shell": detected_shell,
                "script_exists": True,
                "hook_installed": True,
                "paths": checked_paths,
            },
        )

    if script_exists or hook_installed:
        state_desc = (
            "script present, profile hook missing"
            if script_exists
            else "hook present, script missing"
        )
    else:
        state_desc = "not installed"

    return DoctorCheck(
        id="shell_completion",
        category="Shell Integration",
        name=f"Shell Autocomplete ({detected_shell})",
        status=CheckStatus.WARN,
        summary=f"{detected_shell} autocomplete {state_desc}",
        remediation=(
            f"Run 'erboard completion install {detected_shell}' to enable shell autocomplete."
        ),
        details={
            "shell": detected_shell,
            "script_exists": script_exists,
            "hook_installed": hook_installed,
            "paths": checked_paths,
        },
    )


def run_doctor(
    *,
    provider: LLMProviderName | None = None,
    model: str | None = None,
    zdr: bool = False,
    cwd: Path | None = None,
) -> DoctorReport:
    """Execute offline ERBoard environment, storage, auth, and shell diagnostics."""
    from erboard import __version__

    working_dir = cwd if cwd is not None else Path.cwd()
    load_layered_env(working_dir)

    resolved_provider, provider_label, invalid_env_provider = _detect_active_provider(provider)

    if zdr and resolved_provider is not None and resolved_provider != LLMProviderName.OPENROUTER:
        raise LLMConfigurationError(_NON_OPENROUTER_ZDR_ERROR)

    if resolved_provider is not None:
        active_model = model or get_provider_model(resolved_provider)
    else:
        active_model = model or DEFAULT_MODELS[LLMProviderName.GEMINI]

    checks: list[DoctorCheck] = []

    # 1. Runtime & Environment
    checks.append(_check_erboard_executable(__version__))
    checks.append(_check_python_version())
    os_check, platform_str, detected_shell = _check_os_and_shell()
    checks.append(os_check)

    # 2. Prerequisites
    checks.append(_check_git_cli())
    checks.append(_check_headless_browser())

    # 3. Configuration & Storage
    erb_home = get_erb_home()
    checks.append(_check_erb_home_writable(erb_home))
    checks.append(_check_env_files(working_dir))
    checks.extend(_check_storage_and_cache(erb_home))

    # 4. LLM Provider & Auth
    vertex_state = resolve_vertex_auth()
    if invalid_env_provider is not None:
        checks.append(
            DoctorCheck(
                id="llm_auth",
                category="LLM Provider & Auth",
                name=f"Active Provider Auth ({invalid_env_provider})",
                status=CheckStatus.FAIL,
                summary=f"Invalid ERB_LLM_PROVIDER '{invalid_env_provider}'",
                remediation=(
                    "Run 'erboard setup' or set ERB_LLM_PROVIDER to one of: "
                    "gemini, vertex-ai, openrouter, ollama."
                ),
                details={"provider": invalid_env_provider, "valid": False},
            )
        )
    elif resolved_provider == LLMProviderName.GEMINI:
        checks.append(_check_gemini_auth(active_model))
    elif resolved_provider == LLMProviderName.VERTEX_AI:
        checks.extend(_check_vertex_auth(active_model, vertex_state))
    elif resolved_provider == LLMProviderName.OPENROUTER:
        checks.extend(_check_openrouter_auth(active_model, cli_zdr=zdr))
    elif resolved_provider == LLMProviderName.OLLAMA:
        checks.append(_check_ollama_auth(active_model))

    checks.append(_check_all_providers_overview(vertex_state))

    # 5. Shell Integration
    checks.append(_check_shell_completion(detected_shell))

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    return DoctorReport(
        erboard_version=__version__,
        platform=platform_str,
        python_version=py_ver,
        active_provider=provider_label,
        active_model=active_model,
        checks=checks,
    )
