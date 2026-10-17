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
        timeout=42.0,
        max_retries=3,
        debug=True,
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, GeminiProvider)
    assert provider.timeout == 42.0
    assert provider.max_retries == 3
    assert provider.debug is True


def test_factory_creates_openrouter_provider() -> None:
    config = LLMConfig(
        provider=LLMProviderName.OPENROUTER,
        model="test/model",
        api_key="test-key",
        timeout=55.0,
        max_retries=4,
        debug=True,
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, OpenRouterProvider)
    assert provider.timeout == 55.0
    assert provider.max_retries == 4
    assert provider.debug is True


def test_factory_creates_ollama_provider() -> None:
    config = LLMConfig(
        provider=LLMProviderName.OLLAMA,
        model="qwen3.5:9b",
        timeout=120.0,
        max_retries=1,
        debug=True,
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, OllamaProvider)
    assert provider.timeout == 120.0
    assert provider.max_retries == 1
    assert provider.debug is True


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
