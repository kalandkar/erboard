from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from erboard.core.agent import AgentResult
from erboard.llm.errors import StructuredOutputError
from erboard.llm.providers.openrouter import OpenRouterProvider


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


def test_openrouter_zdr_passes_extra_body_in_generate_and_generate_structured() -> None:
    """Verify zdr=True passes extra_body={'provider': {'zdr': True}} on every SDK call."""
    provider = OpenRouterProvider(
        api_key="test-key",
        model="anthropic/claude-3.5-sonnet",
        base_url="https://openrouter.ai/api/v1",
        zdr=True,
    )
    assert provider._zdr is True
    assert provider._extra_body() == {"provider": {"zdr": True}}

    # 1. generate() -> chat.completions.create
    gen_resp = MagicMock()
    gen_resp.choices = [_make_mock_choice(content="plain text response")]
    gen_resp.usage = None
    with patch.object(
        provider.client.chat.completions, "create", return_value=gen_resp
    ) as mock_gen_create:
        out = provider.generate(system_prompt="sys", user_prompt="usr")
        assert out == "plain text response"
        mock_gen_create.assert_called_once()
        assert mock_gen_create.call_args.kwargs.get("extra_body") == {"provider": {"zdr": True}}

    # 2. generate_structured() -> beta.chat.completions.parse
    parse_resp = MagicMock()
    parse_resp.choices = [_make_mock_choice(content='{"findings": ["ok"]}', parsed=None)]
    parse_resp.usage = None
    with patch.object(
        provider.client.beta.chat.completions, "parse", return_value=parse_resp
    ) as mock_parse:
        parsed = provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=DummyResponseModel,
        )
        assert parsed.findings == ["ok"]
        mock_parse.assert_called_once()
        assert mock_parse.call_args.kwargs.get("extra_body") == {"provider": {"zdr": True}}

    # 3. generate_structured() fallback -> chat.completions.create (including retry without rf)
    fallback_resp = MagicMock()
    fallback_resp.choices = [_make_mock_choice(content='{"findings": ["fb"]}')]
    fallback_resp.usage = None
    fallback_calls: list[dict[str, Any]] = []

    def mock_fallback_create(**kwargs: Any) -> Any:
        fallback_calls.append(kwargs)
        if "response_format" in kwargs:
            raise RuntimeError("json_object unsupported")
        return fallback_resp

    with (
        patch.object(
            provider.client.beta.chat.completions,
            "parse",
            side_effect=Exception("parse unsupported"),
        ),
        patch.object(
            provider.client.chat.completions,
            "create",
            side_effect=mock_fallback_create,
        ),
    ):
        fb_result = provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=DummyResponseModel,
        )
        assert fb_result.findings == ["fb"]
        assert len(fallback_calls) == 2
        assert fallback_calls[0].get("extra_body") == {"provider": {"zdr": True}}
        assert fallback_calls[1].get("extra_body") == {"provider": {"zdr": True}}


def test_openrouter_zdr_false_omits_extra_body() -> None:
    """Verify zdr=False (default) omits extra_body from all OpenRouter SDK calls."""
    provider = OpenRouterProvider(
        api_key="test-key",
        model="anthropic/claude-3.5-sonnet",
        base_url="https://openrouter.ai/api/v1",
    )
    assert provider._zdr is False
    assert provider._extra_body() is None

    # 1. generate()
    gen_resp = MagicMock()
    gen_resp.choices = [_make_mock_choice(content="ok")]
    gen_resp.usage = None
    with patch.object(
        provider.client.chat.completions, "create", return_value=gen_resp
    ) as mock_gen_create:
        provider.generate(system_prompt="sys", user_prompt="usr")
        assert "extra_body" not in mock_gen_create.call_args.kwargs

    # 2. generate_structured() -> parse()
    parse_resp = MagicMock()
    parse_resp.choices = [_make_mock_choice(content='{"findings": []}', parsed=None)]
    parse_resp.usage = None
    with patch.object(
        provider.client.beta.chat.completions, "parse", return_value=parse_resp
    ) as mock_parse:
        provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=DummyResponseModel,
        )
        assert "extra_body" not in mock_parse.call_args.kwargs

    # 3. generate_structured() fallback -> create()
    fb_resp = MagicMock()
    fb_resp.choices = [_make_mock_choice(content='{"findings": []}')]
    fb_resp.usage = None
    with (
        patch.object(
            provider.client.beta.chat.completions,
            "parse",
            side_effect=Exception("parse failed"),
        ),
        patch.object(
            provider.client.chat.completions,
            "create",
            return_value=fb_resp,
        ) as mock_fb_create,
    ):
        provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=DummyResponseModel,
        )
        assert "extra_body" not in mock_fb_create.call_args.kwargs
