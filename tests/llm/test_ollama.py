from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from erb.llm.providers.ollama import OllamaProvider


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
