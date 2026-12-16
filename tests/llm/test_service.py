import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from erboard.agents.repository_analyst.models import (
    RepositoryAnalystResult,
)
from erboard.llm import resolve_llm_usage
from erboard.llm.errors import StructuredOutputError
from erboard.llm.mock import MockLLMProvider
from erboard.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
    LLMUsage,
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


def test_resolve_llm_usage_precedence() -> None:
    u_result = LLMUsage(input_tokens=10, output_tokens=5, total_tokens=15)
    u_getter = LLMUsage(input_tokens=20, output_tokens=10, total_tokens=30)
    u_attr = LLMUsage(input_tokens=40, output_tokens=20, total_tokens=60)

    class _ProviderBoth:
        last_usage = u_attr

        def get_last_usage(self) -> LLMUsage:
            return u_getter

    class _ProviderAttrOnly:
        last_usage = u_attr

    # 1. result.usage wins over llm.get_last_usage() and llm.last_usage
    assert resolve_llm_usage(SimpleNamespace(usage=u_result), _ProviderBoth()) == u_result

    # 2. llm.get_last_usage() wins over llm.last_usage when result has no valid usage
    assert resolve_llm_usage(SimpleNamespace(usage=None), _ProviderBoth()) == u_getter
    assert resolve_llm_usage(None, _ProviderBoth()) == u_getter

    # 3. llm.last_usage used when get_last_usage() absent or returns non-LLMUsage
    assert resolve_llm_usage(SimpleNamespace(usage=None), _ProviderAttrOnly()) == u_attr

    # 4. None when neither result nor llm provides LLMUsage
    assert resolve_llm_usage(None, None) is None
    assert resolve_llm_usage(SimpleNamespace(usage=None), SimpleNamespace(last_usage=None)) is None


def test_resolve_llm_usage_handles_magic_mock_safely() -> None:
    u_attr = LLMUsage(input_tokens=100, output_tokens=50, total_tokens=150)

    # Unconfigured MagicMock get_last_usage() returns a MagicMock, not LLMUsage -> falls through
    mock_llm = MagicMock()
    mock_llm.last_usage = u_attr

    assert resolve_llm_usage(None, mock_llm) == u_attr
    assert resolve_llm_usage(MagicMock(), mock_llm) == u_attr

    # LLMService wrapping MagicMock delegates cleanly
    service = LLMService(mock_llm)
    assert service.get_last_usage() == u_attr

    # Non-LLMUsage values fall through cleanly to None
    bad_result = SimpleNamespace(usage={"input_tokens": 10})
    bad_llm = SimpleNamespace(get_last_usage=lambda: "not-usage", last_usage=42)
    assert resolve_llm_usage(bad_result, bad_llm) is None


def test_resolve_llm_usage_does_not_resurrect_stale_last_usage_when_getter_returns_none() -> None:
    stale_usage = LLMUsage(input_tokens=99, output_tokens=11, total_tokens=110)

    class _ResetProvider:
        last_usage = stale_usage

        def get_last_usage(self) -> LLMUsage | None:
            return None

    provider = _ResetProvider()
    assert resolve_llm_usage(None, provider) is None
    assert resolve_llm_usage(SimpleNamespace(usage=None), provider) is None

    # A valid result.usage still takes precedence over getter() returning None
    fresh_usage = LLMUsage(input_tokens=5, output_tokens=2, total_tokens=7)
    assert resolve_llm_usage(SimpleNamespace(usage=fresh_usage), provider) == fresh_usage
