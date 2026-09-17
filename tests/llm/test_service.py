from erb.llm.mock import MockLLMProvider
from erb.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
)
from erb.llm.service import LLMService


def test_llm_service_delegates_to_provider() -> None:
    provider = MockLLMProvider(
        response="Architecture looks healthy.",
    )

    service = LLMService(
        provider,
    )

    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review architecture.",
            ),
        ],
        model="mock-model",
    )

    response = service.generate(
        request,
    )

    assert response.content == ("Architecture looks healthy.")

    assert response.model == "mock-model"


def test_mock_provider_is_deterministic() -> None:
    provider = MockLLMProvider(
        response="test response",
    )

    service = LLMService(
        provider,
    )

    request = LLMRequest(
        messages=[],
        model="test-model",
    )

    first = service.generate(request)
    second = service.generate(request)

    assert first.content == second.content
    assert first.provider == second.provider
