from __future__ import annotations

import logging
import math
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import httpx
import pytest
from openai import (
    APIConnectionError,
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    RateLimitError,
    UnprocessableEntityError,
)
from pydantic import BaseModel

from erboard.llm.errors import LLMProviderError, StructuredOutputError
from erboard.llm.providers.gemini import GeminiProvider
from erboard.llm.providers.ollama import OllamaProvider
from erboard.llm.providers.openrouter import OpenRouterProvider
from erboard.llm.retry import (
    RetryBudget,
    _compute_retry_delay,
    _extract_retry_delay,
    create_retry_budget,
    execute_with_retry,
)
from tests.support.fake_llm import FakeLLMServer, Reply


class _Payload(BaseModel):
    summary: str
    findings: list[str] = []


class _FakeClock:
    def __init__(self, initial: float = 0.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _RateLimitError(Exception):
    def __init__(self, msg: str = "429 RESOURCE_EXHAUSTED", retry_after: float | None = None):
        super().__init__(msg)
        self.status_code = 429
        if retry_after is not None:
            self.retry_after = retry_after


class _OverloadError(Exception):
    def __init__(self, msg: str = "503 UNAVAILABLE"):
        super().__init__(msg)
        self.status_code = 503


def test_retry_budget_methods_and_clamping() -> None:
    clock = _FakeClock(100.0)
    budget = RetryBudget(max_total_attempts=0, max_wall_clock_seconds=20.0, clock=clock)

    assert budget.max_total_attempts == 1
    assert budget.started_at == 100.0
    assert budget.elapsed_seconds() == 0.0
    assert budget.remaining_attempts() == 1
    assert budget.remaining_seconds() == 20.0
    assert budget.exhaustion_reason() is None
    assert budget.is_exhausted() is False
    assert budget.clamp_sleep_delay(5.0) == 5.0
    assert budget.clamp_sleep_delay(20.0) is None
    assert budget.clamp_sleep_delay(25.0) is None

    clock.advance(5.0)
    assert budget.elapsed_seconds() == 5.0
    assert budget.remaining_seconds() == 15.0
    assert budget.clamp_sleep_delay(14.5) == 14.5
    assert budget.clamp_sleep_delay(15.0) is None

    assert budget.record_attempt() == 1
    assert budget.remaining_attempts() == 0
    assert budget.exhaustion_reason() == "attempt_budget"
    assert budget.is_exhausted() is True
    assert budget.clamp_sleep_delay(1.0) is None

    unbounded = RetryBudget(max_total_attempts=3, max_wall_clock_seconds=None, clock=clock)
    assert unbounded.remaining_seconds() is None
    assert unbounded.clamp_sleep_delay(-2.0) == 0.0
    assert unbounded.clamp_sleep_delay(120.0) == 120.0


def test_create_retry_budget_defaults() -> None:
    clock = _FakeClock(10.0)

    b_zero = create_retry_budget(max_retries=0, timeout=60.0, clock=clock)
    assert b_zero.max_total_attempts == 1
    assert b_zero.max_wall_clock_seconds == 180.0

    b_neg = create_retry_budget(max_retries=-2, timeout=None, clock=clock)
    assert b_neg.max_total_attempts == 1
    assert b_neg.max_wall_clock_seconds == 300.0

    b_default = create_retry_budget(max_retries=2, timeout=0.05, clock=clock)
    assert b_default.max_total_attempts == 6
    assert b_default.max_wall_clock_seconds == 120.0

    b_three = create_retry_budget(max_retries=3, timeout=300.0, clock=clock)
    assert b_three.max_total_attempts == 8
    assert b_three.max_wall_clock_seconds == 900.0


def test_nested_retry_amplification_halted_at_attempt_budget(
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _FakeClock()
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        clock.advance(seconds)

    budget = create_retry_budget(
        max_retries=2,
        max_total_attempts=6,
        max_wall_clock_seconds=1000.0,
        clock=clock,
    )

    calls = 0

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls in (1, 2):
            raise _RateLimitError(retry_after=1.0)
        if calls == 3:
            return "invalid-json-1"
        if calls in (4, 5):
            raise _OverloadError()
        return "invalid-json-2"

    caplog.set_level(logging.WARNING, logger="erboard.llm.retry")

    # Simulate outer 5-iteration format loop wrapping execute_with_retry
    with pytest.raises(StructuredOutputError):
        for _format_attempt in range(1, 6):
            if budget.is_exhausted():
                raise StructuredOutputError("budget exhausted")
            raw = execute_with_retry(
                op,
                max_retries=2,
                agent_name="test-agent",
                clock=clock,
                sleeper=sleeper,
                retry_budget=budget,
            )
            if raw != "valid":
                if budget.is_exhausted():
                    raise StructuredOutputError("budget exhausted after attempt")
                continue

    assert calls == 6
    assert budget.attempts_used == 6
    assert budget.exhaustion_reason() == "attempt_budget"

    # Also verify direct execute_with_retry hits attempt_budget at exact limit with log event
    caplog.clear()
    clock2 = _FakeClock()
    sleeps2: list[float] = []
    budget2 = RetryBudget(max_total_attempts=6, max_wall_clock_seconds=1000.0, clock=clock2)
    # Burn 4 attempts first
    for _ in range(4):
        budget2.record_attempt()

    calls2 = 0

    def always_429() -> str:
        nonlocal calls2
        calls2 += 1
        raise _RateLimitError(retry_after=1.0)

    with pytest.raises(_RateLimitError):
        execute_with_retry(
            always_429,
            max_retries=5,
            agent_name="test-agent",
            clock=clock2,
            sleeper=sleeps2.append,
            retry_budget=budget2,
        )

    assert calls2 == 2
    assert budget2.attempts_used == 6
    assert len(sleeps2) == 1

    budget_logs = [
        rec for rec in caplog.records if getattr(rec, "erb_event", None) == "retry_budget_exhausted"
    ]
    assert len(budget_logs) == 1
    assert budget_logs[0].erb_data["reason"] == "attempt_budget"
    assert budget_logs[0].erb_data["attempts_used"] == 6
    assert budget_logs[0].erb_data["max_total_attempts"] == 6

    captured = capsys.readouterr()
    assert captured.out == ""


def test_wall_clock_deadline_aborts_before_sleeping(
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _FakeClock(0.0)
    sleeps: list[float] = []
    budget = RetryBudget(max_total_attempts=6, max_wall_clock_seconds=10.0, clock=clock)

    calls = 0

    def slow_429() -> str:
        nonlocal calls
        calls += 1
        clock.advance(2.0)  # remaining = 8.0s
        raise _RateLimitError("429 RESOURCE_EXHAUSTED", retry_after=10.0)  # delay = 12.0s >= 8.0s

    caplog.set_level(logging.WARNING, logger="erboard.llm.retry")

    with pytest.raises(_RateLimitError):
        execute_with_retry(
            slow_429,
            max_retries=3,
            agent_name="deadline-agent",
            clock=clock,
            sleeper=sleeps.append,
            retry_budget=budget,
        )

    assert calls == 1
    assert sleeps == []

    budget_logs = [
        rec for rec in caplog.records if getattr(rec, "erb_event", None) == "retry_budget_exhausted"
    ]
    assert len(budget_logs) == 1
    assert budget_logs[0].erb_data["reason"] == "wall_clock_deadline"
    assert budget_logs[0].erb_data["requested_delay_seconds"] == 12.0

    captured = capsys.readouterr()
    assert captured.out == ""


@pytest.mark.parametrize(
    ("exc_factory", "expected_exc"),
    [
        (lambda: _RateLimitError("429 RESOURCE_EXHAUSTED"), _RateLimitError),
        (lambda: _OverloadError("503 UNAVAILABLE"), _OverloadError),
        (lambda: ConnectionError("connection reset"), ConnectionError),
    ],
)
def test_max_retries_zero_budget_strictly_one_attempt_zero_sleeps(
    exc_factory: Any,
    expected_exc: type[Exception],
) -> None:
    clock = _FakeClock(0.0)
    sleeps: list[float] = []
    budget = create_retry_budget(max_retries=0, clock=clock)

    calls = 0

    def failing() -> str:
        nonlocal calls
        calls += 1
        raise exc_factory()

    with pytest.raises(expected_exc):
        execute_with_retry(
            failing,
            max_retries=0,
            clock=clock,
            sleeper=sleeps.append,
            retry_budget=budget,
        )

    assert calls == 1
    assert budget.attempts_used == 1
    assert sleeps == []


def test_normal_recovery_within_budget_succeeds() -> None:
    clock = _FakeClock(0.0)
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        clock.advance(seconds)

    budget = create_retry_budget(max_retries=2, timeout=60.0, clock=clock)
    calls = 0

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _RateLimitError(retry_after=3.0)
        if calls == 2:
            return "bad-json"
        if calls == 3:
            raise _OverloadError()
        return '{"summary": "ok"}'

    # Format attempt 1: 429 then malformed JSON (2 calls)
    first_raw = execute_with_retry(
        op,
        max_retries=2,
        clock=clock,
        sleeper=sleeper,
        retry_budget=budget,
    )
    assert first_raw == "bad-json"
    assert not budget.is_exhausted()

    # Format attempt 2: 503 then valid JSON (2 calls, total 4 <= 6)
    second_raw = execute_with_retry(
        op,
        max_retries=2,
        clock=clock,
        sleeper=sleeper,
        retry_budget=budget,
    )
    assert second_raw == '{"summary": "ok"}'
    assert calls == 4
    assert budget.attempts_used == 4
    assert sleeps == [5.0, 15.0]


def test_gemini_provider_nested_retries_bounded(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)

    client = Mock()
    calls = 0
    debug_msgs: list[str] = []

    def scripted_generate_content(**kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls in (1, 3, 5):
            raise ConnectionError(f"transient connection failure #{calls}")
        return SimpleNamespace(text="not valid json")

    client.models.generate_content.side_effect = scripted_generate_content
    provider = object.__new__(GeminiProvider)
    provider.model = "test-model"
    provider.client = client
    provider.max_retries = 2
    provider.timeout = 60.0
    provider.debug = True
    provider.debug_sink = debug_msgs.append
    provider.active_agent = "security"

    caplog.set_level(logging.ERROR, logger="erboard.llm.providers.gemini")

    with pytest.raises(StructuredOutputError):
        provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_Payload,
        )

    assert calls == 6
    assert not any("attempt 3/5" in msg for msg in debug_msgs)
    budget_logs = [
        rec for rec in caplog.records if getattr(rec, "erb_event", None) == "retry_budget_exhausted"
    ]
    assert len(budget_logs) == 1
    assert budget_logs[0].erb_data["reason"] == "attempt_budget"
    assert budget_logs[0].erb_data["attempts_used"] == 6
    assert capsys.readouterr().out == ""


def test_gemini_provider_nested_429_hits_budget_without_amplification(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)

    client = Mock()
    calls = 0

    def scripted_generate_content(**kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls in (1, 2, 4, 5):
            raise _RateLimitError(retry_after=1.0)
        if calls == 3:
            return SimpleNamespace(text="not json")
        raise _RateLimitError(retry_after=1.0)

    client.models.generate_content.side_effect = scripted_generate_content
    provider = object.__new__(GeminiProvider)
    provider.model = "test-model"
    provider.client = client
    provider.max_retries = 2
    provider.timeout = 60.0

    caplog.set_level(logging.WARNING, logger="erboard.llm.retry")

    with pytest.raises(LLMProviderError):
        provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_Payload,
        )

    assert calls == 6
    assert capsys.readouterr().out == ""


def test_openrouter_provider_nested_retries_bounded(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)

    debug_msgs: list[str] = []
    provider = OpenRouterProvider(
        api_key="test-key",
        model="cohere/north-mini-code:free",
        base_url="https://openrouter.ai/api/v1",
        timeout=60.0,
        max_retries=2,
        debug=True,
        debug_sink=debug_msgs.append,
    )
    provider.active_agent = "reliability"

    calls = 0

    def scripted_parse(**kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls in (1, 3, 5):
            raise ConnectionError(f"connection reset #{calls}")
        resp = MagicMock()
        choice = MagicMock()
        choice.message = MagicMock(content="malformed json", parsed=None)
        resp.choices = [choice]
        resp.usage = None
        return resp

    caplog.set_level(logging.ERROR, logger="erboard.llm.providers.openrouter")

    with (
        patch.object(provider.client.beta.chat.completions, "parse", side_effect=scripted_parse),
        patch.object(
            provider.client.chat.completions,
            "create",
            side_effect=AssertionError("unexpected fallback create call"),
        ),
    ):
        with pytest.raises(StructuredOutputError):
            provider.generate_structured(
                system_prompt="sys",
                user_prompt="usr",
                response_model=_Payload,
            )

    assert calls == 6
    assert not any("attempt 3/5" in msg for msg in debug_msgs)
    budget_logs = [
        rec for rec in caplog.records if getattr(rec, "erb_event", None) == "retry_budget_exhausted"
    ]
    assert len(budget_logs) == 1
    assert budget_logs[0].erb_data["reason"] == "attempt_budget"
    assert budget_logs[0].erb_data["attempts_used"] == 6
    assert capsys.readouterr().out == ""


def test_ollama_provider_nested_retries_bounded(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)

    debug_msgs: list[str] = []
    provider = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
        timeout=120.0,
        max_retries=2,
        debug=True,
        debug_sink=debug_msgs.append,
    )
    provider.active_agent = "maintainability"

    calls = 0

    def scripted_create(**kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls in (1, 3, 5):
            raise TimeoutError(f"request timeout #{calls}")
        resp = MagicMock()
        choice = MagicMock()
        choice.message = MagicMock(content="malformed json", thinking=None, model_extra={})
        resp.choices = [choice]
        resp.usage = None
        return resp

    caplog.set_level(logging.ERROR, logger="erboard.llm.providers.ollama")

    with patch.object(provider.client.chat.completions, "create", side_effect=scripted_create):
        with pytest.raises(StructuredOutputError):
            provider.generate_structured(
                system_prompt="sys",
                user_prompt="usr",
                response_model=_Payload,
            )

    assert calls == 6
    assert not any("attempt 3/5" in msg for msg in debug_msgs)
    budget_logs = [
        rec for rec in caplog.records if getattr(rec, "erb_event", None) == "retry_budget_exhausted"
    ]
    assert len(budget_logs) == 1
    assert budget_logs[0].erb_data["reason"] == "attempt_budget"
    assert budget_logs[0].erb_data["attempts_used"] == 6
    assert capsys.readouterr().out == ""


def test_providers_max_retries_zero_single_attempt_on_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)

    # 1. GeminiProvider
    g_client = Mock()
    g_client.models.generate_content.return_value = SimpleNamespace(text="bad json")
    g_prov = object.__new__(GeminiProvider)
    g_prov.model = "test-model"
    g_prov.client = g_client
    g_prov.max_retries = 0
    g_prov.timeout = 60.0
    with pytest.raises(StructuredOutputError):
        g_prov.generate_structured(system_prompt="sys", user_prompt="usr", response_model=_Payload)
    assert g_client.models.generate_content.call_count == 1

    # 2. OpenRouterProvider
    or_prov = OpenRouterProvider(
        api_key="test-key",
        model="cohere/north-mini-code:free",
        base_url="https://openrouter.ai/api/v1",
        max_retries=0,
    )
    or_resp = MagicMock()
    or_resp.choices = [MagicMock(message=MagicMock(content="bad json", parsed=None))]
    or_resp.usage = None
    with (
        patch.object(
            or_prov.client.beta.chat.completions, "parse", return_value=or_resp
        ) as or_parse,
        patch.object(
            or_prov.client.chat.completions,
            "create",
            side_effect=AssertionError("unexpected fallback create call"),
        ),
    ):
        with pytest.raises(StructuredOutputError):
            or_prov.generate_structured(
                system_prompt="sys", user_prompt="usr", response_model=_Payload
            )
    assert or_parse.call_count == 1

    # 3. OllamaProvider
    ol_prov = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
        max_retries=0,
    )
    ol_resp = MagicMock()
    ol_resp.choices = [
        MagicMock(message=MagicMock(content="bad json", thinking=None, model_extra={}))
    ]
    ol_resp.usage = None
    with patch.object(ol_prov.client.chat.completions, "create", return_value=ol_resp) as ol_create:
        with pytest.raises(StructuredOutputError):
            ol_prov.generate_structured(
                system_prompt="sys", user_prompt="usr", response_model=_Payload
            )
    assert ol_create.call_count == 1


def test_providers_recover_within_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)

    # 1. GeminiProvider recovers after 1 connection error + 1 invalid JSON
    g_client = Mock()
    g_calls = 0

    def g_side_effect(**kwargs: Any) -> Any:
        nonlocal g_calls
        g_calls += 1
        if g_calls == 1:
            raise ConnectionError("blip")
        if g_calls == 2:
            return SimpleNamespace(text="not json")
        return SimpleNamespace(text='{"summary": "gemini-ok", "findings": []}')

    g_client.models.generate_content.side_effect = g_side_effect
    g_prov = object.__new__(GeminiProvider)
    g_prov.model = "test-model"
    g_prov.client = g_client
    g_prov.max_retries = 2
    g_prov.timeout = 60.0
    g_res = g_prov.generate_structured(
        system_prompt="sys", user_prompt="usr", response_model=_Payload
    )
    assert g_res.summary == "gemini-ok"
    assert g_calls == 3

    # 2. OpenRouterProvider recovers after 1 connection error + 1 invalid JSON
    or_prov = OpenRouterProvider(
        api_key="test-key",
        model="cohere/north-mini-code:free",
        base_url="https://openrouter.ai/api/v1",
        max_retries=2,
    )
    or_calls = 0

    def or_side_effect(**kwargs: Any) -> Any:
        nonlocal or_calls
        or_calls += 1
        if or_calls == 1:
            raise ConnectionError("connection reset")
        content = "not json" if or_calls == 2 else '{"summary": "or-ok", "findings": []}'
        resp = MagicMock()
        resp.choices = [MagicMock(message=MagicMock(content=content, parsed=None))]
        resp.usage = None
        return resp

    with (
        patch.object(
            or_prov.client.beta.chat.completions,
            "parse",
            side_effect=or_side_effect,
        ),
        patch.object(
            or_prov.client.chat.completions,
            "create",
            side_effect=AssertionError("unexpected fallback create call"),
        ),
    ):
        or_res = or_prov.generate_structured(
            system_prompt="sys", user_prompt="usr", response_model=_Payload
        )
    assert or_res.summary == "or-ok"
    assert or_calls == 3

    # 3. OllamaProvider recovers after 1 timeout + 1 invalid JSON
    ol_prov = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
        max_retries=2,
    )
    ol_calls = 0

    def ol_side_effect(**kwargs: Any) -> Any:
        nonlocal ol_calls
        ol_calls += 1
        if ol_calls == 1:
            raise TimeoutError("timeout")
        content = "not json" if ol_calls == 2 else '{"summary": "ol-ok", "findings": []}'
        resp = MagicMock()
        resp.choices = [
            MagicMock(message=MagicMock(content=content, thinking=None, model_extra={}))
        ]
        resp.usage = None
        return resp

    with patch.object(ol_prov.client.chat.completions, "create", side_effect=ol_side_effect):
        ol_res = ol_prov.generate_structured(
            system_prompt="sys", user_prompt="usr", response_model=_Payload
        )
    assert ol_res.summary == "ol-ok"
    assert ol_calls == 3


@pytest.mark.parametrize("provider_type", ["openrouter", "ollama"])
@pytest.mark.parametrize(
    ("status_code", "max_retries", "expected_wire_calls"),
    [
        (429, 0, 1),
        (503, 0, 1),
        (429, 2, 5),
        (503, 2, 4),
    ],
)
def test_providers_do_not_bypass_retry_budget_via_format_fallback(
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    provider_type: str,
    status_code: int,
    max_retries: int,
    expected_wire_calls: int,
) -> None:
    """429/503 must not trigger 3x json_schema -> json_object -> plain wire amplification."""
    monkeypatch.setattr("time.sleep", lambda _s: None)
    fake_llm.overrides.append(
        lambda _req: Reply.error(
            status_code,
            "rate limit" if status_code == 429 else "server unavailable",
            headers={"retry-after": "1"} if status_code == 429 else {},
        )
    )

    if provider_type == "openrouter":
        provider = OpenRouterProvider(
            api_key="test-key",
            model="cohere/north-mini-code:free",
            base_url=f"{fake_llm.base_url}/v1",
            max_retries=max_retries,
        )
    else:
        provider = OllamaProvider(
            model="qwen2.5-coder:3b",
            base_url=fake_llm.base_url,
            max_retries=max_retries,
        )

    expected_exc = RateLimitError if status_code == 429 else InternalServerError
    with pytest.raises(expected_exc):
        provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_Payload,
        )

    assert len(fake_llm.recorded_requests) == expected_wire_calls


def test_openrouter_and_ollama_inner_fallback_blocks_abort_on_transient_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After a 400/422 schema downgrade, transient/server errors must not fall back to plain."""
    monkeypatch.setattr("time.sleep", lambda _s: None)
    req = httpx.Request("POST", "https://example.invalid/v1/chat/completions")

    def _status_err(status: int, cls: type[Any]) -> Any:
        return cls(
            f"HTTP {status}",
            response=httpx.Response(status, request=req),
            body={"error": {"message": f"HTTP {status}"}},
        )

    transient_errors: list[Exception] = [
        _status_err(429, RateLimitError),
        _status_err(503, InternalServerError),
        _status_err(500, InternalServerError),
        httpx.HTTPStatusError(
            "408 Request Timeout",
            request=req,
            response=httpx.Response(408, request=req),
        ),
        APITimeoutError(request=req),
        APIConnectionError(request=req),
        ConnectionError("reset"),
        TimeoutError("timed out"),
        OSError("network unreachable"),
    ]

    for err in transient_errors:
        # 1. OpenRouterProvider: parse() rejects schema with 400 -> json_object hits transient err
        or_prov = OpenRouterProvider(
            api_key="test-key",
            model="cohere/north-mini-code:free",
            base_url="https://openrouter.ai/api/v1",
            max_retries=0,
        )
        with (
            patch.object(
                or_prov.client.beta.chat.completions,
                "parse",
                side_effect=_status_err(400, BadRequestError),
            ),
            patch.object(
                or_prov.client.chat.completions,
                "create",
                side_effect=err,
            ) as or_create,
        ):
            with pytest.raises(type(err)):
                or_prov.generate_structured(
                    system_prompt="sys", user_prompt="usr", response_model=_Payload
                )
        assert or_create.call_count == 1

        # 2. OllamaProvider: json_schema rejected with 422 -> json_object hits transient err
        ol_prov = OllamaProvider(
            model="qwen2.5-coder:3b",
            base_url="http://localhost:11434",
            max_retries=0,
        )
        ol_calls = 0

        def ol_side_effect(exc_to_raise: Exception = err, **_kwargs: Any) -> Any:
            nonlocal ol_calls
            ol_calls += 1
            if ol_calls == 1:
                raise _status_err(422, UnprocessableEntityError)
            raise exc_to_raise

        with patch.object(ol_prov.client.chat.completions, "create", side_effect=ol_side_effect):
            with pytest.raises(type(err)):
                ol_prov.generate_structured(
                    system_prompt="sys", user_prompt="usr", response_model=_Payload
                )
        assert ol_calls == 2


def test_openrouter_empty_parse_fallback_error_does_not_double_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty parse() falling back to create() must not trigger a second fallback on 429."""
    monkeypatch.setattr("time.sleep", lambda _s: None)
    or_prov = OpenRouterProvider(
        api_key="test-key",
        model="cohere/north-mini-code:free",
        base_url="https://openrouter.ai/api/v1",
        max_retries=0,
    )
    empty_parse_resp = MagicMock()
    empty_parse_resp.choices = [MagicMock(message=MagicMock(content="", parsed=None))]
    empty_parse_resp.usage = None

    with (
        patch.object(
            or_prov.client.beta.chat.completions,
            "parse",
            return_value=empty_parse_resp,
        ),
        patch.object(
            or_prov.client.chat.completions,
            "create",
            side_effect=_RateLimitError(),
        ) as or_create,
    ):
        with pytest.raises(_RateLimitError):
            or_prov.generate_structured(
                system_prompt="sys", user_prompt="usr", response_model=_Payload
            )
    assert or_create.call_count == 1


def test_sleep_with_progress_skips_countdown_when_time_sleep_monkeypatched(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Monkeypatched time.sleep must be called once with full delay and emit zero stderr frames."""
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", sleeps.append)

    calls = 0

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _RateLimitError(retry_after=3.0)  # delay = 5.0s
        return "ok"

    result = execute_with_retry(op, max_retries=1)
    assert result == "ok"
    assert sleeps == [5.0]
    err = capsys.readouterr().err
    assert "⏳" not in err
    assert "\r" not in err


def test_max_retries_zero_does_not_retry_429_without_budget() -> None:
    """max_retries=0 must fail on first 429 even when retry_budget is None."""
    sleeps: list[float] = []
    calls = 0

    def op() -> str:
        nonlocal calls
        calls += 1
        raise _RateLimitError("429 RESOURCE_EXHAUSTED")

    with pytest.raises(_RateLimitError):
        execute_with_retry(op, max_retries=0, sleeper=sleeps.append, retry_budget=None)

    assert calls == 1
    assert sleeps == []


def test_pre_exhausted_retry_budget_rejected_before_operation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Pre-exhausted RetryBudget (attempt or wall-clock) must abort before operation() runs."""
    caplog.set_level(logging.WARNING, logger="erboard.llm.retry")

    # 1. Attempt-exhausted budget
    budget_attempts = RetryBudget(max_total_attempts=2, clock=lambda: 0.0)
    budget_attempts.record_attempt()
    budget_attempts.record_attempt()
    called = 0

    def op() -> str:
        nonlocal called
        called += 1
        return "should-not-run"

    with pytest.raises(LLMProviderError, match="attempt_budget"):
        execute_with_retry(op, max_retries=3, agent_name="sec", retry_budget=budget_attempts)

    assert called == 0
    assert budget_attempts.attempts_used == 2
    assert any(getattr(r, "erb_event", None) == "retry_budget_exhausted" for r in caplog.records)

    # 2. Wall-clock-exhausted budget
    caplog.clear()
    clock = _FakeClock(10.0)
    budget_clock = RetryBudget(max_total_attempts=5, max_wall_clock_seconds=5.0, clock=clock)
    clock.advance(5.0)

    with pytest.raises(LLMProviderError, match="wall_clock_deadline"):
        execute_with_retry(
            op,
            max_retries=3,
            agent_name="sec",
            clock=clock,
            retry_budget=budget_clock,
        )

    assert called == 0
    assert budget_clock.attempts_used == 0
    assert any(getattr(r, "erb_event", None) == "retry_budget_exhausted" for r in caplog.records)


def test_dynamic_default_clock_honors_monkeypatched_time_monotonic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default clock on RetryBudget, create_retry_budget, and execute_with_retry is dynamic."""
    fake_now = 50.0
    monkeypatch.setattr("time.monotonic", lambda: fake_now)
    monkeypatch.setattr("time.sleep", lambda s: None)

    direct = RetryBudget(max_total_attempts=3, max_wall_clock_seconds=10.0)
    created = create_retry_budget(max_retries=2, max_wall_clock_seconds=10.0)
    assert direct.started_at == 50.0
    assert created.started_at == 50.0

    fake_now += 4.0
    assert direct.elapsed_seconds() == 4.0
    assert created.remaining_seconds() == 6.0

    # Advancing time.monotonic inside operation() triggers wall_clock_deadline in execute_with_retry
    calls = 0

    def op() -> str:
        nonlocal calls, fake_now
        calls += 1
        fake_now += 7.0  # total elapsed = 11.0 >= 10.0
        raise ConnectionError("blip")

    with pytest.raises(ConnectionError):
        execute_with_retry(op, max_retries=3, retry_budget=created)

    assert calls == 1
    assert created.exhaustion_reason() == "wall_clock_deadline"


def test_providers_negative_max_retries_normalized_to_single_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Negative max_retries must normalize total_format_attempts to 1 across all 3 providers."""
    monkeypatch.setattr("time.sleep", lambda _s: None)

    # 1. GeminiProvider
    g_client = Mock()
    g_client.models.generate_content.return_value = SimpleNamespace(text="bad json")
    g_prov = object.__new__(GeminiProvider)
    g_prov.model = "test-model"
    g_prov.client = g_client
    g_prov.max_retries = -3
    g_prov.timeout = 60.0
    with pytest.raises(StructuredOutputError):
        g_prov.generate_structured(system_prompt="sys", user_prompt="usr", response_model=_Payload)
    assert g_client.models.generate_content.call_count == 1

    # 2. OpenRouterProvider
    or_prov = OpenRouterProvider(
        api_key="test-key",
        model="cohere/north-mini-code:free",
        base_url="https://openrouter.ai/api/v1",
        max_retries=-3,
    )
    or_resp = MagicMock()
    or_resp.choices = [MagicMock(message=MagicMock(content="bad json", parsed=None))]
    or_resp.usage = None
    with (
        patch.object(
            or_prov.client.beta.chat.completions, "parse", return_value=or_resp
        ) as or_parse,
        patch.object(
            or_prov.client.chat.completions,
            "create",
            side_effect=AssertionError("unexpected fallback create call"),
        ),
    ):
        with pytest.raises(StructuredOutputError):
            or_prov.generate_structured(
                system_prompt="sys", user_prompt="usr", response_model=_Payload
            )
    assert or_parse.call_count == 1

    # 3. OllamaProvider
    ol_prov = OllamaProvider(
        model="qwen2.5-coder:3b",
        base_url="http://localhost:11434",
        max_retries=-3,
    )
    ol_resp = MagicMock()
    ol_resp.choices = [
        MagicMock(message=MagicMock(content="bad json", thinking=None, model_extra={}))
    ]
    ol_resp.usage = None
    with patch.object(ol_prov.client.chat.completions, "create", return_value=ol_resp) as ol_create:
        with pytest.raises(StructuredOutputError):
            ol_prov.generate_structured(
                system_prompt="sys", user_prompt="usr", response_model=_Payload
            )
    assert ol_create.call_count == 1


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: SimpleNamespace(
            response=SimpleNamespace(headers={"Retry-After": "inf"}),
            details=None,
            args=("429",),
        ),
        lambda: SimpleNamespace(
            response=SimpleNamespace(headers={"Retry-After": "1e309"}),
            details=None,
            args=("429",),
        ),
        lambda: SimpleNamespace(
            response=SimpleNamespace(headers={"retry-after": "NaN"}),
            details=None,
            args=("429",),
        ),
        lambda: _RateLimitError("429 RESOURCE_EXHAUSTED", retry_after=float("inf")),
        lambda: _RateLimitError(f"429 RESOURCE_EXHAUSTED retry-after: {'9' * 400}"),
        lambda: SimpleNamespace(
            retry_after=None,
            response=None,
            details=[{"retryDelay": "inf"}],
            args=("429",),
        ),
    ],
)
def test_non_finite_retry_after_values_ignored_without_overflow(exc_factory: Any) -> None:
    """Non-finite Retry-After values (inf, 1e309, NaN) must never raise OverflowError."""
    exc = exc_factory()
    # Build a real Exception if exc_factory returned a SimpleNamespace
    if not isinstance(exc, Exception):
        wrapper = _RateLimitError("429 RESOURCE_EXHAUSTED")
        wrapper.response = getattr(exc, "response", None)
        wrapper.details = getattr(exc, "details", None)
        exc = wrapper

    extracted = _extract_retry_delay(exc)
    assert extracted is None

    computed = _compute_retry_delay(
        exc,
        attempt=1,
        is_rate_limit=True,
        is_overload=False,
        base_delay=2.0,
        overload_base_delay=15.0,
        max_delay=60.0,
    )
    assert math.isfinite(computed)
    assert computed == 65.0
