import json

import pytest

from erboard.agents.repository_analyst.models import (
    RepositoryAnalystResult,
)
from erboard.llm.errors import StructuredOutputError
from erboard.llm.mock import MockLLMProvider
from erboard.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
)
from erboard.llm.service import LLMService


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


def test_llm_service_validates_structured_output() -> None:
    payload = {
        "summary": "A TypeScript service.",
        "primary_language": "TypeScript",
        "languages": ["TypeScript"],
        "frameworks": ["Express"],
        "package_managers": ["npm"],
        "components": [],
        "interactions": [],
        "architectural_patterns": [],
        "strengths": [],
        "risks_to_investigate": [],
        "unknowns": [],
        "confidence": 0.9,
    }

    provider = MockLLMProvider(
        response=json.dumps(payload),
    )

    service = LLMService(
        provider,
    )

    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Analyze repository.",
            ),
        ],
        model="mock-model",
    )

    result = service.generate_structured(
        request,
        RepositoryAnalystResult,
    )

    assert isinstance(
        result,
        RepositoryAnalystResult,
    )

    assert result.primary_language == "TypeScript"
    assert result.frameworks == ["Express"]
    assert result.confidence == 0.9


def test_llm_service_rejects_invalid_structured_output() -> None:
    provider = MockLLMProvider(
        response='{"confidence": "not-a-number"}',
    )

    service = LLMService(
        provider,
    )

    request = LLMRequest(
        messages=[],
        model="mock-model",
    )

    with pytest.raises(StructuredOutputError):
        service.generate_structured(
            request,
            RepositoryAnalystResult,
        )
