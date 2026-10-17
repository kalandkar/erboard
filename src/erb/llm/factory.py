from __future__ import annotations

from erb.llm.config import LLMConfig, LLMProviderName
from erb.llm.defaults import DEFAULT_BASE_URLS
from erb.llm.providers.gemini import GeminiProvider
from erb.llm.providers.ollama import OllamaProvider
from erb.llm.providers.openrouter import OpenRouterProvider


def create_llm_provider(
    config: LLMConfig,
):
    if config.provider == LLMProviderName.GEMINI:
        if not config.api_key:
            raise ValueError(
                "ERB_GEMINI_API_KEY is required when using Gemini.",
            )

        return GeminiProvider(
            api_key=config.api_key,
            model=config.model,
        )

    if config.provider == LLMProviderName.OPENROUTER:
        if not config.api_key:
            raise ValueError(
                "ERB_OPENROUTER_API_KEY is required when using OpenRouter.",
            )

        return OpenRouterProvider(
            api_key=config.api_key,
            model=config.model,
            base_url=config.base_url or DEFAULT_BASE_URLS[LLMProviderName.OPENROUTER],
        )

    if config.provider == LLMProviderName.OLLAMA:
        return OllamaProvider(
            model=config.model,
            base_url=config.base_url or DEFAULT_BASE_URLS[LLMProviderName.OLLAMA],
            debug=config.debug,
        )

    raise ValueError(
        f"Unsupported LLM provider: {config.provider}",
    )
