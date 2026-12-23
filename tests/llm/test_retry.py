from __future__ import annotations

import pytest

from erboard.llm.errors import LLMConfigurationError
from erboard.llm.retry import execute_with_retry, is_auth_error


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


def test_retry_rate_limit_respects_suggested_delay_with_buffer() -> None:
    calls = 0
    slept_delays: list[float] = []

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError(
                "429 RESOURCE_EXHAUSTED: Generate content input tokens per minute limit "
                "exceeded on Free Tier, limit: 250000. Please retry in 48.33667532s."
            )
        return "success"

    result = execute_with_retry(
        op,
        max_retries=1,
        sleeper=slept_delays.append,
    )

    assert result == "success"
    assert len(slept_delays) == 1
    # ceil(48.33667532) + 2.0 = 51.0s
    assert slept_delays[0] == 51.0


def test_retry_rate_limit_extracts_from_details_retry_delay() -> None:
    calls = 0
    slept_delays: list[float] = []

    class GeminiRpcError(Exception):
        def __init__(self) -> None:
            super().__init__("429 RESOURCE_EXHAUSTED")
            self.code = 429
            self.details = [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "48s"}
            ]

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise GeminiRpcError()
        return "success"

    result = execute_with_retry(
        op,
        max_retries=1,
        sleeper=slept_delays.append,
    )

    assert result == "success"
    assert len(slept_delays) == 1
    # ceil(48) + 2.0 = 50.0s
    assert slept_delays[0] == 50.0


def test_retry_rate_limit_defaults_to_65s_when_no_delay_specified() -> None:
    calls = 0
    slept_delays: list[float] = []

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: Quota exceeded for model.")
        return "success"

    result = execute_with_retry(
        op,
        max_retries=1,
        sleeper=slept_delays.append,
    )

    assert result == "success"
    assert len(slept_delays) == 1
    assert slept_delays[0] == 65.0


def test_retry_rate_limit_allows_extra_attempts_for_429() -> None:
    calls = 0
    slept_delays: list[float] = []

    def op() -> str:
        nonlocal calls
        calls += 1
        if calls < 4:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: Please retry in 10.0s.")
        return "success"

    # max_retries is 1, but rate limit allows up to 5 total attempts
    result = execute_with_retry(
        op,
        max_retries=1,
        sleeper=slept_delays.append,
    )

    assert result == "success"
    assert calls == 4
    assert len(slept_delays) == 3
    assert all(d == 12.0 for d in slept_delays)


def test_adaptive_rate_pacer_paid_key_fast_path_zero_wait() -> None:
    """Verify that with no 429 errors discovered, wait time is always 0.0s for paid keys."""
    from erboard.llm.rate_pacer import AdaptiveRatePacer

    pacer = AdaptiveRatePacer()
    assert pacer.discovered_tpm_limit is None
    assert pacer.discovered_rpm_limit is None

    # First request: large chunk
    wait = pacer.calculate_wait(estimated_input_tokens=150_000, now=100.0)
    assert wait == 0.0

    # Record first request completion
    pacer.record_request(call_start_time=100.0, call_end_time=115.0, actual_input_tokens=150_000)

    # Next request immediately after: still 0.0s because no limit is discovered (paid fast path)
    wait2 = pacer.calculate_wait(estimated_input_tokens=140_000, now=115.0)
    assert wait2 == 0.0


def test_adaptive_rate_pacer_extract_quota_metadata_gemini_429() -> None:
    """Verify extracting retryDelay and quotaValue from Gemini RPC details structure."""
    from erboard.llm.rate_pacer import AdaptiveRatePacer, extract_quota_metadata

    class MockGoogleRpcError(Exception):
        def __init__(self) -> None:
            super().__init__("429 RESOURCE_EXHAUSTED")
            self.code = 429
            self.details = [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "32.5s"},
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {
                            "quotaMetric": "GenerateContentInputTokensPerMinute",
                            "quotaValue": "250000",
                        }
                    ],
                },
            ]

    exc = MockGoogleRpcError()
    meta = extract_quota_metadata(exc)
    assert meta["retry_delay"] == 32.5
    assert meta["quota_value"] == 250_000
    assert meta["quota_metric"] == "GenerateContentInputTokensPerMinute"

    pacer = AdaptiveRatePacer()
    pacer.handle_exception(exc)
    assert pacer.discovered_tpm_limit == 250_000


def test_adaptive_rate_pacer_extract_quota_metadata_from_message() -> None:
    """Verify extracting quota limits and retry delay from error message strings."""
    from erboard.llm.rate_pacer import AdaptiveRatePacer, extract_quota_metadata

    exc = RuntimeError(
        "Resource exhausted: 429 RESOURCE_EXHAUSTED. Generate content input tokens per minute "
        "limit exceeded on Free Tier, limit: 250000. Please retry in 48.33s."
    )
    meta = extract_quota_metadata(exc)
    assert meta["retry_delay"] == pytest.approx(48.33, rel=1e-2)
    assert meta["quota_value"] == 250_000

    pacer = AdaptiveRatePacer()
    pacer.handle_exception(exc)
    assert pacer.discovered_tpm_limit == 250_000


def test_adaptive_rate_pacer_sliding_window_wait_calculation_free_tier() -> None:
    """Verify exact sliding-window wait calculation when TPM threshold is approached."""
    from erboard.llm.rate_pacer import AdaptiveRatePacer

    # Discovered TPM limit 250,000 (headroom 0.92 -> threshold = 230,000)
    pacer = AdaptiveRatePacer(window_seconds=60.0, headroom_factor=0.92)
    pacer.discovered_tpm_limit = 250_000

    # Chunk 1: started at t=10.0, finished at t=28.0 with 160,000 tokens
    pacer.record_request(call_start_time=10.0, call_end_time=28.0, actual_input_tokens=160_000)

    # Chunk 2: estimated at 150,000 tokens. Total = 310,000 > 230,000 threshold.
    # Time needed to age out Chunk 1: 61.0 - (28.0 - 10.0) = 43.0s!
    wait = pacer.calculate_wait(estimated_input_tokens=150_000, now=28.0)
    assert wait == pytest.approx(43.0, abs=0.1)

    # Advance time to t=71.5s (> 10.0 + 61.0s), Chunk 1 ages out
    wait_after_window = pacer.calculate_wait(estimated_input_tokens=150_000, now=71.5)
    assert wait_after_window == 0.0


def test_adaptive_rate_pacer_zero_wait_when_within_headroom() -> None:
    """Verify that if tokens fit within 92% headroom, wait is 0s even with discovered limit."""
    from erboard.llm.rate_pacer import AdaptiveRatePacer

    pacer = AdaptiveRatePacer(window_seconds=60.0, headroom_factor=0.92)
    pacer.discovered_tpm_limit = 250_000

    # Chunk 1: 90,000 tokens
    pacer.record_request(call_start_time=10.0, call_end_time=20.0, actual_input_tokens=90_000)

    # Chunk 2: 90,000 tokens. Total = 180,000 <= 230,000 threshold.
    wait = pacer.calculate_wait(estimated_input_tokens=90_000, now=20.0)
    assert wait == 0.0


def test_is_overload_error_distinguishes_503_from_429_and_connection_error() -> None:
    from erboard.llm.errors import LLMProviderError
    from erboard.llm.retry import is_overload_error

    class FakeServerError(Exception):
        def __init__(self, message: str, *, code: int | None = None, status: str | None = None):
            super().__init__(message)
            self.code = code
            self.status = status

    assert is_overload_error(
        FakeServerError(
            "503 UNAVAILABLE. This model is currently experiencing high demand.",
            code=503,
        )
    )
    assert is_overload_error(FakeServerError("temporarily overloaded", status="UNAVAILABLE"))

    cause = FakeServerError("503 UNAVAILABLE", code=503)
    wrapped = LLMProviderError("Gemini request failed: high demand")
    wrapped.__cause__ = cause
    assert is_overload_error(wrapped)

    assert not is_overload_error(ConnectionError("socket hang up"))
    assert not is_overload_error(FakeServerError("429 RESOURCE_EXHAUSTED", code=429))


def test_retry_overload_503_uses_capacity_backoff_and_at_least_3_retries() -> None:
    class FakeServerError(Exception):
        def __init__(self, message: str, *, code: int = 503):
            super().__init__(message)
            self.code = code

    attempts = 0
    sleeps: list[float] = []
    debug_lines: list[str] = []

    def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts <= 3:
            raise FakeServerError(
                "503 UNAVAILABLE. This model is currently experiencing high demand."
            )
        return "healed"

    result = execute_with_retry(
        flaky,
        max_retries=1,
        agent_name="scalability",
        debug=True,
        debug_sink=debug_lines.append,
        clock=lambda: 0.0,
        sleeper=sleeps.append,
    )

    assert result == "healed"
    assert attempts == 4
    assert sleeps == [15.0, 30.0, 60.0]
    assert any("retrying in 15s" in line for line in debug_lines)
    assert any("retrying in 30s" in line for line in debug_lines)
    assert any("retrying in 60s" in line for line in debug_lines)
    assert any("attempt 4 succeeded" in line for line in debug_lines)


def test_retry_overload_503_exhausts_after_3_retries_with_respect_for_fast_override() -> None:
    sleeps: list[float] = []
    attempts = 0

    def always_503() -> str:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("503 UNAVAILABLE: overloaded")

    with pytest.raises(RuntimeError, match="503 UNAVAILABLE"):
        execute_with_retry(
            always_503,
            max_retries=2,
            overload_base_delay=0.01,
            max_delay=0.05,
            clock=lambda: 0.0,
            sleeper=sleeps.append,
        )

    assert attempts == 4
    assert sleeps == [0.01, 0.02, 0.04]


def test_is_auth_error_status_code_and_code() -> None:
    """Verify is_auth_error accurately identifies 401 and 403 errors across shapes."""

    class CustomStatusError(Exception):
        def __init__(self, msg: str, status_code: int) -> None:
            super().__init__(msg)
            self.status_code = status_code

    class CustomCodeError(Exception):
        def __init__(self, msg: str, code: int) -> None:
            super().__init__(msg)
            self.code = code

    # Direct 401 / 403 status_code
    assert is_auth_error(CustomStatusError("Unauthorized", 401)) is True
    assert is_auth_error(CustomStatusError("Forbidden", 403)) is True

    # Direct 401 / 403 code
    assert is_auth_error(CustomCodeError("Unauthorized", 401)) is True
    assert is_auth_error(CustomCodeError("Forbidden", 403)) is True

    # Non-auth status codes
    assert is_auth_error(CustomStatusError("Bad Request", 400)) is False
    assert is_auth_error(CustomStatusError("Not Found", 404)) is False
    assert is_auth_error(CustomStatusError("Rate Limit", 429)) is False
    assert is_auth_error(CustomStatusError("Internal", 500)) is False
    assert is_auth_error(CustomStatusError("Overload", 503)) is False

    # Chained cause and context
    cause_exc = CustomStatusError("Nested 401", 401)
    wrapped_cause = RuntimeError("wrapper")
    wrapped_cause.__cause__ = cause_exc
    assert is_auth_error(wrapped_cause) is True

    context_exc = CustomCodeError("Nested 403", 403)
    wrapped_context = RuntimeError("wrapper")
    wrapped_context.__context__ = context_exc
    assert is_auth_error(wrapped_context) is True

    # None and standard exceptions
    assert is_auth_error(None) is False
    assert is_auth_error(ValueError("value error")) is False
    assert is_auth_error(RuntimeError("runtime error")) is False


def test_retry_fails_fast_on_auth_error_without_retrying() -> None:
    """Verify execute_with_retry re-raises immediately on auth error with 0 retries."""

    class AuthError(Exception):
        status_code = 401

    calls = 0

    def op() -> None:
        nonlocal calls
        calls += 1
        raise AuthError("Unauthorized")

    with pytest.raises(AuthError):
        execute_with_retry(
            op,
            max_retries=5,
            agent_name="auth-test",
            base_delay=0.01,
        )

    # Must fail on the very first attempt without any retry
    assert calls == 1


def test_is_rate_limit_error_walks_exception_chain_and_handles_cycles() -> None:
    """Verify is_rate_limit_error detects wrapped 429 causes/contexts and guards cycles."""
    from erboard.llm.errors import LLMProviderError
    from erboard.llm.retry import is_rate_limit_error

    class Inner429Error(Exception):
        def __init__(self, msg: str, *, code: int | None = 429) -> None:
            super().__init__(msg)
            self.code = code

    # Explicit __cause__
    inner = Inner429Error("RESOURCE_EXHAUSTED: quota exceeded")
    wrapped_cause = LLMProviderError("request failed")
    wrapped_cause.__cause__ = inner
    assert is_rate_limit_error(wrapped_cause) is True

    # Implicit __context__
    wrapped_context = LLMProviderError("outer failure")
    wrapped_context.__context__ = Inner429Error("transient backend error", code=429)
    assert is_rate_limit_error(wrapped_context) is True

    # Cyclic non-429 chain terminates cleanly
    cyc_a = RuntimeError("alpha")
    cyc_b = RuntimeError("beta")
    cyc_a.__cause__ = cyc_b
    cyc_b.__cause__ = cyc_a
    assert is_rate_limit_error(cyc_a) is False


def test_execute_with_retry_handles_wrapped_429_delay_attempts_and_pacer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify wrapped 429 triggers 429 attempt limit, retryDelay, status_code log, and pacer."""
    import logging
    from unittest.mock import MagicMock

    from erboard.llm.errors import LLMProviderError

    class GeminiInner429(Exception):
        def __init__(self) -> None:
            super().__init__("429 RESOURCE_EXHAUSTED")
            self.code = 429
            self.details = [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "12s"}
            ]

    attempts = 0
    slept: list[float] = []
    mock_pacer = MagicMock()

    def flaky_wrapped_429() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 4:
            try:
                raise GeminiInner429()
            except GeminiInner429 as inner:
                raise LLMProviderError("provider request failed") from inner
        return "recovered"

    with caplog.at_level(logging.WARNING):
        result = execute_with_retry(
            flaky_wrapped_429,
            max_retries=1,
            sleeper=slept.append,
            rate_pacer=mock_pacer,
        )

    assert result == "recovered"
    assert attempts == 4
    # ceil(12s) + 2.0s buffer = 14.0s
    assert slept == [14.0, 14.0, 14.0]
    assert mock_pacer.handle_exception.call_count == 3
    scheduled_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "llm_retry_scheduled"
    ]
    assert len(scheduled_records) == 3
    assert all(getattr(r, "erb_data", {}).get("status_code") == 429 for r in scheduled_records)
