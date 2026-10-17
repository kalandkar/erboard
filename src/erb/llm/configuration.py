from __future__ import annotations

from erb.llm.config import LLMConfig, LLMProviderName
from erb.llm.settings import (
    get_provider_api_key,
    get_provider_base_url,
    get_provider_model,
)


def build_llm_config(
    *,
    provider: LLMProviderName | None = None,
    model: str | None = None,
    debug: bool = False,
) -> LLMConfig:
    selected_provider = provider or LLMProviderName.GEMINI

    selected_model = model or get_provider_model(selected_provider)

    return LLMConfig(
        provider=selected_provider,
        model=selected_model,
        api_key=get_provider_api_key(selected_provider),
        base_url=get_provider_base_url(selected_provider),
        debug=debug,
    )
