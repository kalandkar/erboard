from __future__ import annotations

import os

from erboard.llm.config import LLMConfig, LLMProviderName
from erboard.llm.settings import (
    get_openrouter_zdr,
    get_provider_api_key,
    get_provider_base_url,
    get_provider_max_retries,
    get_provider_model,
    get_provider_timeout,
)


def build_llm_config(
    *,
    provider: LLMProviderName | None = None,
    model: str | None = None,
    vertex_project: str | None = None,
    vertex_location: str | None = None,
    openrouter_zdr: bool | None = None,
    debug: bool = False,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> LLMConfig:
    selected_provider = provider or LLMProviderName.GEMINI
    if isinstance(selected_provider, str):
        try:
            selected_provider = LLMProviderName(selected_provider)
        except ValueError:
            pass

    selected_model = model or get_provider_model(selected_provider)
    selected_timeout = timeout if timeout is not None else get_provider_timeout(selected_provider)
    selected_max_retries = max_retries if max_retries is not None else get_provider_max_retries()

    resolved_project = (
        vertex_project or os.getenv("ERB_VERTEX_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
    )
    resolved_location = (
        vertex_location
        or os.getenv("ERB_VERTEX_LOCATION")
        or os.getenv("GOOGLE_CLOUD_LOCATION")
        or "global"
    )

    resolved_zdr = False
    if selected_provider == LLMProviderName.OPENROUTER:
        resolved_zdr = bool(openrouter_zdr) if openrouter_zdr is not None else get_openrouter_zdr()

    return LLMConfig(
        provider=selected_provider,
        model=selected_model,
        api_key=get_provider_api_key(selected_provider),
        base_url=get_provider_base_url(selected_provider),
        vertex_project=resolved_project,
        vertex_location=resolved_location,
        openrouter_zdr=resolved_zdr,
        debug=debug,
        timeout=selected_timeout,
        max_retries=selected_max_retries,
    )
