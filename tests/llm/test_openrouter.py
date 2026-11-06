from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from erb.core.agent import AgentResult
from erb.llm.errors import StructuredOutputError
from erb.llm.providers.openrouter import OpenRouterProvider


class DummyResponseModel(BaseModel):
    findings: list[str] = []


def _make_mock_choice(content: str | None = None, parsed: Any = None) -> Any:
    choice = MagicMock()
    choice.message = MagicMock()
    choice.message.content = content
    choice.message.parsed = parsed
    return choice


def test_openrouter_extracts_from_content_when_parsed_is_none() -> None:
    """Verify generate_structured succeeds when message.parsed is None with fenced JSON."""
    provider = OpenRouterProvider(
        api_key="test-key",
        model="nvidia/nemotron-3-ultra-550b-a55b:free",
        base_url="https://openrouter.ai/api/v1",
    )

    fenced_json = """Here is the structured response:
    ```json
    {
      "summary": "Review complete",
      "findings": []
    }
    ```"""
    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice(content=fenced_json, parsed=None)]
    mock_resp.usage = None

    with patch.object(provider.client.beta.chat.completions, "parse", return_value=mock_resp):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=AgentResult,
        )
        assert result.summary == "Review complete"
        assert result.findings == []


def test_openrouter_fallback_when_parse_raises_error() -> None:
    """Verify provider falls back to chat.completions.create when parse raises an error."""
    provider = OpenRouterProvider(
        api_key="test-key",
        model="nvidia/nemotron-3-ultra-550b-a55b:free",
        base_url="https://openrouter.ai/api/v1",
    )

    create_resp = MagicMock()
    create_resp.choices = [_make_mock_choice(content='{"findings": ["fallback-finding"]}')]
    create_resp.usage = None

    with (
        patch.object(
            provider.client.beta.chat.completions,
            "parse",
            side_effect=Exception("Provider does not support json_schema"),
        ),
        patch.object(
            provider.client.chat.completions,
            "create",
            return_value=create_resp,
        ) as mock_create,
    ):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == ["fallback-finding"]
        mock_create.assert_called_once()


def test_openrouter_fallback_when_parse_returns_empty_content() -> None:
    """Verify provider falls back to create when parse returns parsed=None and empty content."""
    provider = OpenRouterProvider(
        api_key="test-key",
        model="nvidia/nemotron-3-ultra-550b-a55b:free",
        base_url="https://openrouter.ai/api/v1",
    )

    empty_parse_resp = MagicMock()
    empty_parse_resp.choices = [_make_mock_choice(content="", parsed=None)]
    empty_parse_resp.usage = None

    create_resp = MagicMock()
    create_resp.choices = [_make_mock_choice(content='{"findings": ["recovered-finding"]}')]
    create_resp.usage = None

    with (
        patch.object(
            provider.client.beta.chat.completions,
            "parse",
            return_value=empty_parse_resp,
        ),
        patch.object(
            provider.client.chat.completions,
            "create",
            return_value=create_resp,
        ) as mock_create,
    ):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == ["recovered-finding"]
        mock_create.assert_called_once()


def test_openrouter_debug_diagnostics_on_failure() -> None:
    """Verify debug mode emits raw response preview and validation details on failure."""
    emitted: list[str] = []
    provider = OpenRouterProvider(
        api_key="test-key",
        model="nvidia/nemotron-3-ultra-550b-a55b:free",
        base_url="https://openrouter.ai/api/v1",
        debug=True,
        debug_sink=emitted.append,
    )

    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice(content='{"findings": "not-a-list"}', parsed=None)]
    mock_resp.usage = None

    with patch.object(provider.client.beta.chat.completions, "parse", return_value=mock_resp):
        with pytest.raises(StructuredOutputError, match="failed DummyResponseModel validation"):
            provider.generate_structured(
                system_prompt="system",
                user_prompt="user",
                response_model=DummyResponseModel,
            )

    all_debug = "\n".join(emitted)
    assert "raw response preview (first 500 chars)" in all_debug
    assert '{"findings": "not-a-list"}' in all_debug
    assert "validation error details" in all_debug


def test_openrouter_self_healing_retry_on_invalid_json() -> None:
    """Verify provider retries on invalid JSON with repair instruction and succeeds."""
    emitted: list[str] = []
    provider = OpenRouterProvider(
        api_key="test-key",
        model="cohere/north-mini-code:free",
        base_url="https://openrouter.ai/api/v1",
        debug=True,
        debug_sink=emitted.append,
    )
    provider.active_agent = "code-quality"

    resp1 = MagicMock()
    resp1.choices = [_make_mock_choice(content="This is not valid json at all", parsed=None)]
    resp1.usage = None

    resp2 = MagicMock()
    resp2.choices = [_make_mock_choice(content='{"findings": ["repaired-finding"]}', parsed=None)]
    resp2.usage = None

    calls: list[dict[str, Any]] = []

    def mock_parse(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if len(calls) == 1:
            return resp1
        return resp2

    with patch.object(provider.client.beta.chat.completions, "parse", side_effect=mock_parse):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="review code",
            response_model=DummyResponseModel,
        )

    assert result.findings == ["repaired-finding"]
    assert len(calls) == 2
    # Check that retry attempt 2 includes the critical retry instruction
    retry_user_msg = calls[1]["messages"][1]["content"]
    assert "CRITICAL RETRY INSTRUCTION" in retry_user_msg
    assert "review code" in retry_user_msg
    # Verify diagnostic was emitted
    all_debug = "\n".join(emitted)
    assert "⚠ [code-quality] Invalid JSON from LLM (attempt 1/" in all_debug

