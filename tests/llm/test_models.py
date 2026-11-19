import pytest
from pydantic import ValidationError

from erboard.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMProvider,
    LLMRequest,
)


def test_llm_request_is_valid() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="You are an engineering reviewer.",
            ),
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
        model="test-model",
    )

    assert request.model == "test-model"
    assert len(request.messages) == 2
    assert request.temperature is None


def test_llm_request_rejects_invalid_temperature() -> None:
    with pytest.raises(ValidationError):
        LLMRequest(
            messages=[],
            model="test-model",
            temperature=-1.0,
        )


def test_provider_enum() -> None:
    assert LLMProvider.GEMINI.value == "gemini"
    assert LLMProvider.OPENAI.value == "openai"
    assert LLMProvider.OLLAMA.value == "ollama"
