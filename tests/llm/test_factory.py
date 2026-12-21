import pytest

from erboard.llm.config import LLMConfig, LLMProviderName
from erboard.llm.factory import create_llm_provider
from erboard.llm.providers.gemini import GeminiProvider
from erboard.llm.providers.ollama import OllamaProvider
from erboard.llm.providers.openrouter import OpenRouterProvider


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
        openrouter_zdr=True,
    )

    provider = create_llm_provider(config)

    assert isinstance(provider, OpenRouterProvider)
    assert provider.timeout == 55.0
    assert provider.max_retries == 4
    assert provider.debug is True
    assert provider._zdr is True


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


def test_factory_creates_vertex_ai_provider_adc(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import patch

    config = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        model="gemini-3.5-flash-lite",
        vertex_project="my-vertex-proj",
        vertex_location="europe-west1",
    )

    with patch("google.genai.Client") as mock_client:
        provider = create_llm_provider(config)
        assert isinstance(provider, GeminiProvider)
        assert provider.vertexai is True
        assert provider.project == "my-vertex-proj"
        assert provider.location == "europe-west1"
        assert provider.api_key is None
        mock_client.assert_called_once()
        kwargs = mock_client.call_args.kwargs
        assert kwargs.get("vertexai") is True
        assert kwargs.get("project") == "my-vertex-proj"
        assert kwargs.get("location") == "europe-west1"
        assert kwargs.get("api_key") is None


def test_factory_creates_vertex_ai_provider_express_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import patch

    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)

    config = LLMConfig(
        provider="vertex",
        model="gemini-3.5-flash-lite",
        api_key="AQ.express-key",
    )

    with patch("google.genai.Client") as mock_client:
        provider = create_llm_provider(config)
        assert isinstance(provider, GeminiProvider)
        assert provider.vertexai is True
        assert provider.api_key == "AQ.express-key"
        assert provider.project is None
        mock_client.assert_called_once()
        kwargs = mock_client.call_args.kwargs
        assert kwargs.get("vertexai") is True
        assert kwargs.get("api_key") == "AQ.express-key"
        assert kwargs.get("project") is None


def test_factory_vertex_ai_missing_credentials_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)

    config = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        model="gemini-3.5-flash-lite",
    )

    with pytest.raises(
        ValueError,
        match="Vertex AI requires either a GCP project ID",
    ):
        create_llm_provider(config)


def test_factory_forwards_thinking_level_to_gemini_and_vertex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import patch

    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)

    gemini_cfg = LLMConfig(
        provider=LLMProviderName.GEMINI,
        model="gemini-4-hydrogen",
        api_key="test-key",
        thinking_level="high",
    )
    vertex_adc_cfg = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        model="gemini-4-neon",
        vertex_project="my-vertex-proj",
        vertex_location="global",
        thinking_level="medium",
    )
    vertex_express_cfg = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        model="gemini-3.8-flash",
        api_key="AQ.express-key",
        thinking_level="low",
    )

    with patch("google.genai.Client"):
        assert create_llm_provider(gemini_cfg).thinking_level == "high"
        assert create_llm_provider(vertex_adc_cfg).thinking_level == "medium"
        assert create_llm_provider(vertex_express_cfg).thinking_level == "low"
