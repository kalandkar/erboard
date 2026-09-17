import pytest

from erb.llm.config import LLMConfig
from erb.llm.errors import LLMConfigurationError
from erb.llm.factory import create_llm_provider
from erb.llm.gemini import GeminiProvider


def test_factory_creates_gemini_provider() -> None:
    config = LLMConfig(
        provider="gemini",
        gemini_api_key="test-key",
    )

    provider = create_llm_provider(
        config,
    )

    assert isinstance(
        provider,
        GeminiProvider,
    )


def test_factory_rejects_unknown_provider() -> None:
    config = LLMConfig(
        provider="unknown",
    )

    with pytest.raises(
        LLMConfigurationError,
        match="Unsupported LLM provider",
    ):
        create_llm_provider(config)
