from __future__ import annotations

import os

from erboard.llm.config import LLMConfig, LLMProviderName
from erboard.llm.defaults import DEFAULT_BASE_URLS
from erboard.llm.providers.gemini import GeminiProvider
from erboard.llm.providers.ollama import OllamaProvider
from erboard.llm.providers.openrouter import OpenRouterProvider


def create_llm_provider(
    config: LLMConfig,
):
    if config.provider == LLMProviderName.GEMINI:
        if not config.api_key:
            raise ValueError(
                "ERB_GEMINI_API_KEY is required when using Gemini. "
                "Set it via environment variable, in ~/.erboard/.env, or run 'erboard setup'.",
            )

        return GeminiProvider(
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
            thinking_level=config.thinking_level,
        )

    if config.provider in (
        LLMProviderName.VERTEX_AI,
        "vertex-ai",
        "vertex",
        "vertexai",
        "vertex_ai",
    ):
        from erboard.llm.errors import VertexConfigurationError
        from erboard.llm.vertex_diagnostics import resolve_vertex_auth

        auth_state = resolve_vertex_auth(config)
        if auth_state.mode == "none":
            raise VertexConfigurationError(
                "Vertex AI requires either a GCP project ID (ERB_VERTEX_PROJECT / "
                "--vertex-project with ADC) or a Vertex AI API key (ERB_VERTEX_API_KEY). "
                "Run 'erboard setup --provider vertex-ai' to configure."
            )

        if auth_state.mode == "adc_project":
            return GeminiProvider(
                api_key=None,
                model=config.model,
                timeout=config.timeout,
                max_retries=config.max_retries,
                debug=config.debug,
                thinking_level=config.thinking_level,
                vertexai=True,
                project=auth_state.project,
                location=auth_state.location,
            )

        return GeminiProvider(
            api_key=config.api_key or os.getenv("ERB_VERTEX_API_KEY"),
            model=config.model,
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
            thinking_level=config.thinking_level,
            vertexai=True,
            project=None,
            location=None,
        )

    if config.provider == LLMProviderName.OPENROUTER:
        if not config.api_key:
            raise ValueError(
                "ERB_OPENROUTER_API_KEY is required when using OpenRouter. "
                "Set it via environment variable, in ~/.erboard/.env, or run 'erboard setup'.",
            )

        return OpenRouterProvider(
            api_key=config.api_key,
            model=config.model,
            base_url=config.base_url or DEFAULT_BASE_URLS[LLMProviderName.OPENROUTER],
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
            zdr=config.openrouter_zdr,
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
