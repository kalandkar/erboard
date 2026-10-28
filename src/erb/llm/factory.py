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
                "ERB_GEMINI_API_KEY is required when using Gemini. "
                "Set it via environment variable, in ~/.erb/.env, or run 'erb setup'.",
            )

        return GeminiProvider(
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
        )

    if config.provider == LLMProviderName.OPENROUTER:
        if not config.api_key:
            raise ValueError(
                "ERB_OPENROUTER_API_KEY is required when using OpenRouter. "
                "Set it via environment variable, in ~/.erb/.env, or run 'erb setup'.",
            )

        return OpenRouterProvider(
            api_key=config.api_key,
            model=config.model,
            base_url=config.base_url or DEFAULT_BASE_URLS[LLMProviderName.OPENROUTER],
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
        )

    if config.provider == LLMProviderName.OLLAMA:
        return OllamaProvider(
            model=config.model,
            base_url=config.base_url or DEFAULT_BASE_URLS[LLMProviderName.OLLAMA],
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
        )

    raise ValueError(
        f"Unsupported LLM provider: {config.provider}",
    )
