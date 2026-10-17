from __future__ import annotations

import pytest

from erb.llm.errors import LLMConfigurationError
from erb.llm.retry import execute_with_retry


def test_retry_succeeds_first_attempt() -> None:
    calls = 0
    debug_messages: list[str] = []

    def op() -> str:
        nonlocal calls
        calls += 1
        return "success"

    result = execute_with_retry(
        op,
        max_retries=2,
        agent_name="test-agent",
        debug=True,
        debug_sink=debug_messages.append,
    )

    assert result == "success"
    assert calls == 1
    # On first attempt success, no retry messages should be emitted
    assert debug_messages == []


def test_retry_succeeds_on_second_attempt_with_debug() -> None:
    calls = 0
    debug_messages: list[str] = []
    fake_time = 100.0

    def clock() -> float:
        return fake_time

    def sleeper(seconds: float) -> None:
        nonlocal fake_time
        fake_time += seconds

    def op() -> str:
        nonlocal calls, fake_time
        calls += 1
        if calls == 1:
            fake_time += 12.3
            raise ConnectionError("connection reset")
        fake_time += 3.1
        return "recovered"

    result = execute_with_retry(
        op,
        max_retries=2,
        agent_name="security",
        debug=True,
        debug_sink=debug_messages.append,
        base_delay=2.0,
        clock=clock,
        sleeper=sleeper,
    )

    assert result == "recovered"
    assert calls == 2
    assert len(debug_messages) == 2
    expected_attempt_1 = "[security] attempt 1 failed: ConnectionError after 12.3s — retrying in 2s"
    assert debug_messages[0] == expected_attempt_1
    assert debug_messages[1] == "[security] attempt 2 succeeded after 3.1s"


def test_retry_exhausted_raises_last_exception() -> None:
    calls = 0
    debug_messages: list[str] = []
    fake_time = 0.0

    def clock() -> float:
        return fake_time

    def sleeper(seconds: float) -> None:
        nonlocal fake_time
        fake_time += seconds

    def op() -> str:
        nonlocal calls, fake_time
        calls += 1
        fake_time += 1.0
        raise RuntimeError(f"error on attempt {calls}")

    with pytest.raises(RuntimeError, match="error on attempt 3"):
        execute_with_retry(
            op,
            max_retries=2,
            agent_name="cost",
            debug=True,
            debug_sink=debug_messages.append,
            base_delay=1.0,
            clock=clock,
            sleeper=sleeper,
        )

    assert calls == 3
    assert len(debug_messages) == 2
    assert "[cost] attempt 1 failed: RuntimeError" in debug_messages[0]
    assert "[cost] attempt 2 failed: RuntimeError" in debug_messages[1]


def test_non_retryable_exception_fails_immediately() -> None:
    calls = 0

    def op() -> str:
        nonlocal calls
        calls += 1
        raise LLMConfigurationError("Bad API key")

    with pytest.raises(LLMConfigurationError):
        execute_with_retry(
            op,
            max_retries=3,
        )

    assert calls == 1


def test_retry_no_debug_when_debug_false() -> None:
    calls = 0
    debug_messages: list[str] = []

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("fail once")
        return "ok"

    result = execute_with_retry(
        op,
        max_retries=1,
        debug=False,
        debug_sink=debug_messages.append,
        sleeper=lambda _: None,
    )

    assert result == "ok"
    assert calls == 2
    assert debug_messages == []


def test_retry_extracts_suggested_delay() -> None:
    calls = 0
    slept_delays: list[float] = []

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("Rate limit hit. Please retry in 35.5s.")
        return "success"

    result = execute_with_retry(
        op,
        max_retries=1,
        sleeper=slept_delays.append,
    )

    assert result == "success"
    assert len(slept_delays) == 1
    assert slept_delays[0] == 35.5
