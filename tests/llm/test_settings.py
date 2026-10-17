from __future__ import annotations

import pytest

from erb.llm.config import LLMProviderName
from erb.llm.defaults import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT_SECONDS
from erb.llm.errors import LLMConfigurationError
from erb.llm.settings import get_provider_max_retries, get_provider_timeout


def test_provider_timeout_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_LLM_TIMEOUT_SECONDS", raising=False)

    assert (
        get_provider_timeout(LLMProviderName.GEMINI)
        == DEFAULT_TIMEOUT_SECONDS[LLMProviderName.GEMINI]
    )
    assert (
        get_provider_timeout(LLMProviderName.OPENROUTER)
        == DEFAULT_TIMEOUT_SECONDS[LLMProviderName.OPENROUTER]
    )
    assert (
        get_provider_timeout(LLMProviderName.OLLAMA)
        == DEFAULT_TIMEOUT_SECONDS[LLMProviderName.OLLAMA]
    )
    assert get_provider_timeout(LLMProviderName.OLLAMA) == 300.0


def test_provider_timeout_custom(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_LLM_TIMEOUT_SECONDS", "45.5")

    assert get_provider_timeout(LLMProviderName.GEMINI) == 45.5
    assert get_provider_timeout(LLMProviderName.OLLAMA) == 45.5


def test_provider_timeout_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    for invalid in ["0", "-10", "abc", ""]:
        monkeypatch.setenv("ERB_LLM_TIMEOUT_SECONDS", invalid)
        if not invalid:
            # Empty should fall back to default
            assert get_provider_timeout(LLMProviderName.GEMINI) == 60.0
        else:
            with pytest.raises(LLMConfigurationError, match="Must be a positive number"):
                get_provider_timeout(LLMProviderName.GEMINI)


def test_provider_max_retries_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_LLM_MAX_RETRIES", raising=False)
    assert get_provider_max_retries() == DEFAULT_MAX_RETRIES
    assert get_provider_max_retries() == 2


def test_provider_max_retries_custom(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "5")
    assert get_provider_max_retries() == 5

    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    assert get_provider_max_retries() == 0


def test_provider_max_retries_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    for invalid in ["-1", "abc"]:
        monkeypatch.setenv("ERB_LLM_MAX_RETRIES", invalid)
        with pytest.raises(LLMConfigurationError, match="Must be a non-negative integer"):
            get_provider_max_retries()
