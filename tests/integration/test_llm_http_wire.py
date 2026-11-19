from __future__ import annotations

import json

import pytest
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    InternalServerError,
    PermissionDeniedError,
)

from erboard.core.agent import AgentResult
from erboard.llm.errors import StructuredOutputError
from erboard.llm.models import LLMUsage
from erboard.llm.providers.ollama import OllamaProvider
from erboard.llm.providers.openrouter import OpenRouterProvider
from tests.support.fake_llm import FakeLLMServer, RecordedRequest, Reply


@pytest.fixture(autouse=True)
def fast_retry_delays(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure retry loops never real-sleep during tests."""
    monkeypatch.setattr("time.sleep", lambda s: None)


# ---------------------------------------------------------------------------
# 1. Structured Round Trip & Token Usage
# ---------------------------------------------------------------------------


def test_ollama_structured_round_trip(fake_llm: FakeLLMServer) -> None:
    """Verify structured call parses Pydantic model, sets token usage, and sends json_schema."""
    # Arrange
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=0,
    )

    # Act
    result = provider.generate_structured(
        system_prompt="You are the Security Review Agent for ERBoard.",
        user_prompt="Evidence ID: ev-1\nPath: src/main.py\nReview for flaws.",
        response_model=AgentResult,
    )

    # Assert visible result
    assert isinstance(result, AgentResult)
    assert result.agent_name == "security"
    assert provider.last_usage == LLMUsage(input_tokens=120, output_tokens=45, total_tokens=165)

    # Assert wire requests side effects
    assert len(fake_llm.recorded_requests) == 1
    req = fake_llm.recorded_requests[0]
    assert req.path == "/v1/chat/completions"
    assert req.json_body.get("model") == "fake-model"
    rf = req.json_body.get("response_format", {})
    assert rf.get("type") == "json_schema"
    assert rf.get("json_schema", {}).get("name") == "AgentResult"
    assert rf.get("json_schema", {}).get("strict") is True


# ---------------------------------------------------------------------------
# 2. Self-Healing Format Retry
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bad_payload", "error_desc"),
    [
        (
            (
                "<think>Thinking process interrupted midway...</think>\n"
                '{"findings": [{"category": "invalid_category", "severity": "super_critical", '
                '"title":'
            ),
            "truncated_invalid_json",
        ),
        (
            "I analyzed your code and found no security vulnerabilities at all.",
            "prose_only",
        ),
        (
            json.dumps(
                {
                    "summary": "Valid",
                    "score": "invalid_not_a_float",
                    "findings": "not_a_list",
                }
            ),
            "schema_violation",
        ),
    ],
)
def test_self_healing_format_retry_success_on_second_request(
    fake_llm: FakeLLMServer,
    bad_payload: str,
    error_desc: str,
) -> None:
    """Verify format retry triggers a corrective prompt on attempt 2 and succeeds."""
    # Arrange
    call_count = 0

    def mock_override(req: RecordedRequest) -> Reply | None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return Reply.completion(bad_payload)
        return None  # Fallback to default clean review on attempt 2

    fake_llm.overrides.append(mock_override)
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=1,  # Allows format retry attempts
    )

    # Act
    result = provider.generate_structured(
        system_prompt="You are the Security Review Agent for ERBoard.",
        user_prompt="Initial prompt text",
        response_model=AgentResult,
    )

    # Assert
    assert isinstance(result, AgentResult)
    assert len(fake_llm.recorded_requests) == 2
    req1 = fake_llm.recorded_requests[0]
    req2 = fake_llm.recorded_requests[1]

    # Corrective instruction appended making attempt 2 user prompt strictly longer
    assert len(req2.user_prompt) > len(req1.user_prompt)
    assert "CRITICAL RETRY INSTRUCTION" in req2.user_prompt


def test_fenced_and_think_block_parsed_in_single_request(fake_llm: FakeLLMServer) -> None:
    """Valid JSON wrapped in <think> tags and markdown ```json fences parses in 1 request."""
    # Arrange
    wrapped_json = (
        "<think>Inspecting file boundaries...</think>\n"
        "```json\n"
        '{"agent_name": "reliability", "summary": "Clean", "score": 5.0, "findings": []}\n'
        "```\n"
    )
    fake_llm.overrides.append(lambda req: Reply.completion(wrapped_json))
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=2,
    )

    # Act
    result = provider.generate_structured(
        system_prompt="You are the Reliability Review Agent for ERBoard.",
        user_prompt="Review file",
        response_model=AgentResult,
    )

    # Assert
    assert isinstance(result, AgentResult)
    assert result.summary == "Clean"
    assert len(fake_llm.recorded_requests) == 1


# ---------------------------------------------------------------------------
# 3. HTTP 429 Rate Limiting & 503 Overload Recovery
# ---------------------------------------------------------------------------


def test_http_429_retry_after_zero_recovers(fake_llm: FakeLLMServer) -> None:
    """Verify HTTP 429 with Retry-After header triggers retry and recovers cleanly."""
    # Arrange
    call_count = 0

    def rate_limit_override(req: RecordedRequest) -> Reply | None:
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            return Reply.error(
                429,
                message="Rate limit exceeded",
                error_type="rate_limit_exceeded",
                headers={"retry-after": "0"},
            )
        return None

    fake_llm.overrides.append(rate_limit_override)
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=3,
    )

    # Act
    result = provider.generate_structured(
        system_prompt="You are the Security Review Agent for ERBoard.",
        user_prompt="Review code",
        response_model=AgentResult,
    )

    # Assert
    assert isinstance(result, AgentResult)
    # Total wire requests will be greater than 2 due to format fallback on each 429 attempt
    assert len(fake_llm.recorded_requests) > 2


def test_http_503_overload_then_200_recovers(fake_llm: FakeLLMServer) -> None:
    """Verify 503 Service Unavailable triggers retry and succeeds on next attempt."""
    # Arrange
    call_count = 0

    def overload_override(req: RecordedRequest) -> Reply | None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return Reply.error(503, message="Service temporarily overloaded", headers={})
        return None

    fake_llm.overrides.append(overload_override)
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=2,
    )

    # Act
    result = provider.generate_structured(
        system_prompt="You are the Security Review Agent for ERBoard.",
        user_prompt="Review code",
        response_model=AgentResult,
    )

    # Assert
    assert isinstance(result, AgentResult)
    assert len(fake_llm.recorded_requests) >= 2


def test_http_500_persistent_surfaces_error(fake_llm: FakeLLMServer) -> None:
    """Verify persistent 500 error exhausts retries and raises InternalServerError."""
    # Arrange
    fake_llm.overrides.append(lambda req: Reply.error(500, "Persistent internal error"))
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=1,
    )

    # Act & Assert
    with pytest.raises(InternalServerError):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )


def test_hung_request_exceeding_timeout_surfaces_timeout_error(fake_llm: FakeLLMServer) -> None:
    """Verify a hung request exceeding timeout raises APITimeoutError or APIConnectionError."""
    # Arrange: delay server response by 0.3s with client timeout 0.05s
    fake_llm.overrides.append(
        lambda req: Reply(
            status=200,
            body={"id": "fake", "choices": [{"message": {"content": "{}"}}]},
            delay=0.3,
        )
    )
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        timeout=0.05,
        max_retries=0,
    )

    # Act & Assert
    with pytest.raises((APITimeoutError, APIConnectionError)):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )


# ---------------------------------------------------------------------------
# 4. Authentication / Permission Errors & Fail-Fast Behavior (401 / 403)
# ---------------------------------------------------------------------------


def test_ollama_401_desired_single_request_with_zero_retries(fake_llm: FakeLLMServer) -> None:
    """401 Unauthorized fails fast on the very first HTTP request with max_retries=0."""
    fake_llm.overrides.append(lambda req: Reply.error(401, "Unauthorized"))
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=0,
    )
    with pytest.raises(AuthenticationError):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )
    assert len(fake_llm.recorded_requests) == 1


@pytest.mark.parametrize("provider_type", ["ollama", "openrouter"])
@pytest.mark.parametrize(
    "status_code,expected_exc",
    [(401, AuthenticationError), (403, PermissionDeniedError)],
)
@pytest.mark.parametrize("max_retries", [0, 3])
def test_auth_errors_fail_fast_single_wire_request(
    fake_llm: FakeLLMServer,
    provider_type: str,
    status_code: int,
    expected_exc: type[Exception],
    max_retries: int,
) -> None:
    """Verify 401 and 403 fail fast after exactly 1 wire request across providers and retries."""
    msg = "Unauthorized" if status_code == 401 else "Forbidden / Permission Denied"
    fake_llm.overrides.append(lambda req: Reply.error(status_code, msg))

    if provider_type == "ollama":
        provider = OllamaProvider(
            model="fake-model",
            base_url=fake_llm.base_url,
            max_retries=max_retries,
        )
    else:
        provider = OpenRouterProvider(
            api_key="test-auth-key",
            model="fake-model",
            base_url=f"{fake_llm.base_url}/v1",
            max_retries=max_retries,
        )

    with pytest.raises(expected_exc):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )

    # Must make exactly 1 request regardless of max_retries (no retries, no format fallback)
    assert len(fake_llm.recorded_requests) == 1


def test_http_400_json_schema_fallback_succeeds_on_second_request(
    fake_llm: FakeLLMServer,
) -> None:
    """Regression test: HTTP 400 on json_schema falls back to json_object and succeeds."""
    calls = 0

    def schema_fallback_override(req: RecordedRequest) -> Reply | None:
        nonlocal calls
        calls += 1
        fmt = req.json_body.get("response_format")
        if fmt and fmt.get("type") == "json_schema":
            return Reply.error(400, "json_schema response_format is not supported")
        return None

    fake_llm.overrides.append(schema_fallback_override)
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=0,
    )
    res = provider.generate_structured(
        system_prompt="You are the Security Review Agent for ERBoard.",
        user_prompt="Review code",
        response_model=AgentResult,
    )
    assert isinstance(res, AgentResult)
    assert len(fake_llm.recorded_requests) == 2
    assert (
        fake_llm.recorded_requests[0].json_body.get("response_format", {}).get("type")
        == "json_schema"
    )
    assert (
        fake_llm.recorded_requests[1].json_body.get("response_format", {}).get("type")
        == "json_object"
    )


def test_openrouter_http_400_json_schema_fallback_succeeds(
    fake_llm: FakeLLMServer,
) -> None:
    """Regression test: OpenRouter HTTP 400 on json_schema falls back and succeeds."""
    calls = 0

    def schema_fallback_override(req: RecordedRequest) -> Reply | None:
        nonlocal calls
        calls += 1
        fmt = req.json_body.get("response_format")
        if fmt and fmt.get("type") == "json_schema":
            return Reply.error(400, "json_schema response_format is not supported")
        return None

    fake_llm.overrides.append(schema_fallback_override)
    provider = OpenRouterProvider(
        api_key="test-key",
        model="fake-model",
        base_url=f"{fake_llm.base_url}/v1",
        max_retries=0,
    )
    res = provider.generate_structured(
        system_prompt="You are the Security Review Agent.",
        user_prompt="Review code",
        response_model=AgentResult,
    )
    assert isinstance(res, AgentResult)
    assert len(fake_llm.recorded_requests) == 2


# ---------------------------------------------------------------------------
# 5. Malformed & Streaming-Shaped Bodies
# ---------------------------------------------------------------------------


def test_malformed_empty_choices_raises_without_hang(fake_llm: FakeLLMServer) -> None:
    """Verify response with empty choices array raises cleanly without hanging."""
    fake_llm.overrides.append(
        lambda req: Reply(
            status=200,
            body={
                "id": "fake",
                "choices": [],
                "usage": {"prompt_tokens": 5, "completion_tokens": 0},
            },
        )
    )
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=0,
    )

    with pytest.raises((StructuredOutputError, RuntimeError, IndexError)):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )


def test_malformed_null_content_raises_without_hang(fake_llm: FakeLLMServer) -> None:
    """Verify response with message content=None raises StructuredOutputError without hang."""
    fake_llm.overrides.append(
        lambda req: Reply(
            status=200,
            body={
                "id": "fake",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": None}}],
            },
        )
    )
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=0,
    )

    with pytest.raises(StructuredOutputError):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )


def test_non_json_body_raises_json_decode_error(fake_llm: FakeLLMServer) -> None:
    """Verify HTTP 200 with raw HTML/text body surfaces an error without hanging."""
    fake_llm.overrides.append(
        lambda req: Reply(
            status=200,
            body="<html><body>502 Bad Gateway</body></html>",
            headers={"content-type": "text/html"},
        )
    )
    provider = OllamaProvider(
        model="fake-model",
        base_url=fake_llm.base_url,
        max_retries=0,
    )

    with pytest.raises(StructuredOutputError):
        provider.generate_structured(
            system_prompt="You are the Security Review Agent for ERBoard.",
            user_prompt="Review code",
            response_model=AgentResult,
        )


# ---------------------------------------------------------------------------
# 6. OpenRouter ZDR Wire Contract & Bearer Auth
# ---------------------------------------------------------------------------


def test_openrouter_zdr_true_sends_provider_payload(fake_llm: FakeLLMServer) -> None:
    """Verify OpenRouter with ZDR=True sends 'provider': {'zdr': true} and Bearer auth."""
    # Arrange
    provider = OpenRouterProvider(
        api_key="sk-or-test-key-12345",
        model="anthropic/claude-3.5-sonnet",
        base_url=f"{fake_llm.base_url}/v1",
        max_retries=0,
        zdr=True,
    )

    # Act
    res = provider.generate_structured(
        system_prompt="You are the Security Review Agent.",
        user_prompt="Review code",
        response_model=AgentResult,
    )

    # Assert
    assert isinstance(res, AgentResult)
    assert len(fake_llm.recorded_requests) == 1
    req = fake_llm.recorded_requests[0]
    assert req.headers.get("authorization") == "Bearer sk-or-test-key-12345"
    assert req.json_body.get("provider") == {"zdr": True}


def test_openrouter_zdr_false_omits_provider_payload(fake_llm: FakeLLMServer) -> None:
    """Verify OpenRouter with ZDR=False omits the provider key from the request body."""
    # Arrange
    provider = OpenRouterProvider(
        api_key="sk-or-test-key-12345",
        model="anthropic/claude-3.5-sonnet",
        base_url=f"{fake_llm.base_url}/v1",
        max_retries=0,
        zdr=False,
    )

    # Act
    res = provider.generate_structured(
        system_prompt="You are the Security Review Agent.",
        user_prompt="Review code",
        response_model=AgentResult,
    )

    # Assert
    assert isinstance(res, AgentResult)
    assert len(fake_llm.recorded_requests) == 1
    req = fake_llm.recorded_requests[0]
    assert "provider" not in req.json_body


def test_openrouter_zdr_with_free_model_rejected_before_traffic(fake_llm: FakeLLMServer) -> None:
    """Verify configuring OpenRouter ZDR with a :free model raises before sending traffic."""
    from pathlib import Path

    from erboard.llm.errors import LLMConfigurationError
    from erboard.review.config import resolve_review_config

    with pytest.raises(LLMConfigurationError, match="cannot be used with ':free' models"):
        resolve_review_config(
            repository=Path("."),
            provider="openrouter",
            model="google/gemini-flash:free",
            zdr=True,
        )

    # Assert zero requests made over wire
    assert len(fake_llm.recorded_requests) == 0


# ---------------------------------------------------------------------------
# 7. Diagnostic Isolation
# ---------------------------------------------------------------------------


def test_ollama_404_diagnostic_isolation_does_not_render_vertex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify an Ollama 404 diagnostic renders Ollama panel and never Vertex diagnostics."""
    from erboard.llm.vertex_diagnostics import check_ollama_fatal_error

    # Set ERB_VERTEX_API_KEY to test isolation
    monkeypatch.setenv("ERB_VERTEX_API_KEY", "vertex-test-key-leak")

    exc = Exception("Error 404: model 'nonexistent:latest' not found, try pulling it first")
    is_fatal, panel_title, panel_body = check_ollama_fatal_error(
        exc,
        model="nonexistent:latest",
        base_url="http://localhost:11434",
    )

    assert is_fatal is True
    assert "Ollama" in panel_title
    assert "Vertex" not in panel_title
    assert "Vertex" not in panel_body
    assert "vertex-test-key-leak" not in panel_body
