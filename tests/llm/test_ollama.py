from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from erboard.llm.providers.ollama import OllamaProvider


class DummyResponseModel(BaseModel):
    findings: list[str] = []


class MockMessage:
    def __init__(
        self,
        content: str,
        thinking: str | None = None,
        reasoning: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.content = content
        self.thinking = thinking
        self.reasoning = reasoning
        self.model_extra = extra or {}


def _make_mock_choice(
    content: str,
    thinking: str | None = None,
    reasoning: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Any:
    choice = MagicMock()
    choice.message = MockMessage(content, thinking, reasoning, extra)
    return choice


def test_ollama_thinking_present() -> None:
    """Test 1: Given a response with thinking, verify thinking and content are extracted."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b", base_url="http://localhost:11434"
    )
    response_dict = {
        "message": {
            "thinking": "analysis...",
            "content": '{"findings":[]}',
        }
    }

    thinking = provider._extract_thinking(response_dict)
    content = provider._extract_content(response_dict)

    assert thinking == "analysis..."
    assert content == '{"findings":[]}'


def test_ollama_thinking_absent() -> None:
    """Test 2: Given a response without thinking, verify thinking is None and parsing succeeds."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b", base_url="http://localhost:11434"
    )
    response_dict = {
        "message": {
            "content": '{"findings":[]}',
        }
    }

    thinking = provider._extract_thinking(response_dict)
    content = provider._extract_content(response_dict)

    assert thinking is None
    assert content == '{"findings":[]}'

    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice('{"findings":[]}')]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == []
        assert provider.last_thinking is None


def test_ollama_empty_thinking() -> None:
    """Test 3: Given a response with empty thinking, verify thinking == '' and no error."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b", base_url="http://localhost:11434"
    )
    response_dict = {
        "message": {
            "thinking": "",
            "content": '{"findings":[]}',
        }
    }

    thinking = provider._extract_thinking(response_dict)
    content = provider._extract_content(response_dict)

    assert thinking == ""
    assert content == '{"findings":[]}'


def test_ollama_normal_mode_no_debug_emission() -> None:
    """Test 4: Verify that thinking is NOT emitted when debug mode is disabled."""
    emitted: list[str] = []
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
        debug=False,
        debug_sink=emitted.append,
    )

    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice('{"findings":[]}', thinking="internal reasoning")]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == []
        assert provider.last_thinking == "internal reasoning"
        # Nothing emitted in normal mode
        assert emitted == []


def test_ollama_debug_mode_emits_thinking() -> None:
    """Test 5: Verify that thinking is emitted through debug mechanism in debug mode."""
    emitted: list[str] = []
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
        debug=True,
        debug_sink=emitted.append,
    )
    provider.active_agent = "repository-analyst"

    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice('{"findings":[]}', thinking="step 1: inspect repo")]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == []

    all_debug = "\n".join(emitted)
    assert "[repository-analyst] LLM request started" in all_debug
    assert "[repository-analyst] model: huihui_ai/qwen3.5-abliterated:4b" in all_debug
    assert "--- Ollama thinking ---" in all_debug
    assert "step 1: inspect repo" in all_debug
    assert "--- End thinking ---" in all_debug
    assert "[repository-analyst] structured response received" in all_debug


def test_ollama_debug_mode_handles_missing_and_empty_thinking() -> None:
    """Verify debug mode emits diagnostic message when thinking is absent or empty."""
    emitted: list[str] = []
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
        debug=True,
        debug_sink=emitted.append,
    )
    provider.active_agent = "code-quality"

    # Case A: absent thinking
    mock_resp1 = MagicMock()
    mock_resp1.choices = [_make_mock_choice('{"findings":[]}', thinking=None)]
    mock_resp1.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp1):
        provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )

    all_debug1 = "\n".join(emitted)
    assert "[code-quality] thinking trace: not provided" in all_debug1

    # Case B: empty thinking
    emitted.clear()
    mock_resp2 = MagicMock()
    mock_resp2.choices = [_make_mock_choice('{"findings":[]}', thinking="")]
    mock_resp2.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp2):
        provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )

    all_debug2 = "\n".join(emitted)
    assert "[code-quality] thinking trace: empty" in all_debug2


def test_ollama_reasoning_and_model_extra_support() -> None:
    """Verify thinking trace can be extracted from reasoning attribute and model_extra."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b", base_url="http://localhost:11434"
    )

    # From reasoning attribute
    choice1 = _make_mock_choice("content", reasoning="reasoning from model")
    resp1 = MagicMock(choices=[choice1])
    assert provider._extract_thinking(resp1) == "reasoning from model"

    # From model_extra dictionary
    choice2 = _make_mock_choice("content", extra={"reasoning": "extra reasoning"})
    resp2 = MagicMock(choices=[choice2])
    assert provider._extract_thinking(resp2) == "extra reasoning"


def test_ollama_provider_failure_preserved_in_debug_mode() -> None:
    """Test 7: Verify provider failure propagates as real exception in debug mode."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
        debug=True,
    )

    with patch.object(
        provider.client.chat.completions,
        "create",
        side_effect=RuntimeError("Ollama connection refused"),
    ):
        with pytest.raises(RuntimeError, match="Ollama connection refused"):
            provider.generate_structured(
                system_prompt="system",
                user_prompt="user",
                response_model=DummyResponseModel,
            )


def test_ollama_generate_plain_text() -> None:
    """Verify plain generate() method extracts thinking and returns text content."""
    emitted: list[str] = []
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
        debug=True,
        debug_sink=emitted.append,
    )

    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice("Plain text answer", thinking="text thinking")]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
        content = provider.generate(system_prompt="system", user_prompt="user")
        assert content == "Plain text answer"
        assert provider.last_thinking == "text thinking"

    all_debug = "\n".join(emitted)
    assert "--- Ollama thinking ---" in all_debug
    assert "text thinking" in all_debug


def test_ollama_generate_structured_with_fences_and_think_tags() -> None:
    """Verify generate_structured succeeds with fenced JSON and <think> blocks."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
    )
    raw_content = (
        "<think>Let me analyze this repository...</think>\n"
        "```json\n"
        "{\n"
        '  "findings": ["finding-1", "finding-2", ],\n'
        "}\n"
        "```\n"
    )
    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice(raw_content)]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == ["finding-1", "finding-2"]


def test_ollama_generate_structured_repository_analyst_small_model() -> None:
    """Verify generate_structured succeeds with RepositoryAnalystResult on small model quirks."""
    from erboard.agents.repository_analyst.models import RepositoryAnalystResult

    provider = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
    )
    # Small model payload: alias 'overview', string for languages, null frameworks,
    # and missing components
    raw_content = """
    {
      "overview": "Python CLI tool for repository analysis.",
      "language": "Python",
      "languages": "Python",
      "frameworks": null,
      "package_managers": null,
      "confidence": "90%"
    }
    """
    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice(raw_content)]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=RepositoryAnalystResult,
        )
        assert result.summary == "Python CLI tool for repository analysis."
        assert result.primary_language == "Python"
        assert result.languages == ["Python"]
        assert result.frameworks == []
        assert result.package_managers == []
        assert result.confidence == 0.9
        assert result.components == []


def test_ollama_generate_structured_debug_diagnostics_on_failure() -> None:
    """Verify debug mode emits raw response preview and validation details on failure."""
    from erboard.llm.errors import StructuredOutputError

    emitted: list[str] = []
    provider = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
        debug=True,
        debug_sink=emitted.append,
    )
    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice('{"findings": "not-a-list"}')]
    mock_resp.usage = None

    with patch.object(provider.client.chat.completions, "create", return_value=mock_resp):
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


def test_ollama_generate_structured_falls_back_when_json_schema_rejected() -> None:
    """Verify provider falls back to json_object when endpoint rejects json_schema."""
    provider = OllamaProvider(
        model="huihui_ai/qwen3.5-abliterated:4b",
        base_url="http://localhost:11434",
    )
    mock_resp = MagicMock()
    mock_resp.choices = [_make_mock_choice('{"findings": []}')]
    mock_resp.usage = None

    calls: list[dict[str, Any]] = []

    def mock_create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if kwargs.get("response_format", {}).get("type") == "json_schema":
            raise Exception("Endpoint does not support json_schema")
        return mock_resp

    with patch.object(provider.client.chat.completions, "create", side_effect=mock_create):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="user",
            response_model=DummyResponseModel,
        )
        assert result.findings == []
        assert len(calls) == 2
        assert calls[0]["response_format"]["type"] == "json_schema"
        assert calls[1]["response_format"]["type"] == "json_object"


def test_ollama_self_healing_retry_on_invalid_json() -> None:
    """Verify Ollama provider retries on invalid JSON with repair instruction and succeeds."""
    provider = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
        debug=True,
    )
    emitted: list[str] = []
    provider.debug_sink = emitted.append
    provider.active_agent = "developer-experience"

    resp1 = MagicMock()
    resp1.choices = [_make_mock_choice("invalid json string from ollama")]
    resp1.usage = None

    resp2 = MagicMock()
    resp2.choices = [_make_mock_choice('{"findings": ["repaired-ollama-finding"]}')]
    resp2.usage = None

    calls: list[dict[str, Any]] = []

    def mock_create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if len(calls) == 1:
            return resp1
        return resp2

    with patch.object(provider.client.chat.completions, "create", side_effect=mock_create):
        result = provider.generate_structured(
            system_prompt="system",
            user_prompt="review code",
            response_model=DummyResponseModel,
        )

    assert result.findings == ["repaired-ollama-finding"]
    assert len(calls) == 2
    retry_user_msg = calls[1]["messages"][1]["content"]
    assert "CRITICAL RETRY INSTRUCTION" in retry_user_msg
    assert "review code" in retry_user_msg
    all_debug = "\n".join(emitted)
    assert "⚠ [developer-experience] Invalid JSON from LLM (attempt 1/" in all_debug


def test_is_ollama_cloud_model_in_ollama_module() -> None:
    from erboard.llm.providers.ollama import is_ollama_cloud_model

    assert is_ollama_cloud_model("nemotron-3-super:cloud") is True
    assert is_ollama_cloud_model("gemma4:31b-cloud") is True
    assert is_ollama_cloud_model("gpt-oss:120b") is False
    assert is_ollama_cloud_model("qwen2.5-coder:7b") is False


def test_check_ollama_fatal_error_cases() -> None:
    from erboard.llm.vertex_diagnostics import check_ollama_fatal_error

    # Case A: Local model 404
    is_fatal, title, body = check_ollama_fatal_error(
        Exception("404 model 'gpt-oss:120b' not found"),
        model="gpt-oss:120b",
        base_url="http://localhost:11434",
    )
    assert is_fatal is True
    assert "Ollama Request Error" in title
    assert "✗ Ollama model not found: 'gpt-oss:120b' (HTTP 404)." in body
    assert "Using: Ollama (http://localhost:11434)" in body
    assert "ollama pull gpt-oss:120b" in body
    assert "ollama list" in body

    # Case A: Cloud model 404
    is_fatal, title, body = check_ollama_fatal_error(
        Exception("404 model 'nemotron-3-super:cloud' not found"),
        model="nemotron-3-super:cloud",
        base_url="http://localhost:11434",
    )
    assert is_fatal is True
    assert "ollama pull nemotron-3-super:cloud" in body
    assert "ollama signin" in body

    # Case B: Cloud model 401/403
    is_fatal, title, body = check_ollama_fatal_error(
        Exception("401 unauthorized: cloud session expired"),
        model="nemotron-3-super:cloud",
        base_url="http://localhost:11434",
    )
    assert is_fatal is True
    assert "✗ Ollama Cloud authentication required for 'nemotron-3-super:cloud'." in body
    assert "ollama signin" in body

    # Case C: Connection refused
    is_fatal, title, body = check_ollama_fatal_error(
        ConnectionRefusedError("Connection refused to 127.0.0.1:11434"),
        model="qwen2.5-coder:7b",
        base_url="http://localhost:11434",
    )
    assert is_fatal is True
    assert "✗ Could not connect to Ollama server at http://localhost:11434." in body
    assert "ollama serve" in body
