from __future__ import annotations

from erb.llm.config import LLMConfig, LLMProviderName
from erb.llm.settings import (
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
    debug: bool = False,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> LLMConfig:
    selected_provider = provider or LLMProviderName.GEMINI

    selected_model = model or get_provider_model(selected_provider)
    selected_timeout = timeout if timeout is not None else get_provider_timeout(selected_provider)
    selected_max_retries = max_retries if max_retries is not None else get_provider_max_retries()

    return LLMConfig(
        provider=selected_provider,
        model=selected_model,
        api_key=get_provider_api_key(selected_provider),
        base_url=get_provider_base_url(selected_provider),
        debug=debug,
        timeout=selected_timeout,
        max_retries=selected_max_retries,
    )
