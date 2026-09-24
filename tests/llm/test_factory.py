import pytest

from erb.llm.config import LLMConfig, LLMProviderName
from erb.llm.factory import create_llm_provider
from erb.llm.providers.gemini import GeminiProvider
from erb.llm.providers.ollama import OllamaProvider
from erb.llm.providers.openrouter import OpenRouterProvider


def test_factory_creates_gemini_provider() -> None:
    config = LLMConfig(
        provider=LLMProviderName.GEMINI,
        model="gemini-test",
        api_key="test-key",
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, GeminiProvider)


def test_factory_creates_openrouter_provider() -> None:
    config = LLMConfig(
        provider=LLMProviderName.OPENROUTER,
        model="test/model",
        api_key="test-key",
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, OpenRouterProvider)


def test_factory_creates_ollama_provider() -> None:
    config = LLMConfig(
        provider=LLMProviderName.OLLAMA,
        model="qwen3.5:9b",
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, OllamaProvider)


def test_gemini_requires_api_key() -> None:
    config = LLMConfig(
        provider=LLMProviderName.GEMINI,
        model="gemini-test",
    )

    with pytest.raises(
        ValueError,
        match="ERB_GEMINI_API_KEY",
    ):
        create_llm_provider(config)


def test_openrouter_requires_api_key() -> None:
    config = LLMConfig(
        provider=LLMProviderName.OPENROUTER,
        model="test/model",
    )

    with pytest.raises(
        ValueError,
        match="ERB_OPENROUTER_API_KEY",
    ):
        create_llm_provider(config)


def test_factory_rejects_unknown_provider() -> None:
    config = LLMConfig(
        provider="unknown",
        model="test-model",
    )

    with pytest.raises(
        ValueError,
        match="Unsupported LLM provider",
    ):
        create_llm_provider(config)
