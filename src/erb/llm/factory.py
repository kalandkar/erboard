from __future__ import annotations

import os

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

    if config.provider in (
        LLMProviderName.VERTEX_AI,
        "vertex-ai",
        "vertex",
        "vertexai",
        "vertex_ai",
    ):
        project = (
            config.vertex_project
            or os.getenv("ERB_VERTEX_PROJECT")
            or os.getenv("GOOGLE_CLOUD_PROJECT")
        )
        location = (
            config.vertex_location
            or os.getenv("ERB_VERTEX_LOCATION")
            or os.getenv("GOOGLE_CLOUD_LOCATION")
            or "global"
        )
        api_key = config.api_key or os.getenv("ERB_VERTEX_API_KEY")
        if not project and not api_key:
            api_key = os.getenv("ERB_GEMINI_API_KEY")

        if not project and not api_key:
            raise ValueError(
                "Vertex AI requires either a GCP project ID (ERB_VERTEX_PROJECT / "
                "--vertex-project with ADC) or a Vertex AI API key (ERB_VERTEX_API_KEY). "
                "Run 'erb setup --provider vertex-ai' to configure."
            )

        if project:
            return GeminiProvider(
                api_key=None,
                model=config.model,
                timeout=config.timeout,
                max_retries=config.max_retries,
                debug=config.debug,
                vertexai=True,
                project=project,
                location=location,
            )

        return GeminiProvider(
            api_key=api_key,
            model=config.model,
            timeout=config.timeout,
            max_retries=config.max_retries,
            debug=config.debug,
            vertexai=True,
            project=None,
            location=None,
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
