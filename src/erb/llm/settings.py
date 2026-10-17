from __future__ import annotations

import os

from dotenv import load_dotenv

from erb.llm.config import LLMProviderName
from erb.llm.defaults import (
    DEFAULT_BASE_URLS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MODELS,
    DEFAULT_TIMEOUT_SECONDS,
)
from erb.llm.errors import LLMConfigurationError

load_dotenv()


def get_provider_api_key(
    provider: LLMProviderName,
) -> str | None:
    if provider == LLMProviderName.GEMINI:
        return os.getenv("ERB_GEMINI_API_KEY")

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
