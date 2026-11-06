from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from erb.core.agent import AgentResult
from erb.llm.errors import (
    LLMConfigurationError,
    LLMResponseError,
    StructuredOutputError,
)
from erb.llm.gemini import GeminiProvider
from erb.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
)


def _create_provider(client: Mock) -> GeminiProvider:
    provider = object.__new__(GeminiProvider)
    provider.model = "test-model"
    provider.client = client

    return provider


def test_gemini_requires_api_key() -> None:
    with pytest.raises(
        LLMConfigurationError,
        match="ERB_GEMINI_API_KEY",
    ):
        GeminiProvider(
            api_key=None,
            model="gemini-3.1-flash-lite",
        )


def test_gemini_message_split() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="You are an engineer.",
            ),
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Analyze this repository.",
            ),
        ],
        model="test-model",
    )

    system, user = GeminiProvider._split_messages(
        request,
    )

    assert system == "You are an engineer."
    assert user == "Analyze this repository."


def test_gemini_requires_user_message() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="System only.",
            ),
        ],
        model="test-model",
    )

    with pytest.raises(
        LLMResponseError,
        match="at least one user message",
    ):
        GeminiProvider._split_messages(request)


def test_gemini_prepares_response_schema() -> None:
    schema = {
        "type": "object",
        "additionalProperties": True,
        "properties": {
            "data": {
                "type": "object",
                "additionalProperties": True,
            },
        },
    }

    prepared = GeminiProvider._prepare_response_schema(schema)

    assert "additionalProperties" not in prepared
    assert "additionalProperties" not in prepared["properties"]["data"]
    assert schema["additionalProperties"] is True


def test_generate_structured_uses_pydantic_response_schema() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": "done", "findings": []}',
    )
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="You are an architecture reviewer.",
            ),
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    result = provider.generate_structured(
        request,
        AgentResult,
    )

    assert result.summary == "done"
    assert result.findings == []

    config = client.models.generate_content.call_args.kwargs["config"]

    assert config.response_mime_type == "application/json"
    assert config.response_schema is AgentResult
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_generate_structured_rejects_invalid_response() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": 123, "findings": []}',
    )
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    with pytest.raises(
        StructuredOutputError,
        match="failed AgentResult validation",
    ):
        provider.generate_structured(
            request,
            AgentResult,
        )


def test_generate_structured_rejects_empty_response() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(text="")
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    with pytest.raises(
        StructuredOutputError,
        match="empty structured response",
    ):
        provider.generate_structured(
            request,
            AgentResult,
        )


def test_build_config_disables_gemini_afc() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )
    provider = GeminiProvider(
        api_key="test-key",
        model="test-model",
    )

    config = provider._build_config(
        request,
        response_schema=None,
        system_instruction="Review the repository.",
    )

    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_structured_config_disables_gemini_afc() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": "done", "findings": []}',
    )
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    provider.generate_structured(request, AgentResult)

    config = client.models.generate_content.call_args.kwargs["config"]
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_generate_disables_gemini_afc() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text="Analysis complete.",
    )
    provider = _create_provider(client)

    provider.generate(user_prompt="Review repository.")

    config = client.models.generate_content.call_args.kwargs["config"]
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_gemini_self_healing_retry_on_invalid_json() -> None:
    client = Mock()
    resp1 = SimpleNamespace(text="invalid json string")
    resp2 = SimpleNamespace(text='{"summary": "recovered summary", "findings": []}')
    client.models.generate_content.side_effect = [resp1, resp2]

    provider = _create_provider(client)
    provider.debug = True
    emitted: list[str] = []
    provider.debug_sink = emitted.append
    provider.active_agent = "code-quality"

    result = provider.generate_structured(
        user_prompt="Review this repository.",
        response_model=AgentResult,
    )

    assert result.summary == "recovered summary"
    assert client.models.generate_content.call_count == 2
    retry_content = client.models.generate_content.call_args_list[1].kwargs["contents"]
    assert "CRITICAL RETRY INSTRUCTION" in retry_content
    all_debug = "\n".join(emitted)
    assert "⚠ [code-quality] Invalid JSON from LLM (attempt 1/" in all_debug
