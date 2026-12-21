from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from erboard.llm.providers.ollama import is_ollama_cloud_model

if TYPE_CHECKING:
    from erboard.llm.config import LLMConfig


@dataclass(frozen=True)
class VertexAuthState:
    mode: Literal["adc_project", "express_key", "none"]
    project: str | None
    project_source: str | None  # "--vertex-project" | "ERB_VERTEX_PROJECT" | ...
    location: str  # default "global"
    location_source: str | None
    key_source: str | None  # "--api-key" | "ERB_VERTEX_API_KEY" | None
    ignored_gemini_key: bool  # ERB_GEMINI_API_KEY is set while Vertex is requested
    adc_available: bool  # google.auth.default(...) succeeds; catch ALL exceptions
    gcloud_installed: bool  # shutil.which("gcloud")
    gcloud_project_hint: str | None  # `gcloud config get-value project`, timeout=3s


def mask_key(key: str | None) -> str:
    """Mask key preserving last 4 characters and AQ. prefix if present.

    Examples:
    - 'AQ.12345678abcd' -> 'AQ.…abcd'
    - 'AIzaSy1234abcd' -> '…abcd'
    - 'abcd' -> '…abcd'
    """
    if not key:
        return ""
    if key.startswith("AQ."):
        last4 = key[-4:] if len(key) >= 4 else key
        return f"AQ.…{last4}"
    last4 = key[-4:] if len(key) >= 4 else key
    return f"…{last4}"


def check_adc_available() -> bool:
    """Check whether Google Application Default Credentials (ADC) are available."""
    try:
        import google.auth

        # Set NO_GCE_CHECK="true" temporarily if unset to prevent non-GCP environments
        # from stalling for 12 seconds attempting to connect to 169.254.169.254.
        prev = os.environ.get("NO_GCE_CHECK")
        if prev is None:
            os.environ["NO_GCE_CHECK"] = "true"
        try:
            _, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            return True
        finally:
            if prev is None:
                os.environ.pop("NO_GCE_CHECK", None)
            else:
                os.environ["NO_GCE_CHECK"] = prev
    except Exception:
        return False


def get_gcloud_project_hint() -> str | None:
    """Query gcloud config get-value project without shell, with 3s timeout."""
    if not shutil.which("gcloud"):
        return None
    try:
        proc = subprocess.run(
            ["gcloud", "config", "get-value", "project"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
            shell=False,
        )
        if proc.returncode == 0:
            val = (proc.stdout or "").strip()
            if val and val != "(unset)":
                return val
    except Exception:
        return None
    return None


def resolve_vertex_auth(
    config: LLMConfig | None = None,
    **kwargs: Any,
) -> VertexAuthState:
    """Resolve Vertex AI authentication credentials strictly.

    Project present (flag > ERB_VERTEX_PROJECT > GOOGLE_CLOUD_PROJECT) => adc_project, api_key=None.
    Else key from --api-key or ERB_VERTEX_API_KEY => express_key.
    Else => none.
    ERB_GEMINI_API_KEY is NEVER used for Vertex AI.
    """
    from erboard.llm.settings import get_env_source

    # 1. Project resolution
    env_erb_project = os.getenv("ERB_VERTEX_PROJECT", "").strip()
    env_gcp_project = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
    project_from_cli = kwargs.get("project_from_cli")

    flag_project = (
        getattr(config, "vertex_project", None)
        or kwargs.get("vertex_project")
        or kwargs.get("project")
    )
    flag_project_str = (
        str(flag_project).strip() if flag_project and str(flag_project).strip() else None
    )
    project: str | None = None
    project_source: str | None = None

    if flag_project_str:
        project = flag_project_str
        if project_from_cli is True:
            project_source = "--vertex-project"
        elif env_erb_project and flag_project_str == env_erb_project:
            project_source = get_env_source("ERB_VERTEX_PROJECT") or "ERB_VERTEX_PROJECT"
        elif env_gcp_project and flag_project_str == env_gcp_project:
            project_source = get_env_source("GOOGLE_CLOUD_PROJECT") or "GOOGLE_CLOUD_PROJECT"
        else:
            project_source = "--vertex-project"
    elif env_erb_project:
        project = env_erb_project
        project_source = get_env_source("ERB_VERTEX_PROJECT") or "ERB_VERTEX_PROJECT"
    elif env_gcp_project:
        project = env_gcp_project
        project_source = get_env_source("GOOGLE_CLOUD_PROJECT") or "GOOGLE_CLOUD_PROJECT"

    # 2. Location resolution
    env_erb_location = os.getenv("ERB_VERTEX_LOCATION", "").strip()
    env_gcp_location = os.getenv("GOOGLE_CLOUD_LOCATION", "").strip()
    location_from_cli = kwargs.get("location_from_cli")

    flag_location = (
        getattr(config, "vertex_location", None)
        or kwargs.get("vertex_location")
        or kwargs.get("location")
    )
    flag_location_str = (
        str(flag_location).strip() if flag_location and str(flag_location).strip() else None
    )
    location = "global"
    location_source: str | None = None

    if flag_location_str:
        location = flag_location_str
        if location_from_cli is True:
            location_source = "--vertex-location"
        elif env_erb_location and flag_location_str == env_erb_location:
            location_source = get_env_source("ERB_VERTEX_LOCATION") or "ERB_VERTEX_LOCATION"
        elif env_gcp_location and flag_location_str == env_gcp_location:
            location_source = get_env_source("GOOGLE_CLOUD_LOCATION") or "GOOGLE_CLOUD_LOCATION"
        elif location_from_cli is False and flag_location_str == "global":
            location_source = "default"
        else:
            location_source = "--vertex-location"
    elif env_erb_location:
        location = env_erb_location
        location_source = get_env_source("ERB_VERTEX_LOCATION") or "ERB_VERTEX_LOCATION"
    elif env_gcp_location:
        location = env_gcp_location
        location_source = get_env_source("GOOGLE_CLOUD_LOCATION") or "GOOGLE_CLOUD_LOCATION"
    else:
        location_source = "default"

    # 3. Key resolution
    env_vertex_key = os.getenv("ERB_VERTEX_API_KEY", "").strip()
    key_from_cli = kwargs.get("key_from_cli")
    flag_key = getattr(config, "api_key", None) or kwargs.get("api_key")
    flag_key_str = str(flag_key).strip() if flag_key and str(flag_key).strip() else None
    key: str | None = None
    key_source: str | None = None

    if flag_key_str:
        key = flag_key_str
        if key_from_cli is True:
            key_source = "--api-key"
        elif env_vertex_key and flag_key_str == env_vertex_key:
            key_source = get_env_source("ERB_VERTEX_API_KEY") or "ERB_VERTEX_API_KEY"
        else:
            key_source = "--api-key"
    elif env_vertex_key:
        key = env_vertex_key
        key_source = get_env_source("ERB_VERTEX_API_KEY") or "ERB_VERTEX_API_KEY"

    ignored_gemini_key = bool(
        os.getenv("ERB_GEMINI_API_KEY") and os.getenv("ERB_GEMINI_API_KEY", "").strip()
    )

    gcloud_installed = shutil.which("gcloud") is not None
    adc_available = check_adc_available()
    gcloud_project_hint = get_gcloud_project_hint()

    if project:
        # Project present => Mode A (ADC). api_key is None.
        return VertexAuthState(
            mode="adc_project",
            project=project,
            project_source=project_source,
            location=location,
            location_source=location_source,
            key_source=key_source,  # Preserved for diagnostic noting if key was also passed
            ignored_gemini_key=ignored_gemini_key,
            adc_available=adc_available,
            gcloud_installed=gcloud_installed,
            gcloud_project_hint=gcloud_project_hint,
        )

    if key:
        return VertexAuthState(
            mode="express_key",
            project=None,
            project_source=None,
            location=location,
            location_source=location_source,
            key_source=key_source,
            ignored_gemini_key=ignored_gemini_key,
            adc_available=adc_available,
            gcloud_installed=gcloud_installed,
            gcloud_project_hint=gcloud_project_hint,
        )

    return VertexAuthState(
        mode="none",
        project=None,
        project_source=None,
        location=location,
        location_source=location_source,
        key_source=None,
        ignored_gemini_key=ignored_gemini_key,
        adc_available=adc_available,
        gcloud_installed=gcloud_installed,
        gcloud_project_hint=gcloud_project_hint,
    )


def _format_source_phrase(source: str | None) -> str:
    """Format a credential or config source without exposing sensitive values."""
    if not source:
        return "configured"
    if source.endswith(".env"):
        return f"configured in {source}"
    return f"configured via {source}"


def format_auth_line(
    provider: str,
    config: LLMConfig | None = None,
    **kwargs: Any,
) -> str:
    """Format the one-line credential summary shown before review execution.

    Examples:
    Auth: Vertex AI · ADC project configured in ~/.erboard/.env @ global
    Auth: Vertex AI · ADC project configured via ERB_VERTEX_PROJECT @ global
    Auth: Vertex AI · Express key configured via ERB_VERTEX_API_KEY
    Auth: Gemini · API key configured in ~/.erboard/.env
    Auth: OpenRouter · API key configured via ERB_OPENROUTER_API_KEY
    Auth: Ollama · local (no credential)
    """
    from erboard.llm.config import LLMProviderName
    from erboard.llm.settings import get_env_source

    prov_str = str(provider).lower().replace("_", "-")

    if prov_str in (
        LLMProviderName.VERTEX_AI.value,
        "vertex-ai",
        "vertex",
        "vertexai",
    ):
        state = resolve_vertex_auth(config, **kwargs)
        if state.mode == "adc_project":
            source_phrase = _format_source_phrase(state.project_source)
            suffix = ""
            if state.location_source == "--vertex-location":
                suffix = " (location from --vertex-location)"
            if state.key_source:
                suffix = f"{suffix} · API key ignored"
            return f"Auth: Vertex AI · ADC project {source_phrase} @ {state.location}{suffix}"

        if state.mode == "express_key":
            src = state.key_source or "ERB_VERTEX_API_KEY"
            return f"Auth: Vertex AI · Express key {_format_source_phrase(src)}"

        return "Auth: Vertex AI · not configured"

    if prov_str in (LLMProviderName.GEMINI.value, "gemini"):
        passed_key = getattr(config, "api_key", None) or kwargs.get("api_key")
        passed_key_str = str(passed_key).strip() if passed_key and str(passed_key).strip() else None
        env_key = os.getenv("ERB_GEMINI_API_KEY", "").strip()
        if passed_key_str and passed_key_str != env_key:
            src = "--api-key"
        else:
            src = get_env_source("ERB_GEMINI_API_KEY") or "ERB_GEMINI_API_KEY"
        return f"Auth: Gemini · API key {_format_source_phrase(src)}"

    if prov_str in (LLMProviderName.OPENROUTER.value, "openrouter"):
        passed_key = getattr(config, "api_key", None) or kwargs.get("api_key")
        passed_key_str = str(passed_key).strip() if passed_key and str(passed_key).strip() else None
        env_key = os.getenv("ERB_OPENROUTER_API_KEY", "").strip()
        if passed_key_str and passed_key_str != env_key:
            src = "--api-key"
        else:
            src = get_env_source("ERB_OPENROUTER_API_KEY") or "ERB_OPENROUTER_API_KEY"
        is_zdr = bool(
            getattr(config, "openrouter_zdr", None) is True
            or kwargs.get("openrouter_zdr") is True
            or kwargs.get("zdr") is True
        )
        zdr_label = " (ZDR enforced)" if is_zdr else ""
        return f"Auth: OpenRouter{zdr_label} · API key {_format_source_phrase(src)}"

    if prov_str in (LLMProviderName.OLLAMA.value, "ollama"):
        passed_key = getattr(config, "api_key", None) or kwargs.get("api_key")
        passed_key_str = str(passed_key).strip() if passed_key and str(passed_key).strip() else None
        env_ollama_key = os.getenv("OLLAMA_API_KEY", "").strip()
        env_erb_ollama_key = os.getenv("ERB_OLLAMA_API_KEY", "").strip()
        if passed_key_str or env_ollama_key or env_erb_ollama_key:
            if passed_key_str and passed_key_str not in (env_ollama_key, env_erb_ollama_key):
                src = "--api-key"
            elif env_ollama_key and (not passed_key_str or passed_key_str == env_ollama_key):
                src = get_env_source("OLLAMA_API_KEY") or "OLLAMA_API_KEY"
            else:
                src = get_env_source("ERB_OLLAMA_API_KEY") or "ERB_OLLAMA_API_KEY"
            return f"Auth: Ollama · API key {_format_source_phrase(src)}"

        model_name = getattr(config, "model", None) or kwargs.get("model")
        if is_ollama_cloud_model(model_name):
            return "Auth: Ollama · cloud session (via ollama signin)"
        return "Auth: Ollama · local (no credential)"

    return f"Auth: {provider} · unknown"


def format_vertex_unconfigured_panel(
    state: VertexAuthState,
    target_repo: str | None = None,
) -> str:
    """Format guidance panel when Vertex AI has no credentials configured."""
    lines = [
        "✗ Vertex AI is not configured",
        "Checked: --vertex-project, ERB_VERTEX_PROJECT, GOOGLE_CLOUD_PROJECT, "
        "--api-key, ERB_VERTEX_API_KEY, <repo>/.env, ~/.erboard/.env",
    ]
    if state.ignored_gemini_key:
        lines.append(
            "Note: ERB_GEMINI_API_KEY is set, but it is a Google AI Studio key "
            "and is never used with --vertex-ai."
        )
    gcloud_str = "installed" if state.gcloud_installed else "not found"
    adc_str = "found" if state.adc_available else "not found"
    hint_str = state.gcloud_project_hint if state.gcloud_project_hint else "none"
    lines.append(
        f"Detected: gcloud {gcloud_str} · ADC {adc_str} · gcloud default project: {hint_str}"
    )
    lines.append("")
    lines.append("Method 1 — Project + gcloud login (recommended)")
    adc_note = "            (skip if ADC already found)" if state.adc_available else ""
    lines.append(f"  1. gcloud auth application-default login{adc_note}")
    proj_hint = state.gcloud_project_hint or "<PROJECT_ID or detected hint>"
    lines.append(f"  2. gcloud services enable aiplatform.googleapis.com --project {proj_hint}")
    lines.append(
        "  3. erboard setup --provider vertex-ai --vertex-project <PROJECT_ID> "
        "--vertex-location global --non-interactive\n"
        "     or: export ERB_VERTEX_PROJECT=<PROJECT_ID> ERB_VERTEX_LOCATION=global\n"
        "     or: erboard review . --vertex-ai --vertex-project <PROJECT_ID> "
        "--vertex-location global"
    )
    lines.append("")
    lines.append("Method 2 — Vertex AI API key (Express mode)")
    lines.append(
        "  1. Create a key: https://console.cloud.google.com/apis/credentials  "
        '(Vertex Express keys start with "AQ.")'
    )
    lines.append(
        '  2. erboard setup --provider vertex-ai --api-key "<KEY>" --non-interactive\n'
        "     or: export ERB_VERTEX_API_KEY=<KEY>"
    )
    lines.append(
        '  3. The key\'s project must have the Vertex AI ("Agent Platform") API enabled, '
        "and the key must not be restricted away from aiplatform.googleapis.com."
    )
    lines.append(
        "  Do not set a project ID together with a key (project mode wins and ignores the key)."
    )
    return "\n".join(lines)


@dataclass(frozen=True)
class VertexErrorExplanation:
    error_type: Literal[
        "service_disabled",
        "api_key_service_blocked",
        "api_key_invalid",
        "billing_or_region_restricted",
        "permission_denied_iam",
        "model_or_location_not_found",
    ]
    http_code: int | None
    status: str | None
    reason: str | None
    service: str | None
    consumer: str | None
    activation_url: str | None
    message: str | None
    raw_details: Any = None

    def render(
        self,
        state: VertexAuthState | None = None,
        debug: bool = False,
    ) -> str:
        """Render actionable explanation message."""
        return format_vertex_error_panel(self, state=state, debug=debug)


def explain_vertex_error(
    exc: Exception | str,
    state: VertexAuthState | None = None,
) -> VertexErrorExplanation | None:
    """Parse and explain Google Cloud Vertex AI API failures.

    Extracts HTTP code, status, reason, service, consumer, activationUrl, and message.
    Returns VertexErrorExplanation or None if unrecognized.
    """
    import ast
    import json
    import re

    raw_text = str(exc)
    text_lower = raw_text.lower()
    if "ollama" in text_lower or "openrouter" in text_lower:
        return None
    code: int | None = None
    status: str | None = None
    details: Any = None
    message: str | None = None

    if isinstance(exc, Exception):
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        status = getattr(exc, "status", None)
        details = getattr(exc, "details", None)
        message = getattr(exc, "message", None)
        if code is None and hasattr(exc, "__cause__") and exc.__cause__:
            cause = exc.__cause__
            code = getattr(cause, "code", None) or getattr(cause, "status_code", None)
            status = getattr(cause, "status", None)
            details = getattr(cause, "details", None)
            message = getattr(cause, "message", None)

    # Fallback extraction from string using ast/json
    if details is None and "{" in raw_text:
        match = re.search(r"(\{.*\})", raw_text, re.DOTALL)
        if match:
            candidate = match.group(1)
            try:
                details = json.loads(candidate)
            except Exception:
                try:
                    details = ast.literal_eval(candidate)
                except Exception:
                    details = None

    reason: str | None = None
    service: str | None = None
    consumer: str | None = None
    activation_url: str | None = None

    if isinstance(details, dict):
        err_obj = details.get("error", details)
        if isinstance(err_obj, dict):
            code = code or err_obj.get("code")
            status = status or err_obj.get("status")
            message = message or err_obj.get("message")
            raw_inner_details = err_obj.get("details", [])
            if isinstance(raw_inner_details, list):
                for item in raw_inner_details:
                    if isinstance(item, dict):
                        reason = reason or item.get("reason")
                        metadata = item.get("metadata", {})
                        if isinstance(metadata, dict):
                            service = service or metadata.get("service")
                            consumer = consumer or metadata.get("consumer")
                            activation_url = activation_url or metadata.get("activationUrl")
                        links = item.get("links", [])
                        if isinstance(links, list):
                            for link in links:
                                if isinstance(link, dict) and "url" in link and not activation_url:
                                    activation_url = link["url"]

    # Regex fallbacks
    if reason is None:
        m = re.search(r"reason\s*[:=]\s*['\"]?([A-Za-z0-9_]+)", raw_text)
        if m:
            reason = m.group(1)
        elif "SERVICE_DISABLED" in raw_text:
            reason = "SERVICE_DISABLED"
        elif "API_KEY_SERVICE_BLOCKED" in raw_text:
            reason = "API_KEY_SERVICE_BLOCKED"
        elif "API_KEY_INVALID" in raw_text:
            reason = "API_KEY_INVALID"

    if service is None:
        m = re.search(r"service\s*[:=]\s*['\"]?([a-zA-Z0-9_\.\-]+)", raw_text)
        if m:
            service = m.group(1)
        elif "aiplatform.googleapis.com" in raw_text:
            service = "aiplatform.googleapis.com"

    if consumer is None:
        m = re.search(r"project\s+([0-9a-zA-Z_\-]+)\s+before", raw_text)
        if m:
            consumer = m.group(1)
        else:
            m = re.search(r"consumer\s*[:=]\s*['\"]?(?:projects/)?([0-9a-zA-Z_\-]+)", raw_text)
            if m:
                consumer = m.group(1)
            else:
                m = re.search(r"projects/([0-9a-zA-Z_\-]+)", raw_text)
                if m:
                    consumer = m.group(1)

    if consumer and consumer.startswith("projects/"):
        consumer = consumer[len("projects/") :]

    if activation_url is None:
        m = re.search(r"activationUrl\s*[:=]\s*['\"]?(https?://[^\s,'\"\}]+)", raw_text)
        if m:
            activation_url = m.group(1)
        else:
            m = re.search(
                r"(https?://console\.(?:developers|cloud)\.google\.com[^\s,'\"\}]+)",
                raw_text,
            )
            if m:
                activation_url = m.group(1)

    if code is None:
        m = re.search(r"\b(400|401|403|404|429|500|503)\b", raw_text)
        if m:
            try:
                code = int(m.group(1))
            except ValueError:
                code = None

    if status is None:
        m = re.search(
            r"\b(PERMISSION_DENIED|INVALID_ARGUMENT|NOT_FOUND|UNAUTHENTICATED)\b",
            raw_text,
        )
        if m:
            status = m.group(1)

    # Classify error
    text_upper = raw_text.upper()
    if (
        reason == "SERVICE_DISABLED"
        or "SERVICE_DISABLED" in text_upper
        or "HAS NOT BEEN USED" in text_upper
        or "OR IT IS DISABLED" in text_upper
    ):
        error_type = "service_disabled"
    elif reason == "API_KEY_SERVICE_BLOCKED" or "API_KEY_SERVICE_BLOCKED" in text_upper:
        error_type = "api_key_service_blocked"
    elif (
        reason == "API_KEY_INVALID"
        or "API_KEY_INVALID" in text_upper
        or "API KEY NOT VALID" in text_upper
        or (code == 400 and "API KEY" in text_upper)
    ):
        error_type = "api_key_invalid"
    elif (
        "ELIGIBLE PAID BILLING ACCOUNT" in text_upper
        or "SUPPORTED REGION" in text_upper
        or ((code == 403 or status == "PERMISSION_DENIED") and "BILLING ACCOUNT" in text_upper)
    ):
        error_type = "billing_or_region_restricted"
    elif (code == 403 or status == "PERMISSION_DENIED") and (
        "ROLES/AIPLATFORM" in text_upper
        or "AIPLATFORM.USER" in text_upper
        or "IAM" in text_upper
        or ("PERMISSION_DENIED" in text_upper and not reason)
    ):
        error_type = "permission_denied_iam"
    elif (
        code == 404
        or status == "NOT_FOUND"
        or ("NOT FOUND" in text_upper and ("MODEL" in text_upper or "LOCATION" in text_upper))
    ):
        error_type = "model_or_location_not_found"
    else:
        return None

    return VertexErrorExplanation(
        error_type=error_type,
        http_code=code,
        status=status,
        reason=reason,
        service=service,
        consumer=consumer,
        activation_url=activation_url,
        message=message,
        raw_details=details,
    )


def format_vertex_error_panel(
    explanation: VertexErrorExplanation,
    state: VertexAuthState | None = None,
    debug: bool = False,
) -> str:
    """Render an actionable error guidance message for Vertex AI failures."""
    using_line = "Vertex AI"
    if state is not None:
        if state.mode == "express_key":
            src = state.key_source or "ERB_VERTEX_API_KEY"
            using_line = f"Express API key {_format_source_phrase(src)}"
        elif state.mode == "adc_project":
            using_line = (
                f"ADC project {_format_source_phrase(state.project_source)} @ {state.location}"
            )

    lines: list[str] = []

    if explanation.error_type == "service_disabled":
        cons = explanation.consumer or "<consumer>"
        url = explanation.activation_url or (
            f"https://console.cloud.google.com/apis/library/aiplatform.googleapis.com?project={cons}"
        )
        lines.append(
            f"✗ Vertex AI request rejected: the Vertex AI API (aiplatform.googleapis.com) "
            f"is disabled for project {cons}."
        )
        lines.append(f"Using: {using_line}")
        lines.append("")
        lines.append("Fix (same credentials, no reconfiguration):")
        lines.append(f"  1. Enable the API: {url}")
        lines.append(f"     or: gcloud services enable aiplatform.googleapis.com --project {cons}")
        lines.append("  2. Wait a few minutes for it to propagate, then re-run the command.")
        lines.append("")
        lines.append("Or switch to Method 1 (project + gcloud login):")
        lines.append("  1. gcloud auth application-default login")
        lines.append(f"  2. gcloud services enable aiplatform.googleapis.com --project {cons}")
        lines.append(
            "  3. erboard setup --provider vertex-ai --vertex-project <PROJECT_ID> "
            "--vertex-location global --non-interactive\n"
            "     or: export ERB_VERTEX_PROJECT=<PROJECT_ID> ERB_VERTEX_LOCATION=global\n"
            "     or: erboard review . --vertex-ai --vertex-project <PROJECT_ID> "
            "--vertex-location global"
        )
        lines.append("Run with --debug to see Google's full raw response.")

    elif explanation.error_type == "api_key_service_blocked":
        lines.append(
            "✗ Vertex AI request rejected: API key is blocked or restricted "
            "from calling aiplatform.googleapis.com."
        )
        lines.append(f"Using: {using_line}")
        lines.append("")
        lines.append("Fix:")
        lines.append(
            "  1. Open Google Cloud Credentials console: "
            "https://console.cloud.google.com/apis/credentials"
        )
        lines.append(
            "  2. Edit the API key restrictions and allow "
            "'Vertex AI API' (aiplatform.googleapis.com)."
        )
        lines.append("Run with --debug to see Google's full raw response.")

    elif explanation.error_type == "api_key_invalid":
        lines.append("✗ Vertex AI request rejected: API key is not valid.")
        lines.append(f"Using: {using_line}")
        lines.append("")
        lines.append("Fix:")
        lines.append(
            "  1. Verify the API key at https://console.cloud.google.com/apis/credentials\n"
            '  2. erboard setup --provider vertex-ai --api-key "<KEY>" --non-interactive\n'
            "     or: export ERB_VERTEX_API_KEY=<KEY>"
        )
        lines.append("Run with --debug to see Google's full raw response.")

    elif explanation.error_type == "billing_or_region_restricted":
        lines.append(
            "✗ Vertex AI request rejected: Model access restricted by GCP billing "
            "or region eligibility (HTTP 403)."
        )
        lines.append(f"Using: {using_line}")
        lines.append("")
        lines.append("Next steps:")
        lines.append(
            "  1. Verify that your GCP project is linked to an eligible paid billing "
            "account in a supported region for this model."
        )
        lines.append(
            "  2. Try another Vertex AI model that does not enforce this gate "
            "(e.g., '--model gemini-4-hydrogen', '--model gemini-3.8-flash', "
            "or '--model gemini-3.5-flash-lite')."
        )
        lines.append(
            "  3. Or run this model via the Google Gemini Developer API ('--gemini') "
            "with a paid AI Studio API key."
        )
        lines.append("Run with --debug to see Google's full raw response.")

    elif explanation.error_type == "permission_denied_iam":
        cons = explanation.consumer or (state.project if state else "<PROJECT_ID>")
        lines.append("✗ Vertex AI request rejected: Permission denied (missing IAM role).")
        lines.append(f"Using: {using_line}")
        lines.append("")
        lines.append("Fix:")
        lines.append(
            f"  Ensure your Google Cloud identity has the 'roles/aiplatform.user' role "
            f"on project {cons}:\n"
            f"  gcloud projects add-iam-policy-binding {cons} \\\n"
            '    --member="user:<your-email>" --role="roles/aiplatform.user"'
        )
        lines.append("Run with --debug to see Google's full raw response.")

    elif explanation.error_type == "model_or_location_not_found":
        loc = state.location if state else "global"
        lines.append("✗ Vertex AI request rejected: Model or location not found (HTTP 404).")
        lines.append(f"Using: {using_line}")
        lines.append("")
        lines.append("Fix:")
        lines.append(
            f"  Check that the model is available in location '{loc}'.\n"
            "  Try running with '--vertex-location us-central1' or '--vertex-location global'."
        )
        lines.append("Run with --debug to see Google's full raw response.")

    if debug and explanation.raw_details is not None:
        lines.append("")
        lines.append(f"Raw response: {explanation.raw_details}")

    return "\n".join(lines)


def is_non_retryable_auth_error(exc: Exception) -> bool:
    """Return True if exc represents a non-retryable authentication or configuration error."""
    from erboard.llm.errors import VertexConfigurationError

    if isinstance(exc, VertexConfigurationError):
        return True

    text = str(exc)
    text_lower = text.lower()
    if "ollama" in text_lower or "openrouter" in text_lower:
        return False

    text_upper = text.upper()

    # Transient errors must keep existing retry behavior
    if (
        "429" in text_upper
        or "RESOURCE_EXHAUSTED" in text_upper
        or "RATE_LIMIT" in text_upper
        or "503" in text_upper
        or "UNAVAILABLE" in text_upper
        or "TIMEOUT" in text_upper
        or "DEADLINE_EXCEEDED" in text_upper
    ):
        return False

    explanation = explain_vertex_error(exc)
    if explanation is not None:
        return True

    if "SERVICE_DISABLED" in text_upper:
        return True
    if "API_KEY" in text_upper and ("BLOCKED" in text_upper or "INVALID" in text_upper):
        return True
    if "401" in text_upper or "UNAUTHENTICATED" in text_upper:
        return True
    if "403" in text_upper and (
        "PERMISSION_DENIED" in text_upper or "CREDENTIAL" in text_upper or "IAM" in text_upper
    ):
        return True

    return False


def check_ollama_fatal_error(
    exc: Exception,
    model: str,
    base_url: str | None = None,
    debug: bool = False,
) -> tuple[bool, str, str]:
    """Check if exception represents a non-retryable fatal Ollama failure.

    Returns (is_fatal, panel_title, panel_body).
    """
    import re

    from erboard.llm.retry import is_overload_error, is_rate_limit_error

    if is_rate_limit_error(exc) or is_overload_error(exc):
        return False, "", ""

    raw_text = str(exc)
    text_lower = raw_text.lower()

    code: int | None = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code is None and hasattr(exc, "__cause__") and exc.__cause__:
        code = getattr(exc.__cause__, "status_code", None) or getattr(exc.__cause__, "code", None)
    if code is None:
        m = re.search(r"\b(400|401|403|404|500|502|503)\b", raw_text)
        if m:
            try:
                code = int(m.group(1))
            except ValueError:
                code = None

    raw_endpoint = (
        (base_url or os.getenv("ERB_OLLAMA_BASE_URL") or "http://localhost:11434")
        .strip()
        .rstrip("/")
    )
    endpoint = raw_endpoint[:-3] if raw_endpoint.endswith("/v1") else raw_endpoint

    # Case C — Connection Refused / Unreachable
    cls_name = getattr(exc, "__class__", type(exc)).__name__
    is_connection_error = (
        isinstance(exc, (ConnectionRefusedError, ConnectionError))
        or cls_name in ("APIConnectionError", "ConnectError")
        or any(
            phrase in text_lower
            for phrase in (
                "connection refused",
                "connecterror",
                "failed to connect",
                "errno 111",
                "could not connect",
            )
        )
    )
    if is_connection_error:
        headline = f"✗ Could not connect to Ollama server at {endpoint}."
        body = f"{headline}\n\nFix:\n  Start the Ollama daemon with 'ollama serve' and retry."
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]Ollama Request Error[/bold red]", body

    # Case A — HTTP 404 / Model Not Found
    is_not_found = code == 404 or "not found" in text_lower or "404" in text_lower
    if is_not_found:
        headline = f"✗ Ollama model not found: '{model}' (HTTP 404)."
        using_line = f"Using: Ollama ({endpoint})"
        if is_ollama_cloud_model(model):
            fix_lines = (
                "Fix:\n"
                f"  1. Pull/register the cloud model first: ollama pull {model}\n"
                "  2. Ensure you are signed in to Ollama Cloud: ollama signin"
            )
        else:
            fix_lines = (
                "Fix:\n"
                f"  1. Pull the model locally: ollama pull {model}\n"
                "  2. List installed local models: ollama list"
            )
        body = f"{headline}\n{using_line}\n\n{fix_lines}"
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]Ollama Request Error[/bold red]", body

    # Case B — HTTP 401 / 403 / Unauthorized
    is_auth_error = (
        code in (401, 403)
        or "unauthorized" in text_lower
        or "permission denied" in text_lower
        or "unauthenticated" in text_lower
    )
    if is_auth_error:
        if is_ollama_cloud_model(model):
            headline = f"✗ Ollama Cloud authentication required for '{model}'."
            using_line = f"Using: Ollama ({endpoint})"
            fix_lines = (
                "Fix:\n  Run 'ollama signin' in your terminal to authenticate with Ollama Cloud."
            )
        else:
            headline = f"✗ Ollama request unauthorized for '{model}' (HTTP {code or '401/403'})."
            using_line = f"Using: Ollama ({endpoint})"
            fix_lines = f"Fix:\n  Verify authorization credentials for Ollama at {endpoint}."
        body = f"{headline}\n{using_line}\n\n{fix_lines}"
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]Ollama Request Error[/bold red]", body

    return False, "", ""


def check_openrouter_fatal_error(
    exc: Exception,
    model: str,
    api_key: str | None = None,
    debug: bool = False,
) -> tuple[bool, str, str]:
    """Check if exception represents a non-retryable fatal OpenRouter failure.

    Returns (is_fatal, panel_title, panel_body).
    """
    import re

    from erboard.llm.retry import is_overload_error, is_rate_limit_error
    from erboard.llm.settings import get_env_source

    if is_rate_limit_error(exc) or is_overload_error(exc):
        return False, "", ""

    raw_text = str(exc)
    text_lower = raw_text.lower()

    code: int | None = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code is None and hasattr(exc, "__cause__") and exc.__cause__:
        code = getattr(exc.__cause__, "status_code", None) or getattr(exc.__cause__, "code", None)
    if code is None:
        m = re.search(r"\b(400|401|403|404|500|502|503)\b", raw_text)
        if m:
            try:
                code = int(m.group(1))
            except ValueError:
                code = None

    env_key = os.getenv("ERB_OPENROUTER_API_KEY", "").strip()
    passed_key = api_key.strip() if api_key and api_key.strip() else None
    if passed_key and passed_key != env_key:
        src = "--api-key"
    else:
        src = get_env_source("ERB_OPENROUTER_API_KEY") or "ERB_OPENROUTER_API_KEY"

    is_auth_error = (
        code in (401, 403)
        or "invalid api key" in text_lower
        or "unauthorized" in text_lower
        or "authentication" in text_lower
    )
    if is_auth_error:
        code_str = f"HTTP {code}" if code else "HTTP 401/403"
        headline = f"✗ OpenRouter request rejected: API key invalid or unauthorized ({code_str})."
        using_line = f"Using: OpenRouter API key {_format_source_phrase(src)}"
        fix_lines = (
            "Fix:\n"
            "  1. Verify your OpenRouter API key at https://openrouter.ai/keys\n"
            "  2. Run 'erboard setup --provider openrouter --api-key \"<KEY>\"' or "
            "export ERB_OPENROUTER_API_KEY=<KEY>"
        )
        body = f"{headline}\n{using_line}\n\n{fix_lines}"
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]OpenRouter Request Error[/bold red]", body

    is_not_found = code == 404 or (
        "not found" in text_lower and ("model" in text_lower or "404" in text_lower)
    )
    if is_not_found:
        headline = f"✗ OpenRouter model not found: '{model}' (HTTP 404)."
        using_line = "Using: OpenRouter (https://openrouter.ai/api/v1)"
        fix_lines = (
            "Fix:\n"
            "  Check available models at https://openrouter.ai/models "
            f"and ensure '{model}' is valid."
        )
        body = f"{headline}\n{using_line}\n\n{fix_lines}"
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]OpenRouter Request Error[/bold red]", body

    return False, "", ""


def check_gemini_fatal_error(
    exc: Exception,
    model: str,
    api_key: str | None = None,
    debug: bool = False,
) -> tuple[bool, str, str]:
    """Check if exception represents a non-retryable fatal Gemini (AI Studio) failure.

    Returns (is_fatal, panel_title, panel_body).
    """
    import re

    from erboard.llm.retry import is_overload_error, is_rate_limit_error
    from erboard.llm.settings import get_env_source

    if is_rate_limit_error(exc) or is_overload_error(exc):
        return False, "", ""

    raw_text = str(exc)
    text_lower = raw_text.lower()

    code: int | None = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code is None and hasattr(exc, "__cause__") and exc.__cause__:
        code = getattr(exc.__cause__, "status_code", None) or getattr(exc.__cause__, "code", None)
    if code is None:
        m = re.search(r"\b(400|401|403|404|500|502|503)\b", raw_text)
        if m:
            try:
                code = int(m.group(1))
            except ValueError:
                code = None

    env_key = os.getenv("ERB_GEMINI_API_KEY", "").strip()
    passed_key = api_key.strip() if api_key and api_key.strip() else None
    if passed_key and passed_key != env_key:
        src = "--api-key"
    else:
        src = get_env_source("ERB_GEMINI_API_KEY") or "ERB_GEMINI_API_KEY"

    is_auth_error = (
        code in (401, 403)
        or "api_key_invalid" in text_lower
        or "api_key_service_blocked" in text_lower
        or "permission_denied" in text_lower
        or "unauthorized" in text_lower
        or "api key not valid" in text_lower
    )
    if is_auth_error:
        code_str = f"HTTP {code}" if code else "HTTP 401/403"
        headline = (
            f"✗ Gemini AI Studio request rejected: API key invalid or unauthorized ({code_str})."
        )
        using_line = f"Using: Gemini API key {_format_source_phrase(src)}"
        fix_lines = (
            "Fix:\n"
            "  1. Verify your Gemini API key at https://aistudio.google.com/app/apikey\n"
            "  2. Run 'erboard setup --provider gemini --api-key \"<KEY>\"' or "
            "export ERB_GEMINI_API_KEY=<KEY>\n"
            "  Note: If you intended to use Google Cloud Vertex AI, pass '--vertex-ai' instead."
        )
        body = f"{headline}\n{using_line}\n\n{fix_lines}"
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]Gemini AI Studio Request Error[/bold red]", body

    is_not_found = code == 404 or (
        "not found" in text_lower and ("model" in text_lower or "404" in text_lower)
    )
    if is_not_found:
        headline = f"✗ Gemini AI Studio model not found: '{model}' (HTTP 404)."
        using_line = "Using: Google AI Studio (generativelanguage.googleapis.com)"
        fix_lines = (
            "Fix:\n"
            "  Check available models at https://ai.google.dev/gemini-api/docs/models/gemini "
            f"and ensure '{model}' is valid."
        )
        body = f"{headline}\n{using_line}\n\n{fix_lines}"
        if debug:
            body += f"\n\nRaw error: {raw_text}"
        return True, "[bold red]Gemini AI Studio Request Error[/bold red]", body

    return False, "", ""
