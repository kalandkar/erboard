from __future__ import annotations

import logging
import math
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from erboard.llm.errors import LLMConfigurationError, LLMProviderError
from erboard.logging import get_logger, log_event

_logger = get_logger(__name__)
_REAL_TIME_SLEEP = time.sleep


def _default_clock() -> float:
    """Return current monotonic timestamp dynamically so test monkeypatches apply."""
    return time.monotonic()


def _build_non_fallback_exception_types() -> tuple[type[BaseException], ...]:
    types_list: list[type[BaseException]] = [
        ConnectionError,
        TimeoutError,
        OSError,
        LLMConfigurationError,
    ]
    try:
        from openai import APIConnectionError as _OpenAIAPIConnectionError

        types_list.append(_OpenAIAPIConnectionError)
    except ImportError:  # pragma: no cover
        pass
    return tuple(types_list)


_NON_FALLBACK_EXCEPTION_TYPES = _build_non_fallback_exception_types()

NON_RETRYABLE_EXCEPTIONS = (
    KeyboardInterrupt,
    SystemExit,
    LLMConfigurationError,
    ValueError,
    TypeError,
)


def is_auth_error(exc: BaseException | None) -> bool:
    """Check if exception represents a 401 Unauthorized or 403 Forbidden auth error."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        code = getattr(cur, "status_code", None)
        if code is None:
            code = getattr(cur, "code", None)
        if code in (401, 403):
            return True
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
    return False


def _matches_rate_limit_error(node: BaseException) -> bool:
    """Return True if a single exception node matches 429 or quota/TPM indicators."""
    if _extract_http_status_code(node) == 429:
        return True
    err_str = f"{node.__class__.__name__}: {node}".lower()
    indicators = (
        "429",
        "resource_exhausted",
        "resource exhausted",
        "quota_exceeded",
        "quota exceeded",
        "tokens per minute",
        "per minute limit",
        "tpm",
    )
    if any(ind in err_str for ind in indicators):
        return True
    if "rate" in err_str and "limit" in err_str and ("429" in err_str or "exceed" in err_str):
        return True

    details = getattr(node, "details", None)
    if details:
        details_str = str(details).lower()
        detail_indicators = ("429", "resource_exhausted", "quota", "tpm", "retrydelay")
        if any(ind in details_str for ind in detail_indicators):
            return True

    return False


def is_rate_limit_error(exc: Exception) -> bool:
    """Check if exception (or its cause/context chain) represents a 429 or quota/TPM error."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if _matches_rate_limit_error(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


_OVERLOAD_PHRASES = (
    "unavailable",
    "high demand",
    "overloaded",
    "capacity exhausted",
    "capacity exhaustion",
    "temporarily overloaded",
    "service unavailable",
)

_RETRY_DELAY_PATTERNS = (
    r"retry in\s+([0-9.]+)s",
    r"[\'\"]?retryDelay[\'\"]?\s*:\s*[\'\"]?([0-9.]+)s?",
    r"retry[_-]after\s*:\s*([0-9.]+)",
    r"retry[_-]after\s+([0-9.]+)s?",
)


def _matches_overload_error(cur: BaseException) -> bool:
    """Return True if a single exception node matches 503/capacity overload signals."""
    status_code = getattr(cur, "status_code", None) or getattr(cur, "code", None)
    if status_code in (503, 529):
        return True
    status_val = getattr(cur, "status", None)
    if isinstance(status_val, str) and status_val.strip().upper() == "UNAVAILABLE":
        return True

    parts = [f"{cur.__class__.__name__}: {cur}"]
    msg = getattr(cur, "message", None)
    if msg:
        parts.append(str(msg))
    details = getattr(cur, "details", None)
    if details:
        parts.append(str(details))

    combined = " ".join(parts).lower()
    if re.search(r"\b503\b", combined):
        return True
    return any(phrase in combined for phrase in _OVERLOAD_PHRASES)


def is_overload_error(exc: Exception) -> bool:
    """Check if exception represents a transient 503 / capacity / overload server error."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if _matches_overload_error(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _extract_http_status_code(node: BaseException) -> int | None:
    """Return integer HTTP status code attached to an exception node, if any."""
    for candidate in (
        getattr(node, "status_code", None),
        getattr(node, "code", None),
        getattr(getattr(node, "response", None), "status_code", None),
    ):
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            return candidate
    return None


def _extract_status_code_from_chain(exc: BaseException) -> int | None:
    """Return the first HTTP status code attached to `exc` or its cause/context chain."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        code = _extract_http_status_code(cur)
        if code is not None:
            return code
        cur = cur.__cause__ or cur.__context__
    return None


def _node_blocks_format_fallback(node: BaseException) -> bool:
    """Return True if an exception node is a transport, transient, or non-format error."""
    if isinstance(node, _NON_FALLBACK_EXCEPTION_TYPES):
        return True
    if any(cls.__name__ == "TransportError" for cls in type(node).__mro__):
        return True
    cls_name = type(node).__name__.lower()
    if "connection" in cls_name or "timeout" in cls_name:
        return True
    msg = str(node).lower()
    if "connection" in msg or "timeout" in msg or "timed out" in msg:
        return True
    status = _extract_http_status_code(node)
    return status is not None and status >= 400 and status not in (400, 422)


def is_non_format_fallback_error(exc: Exception) -> bool:
    """Return True if `exc` must re-raise immediately instead of downgrading response_format."""
    if is_auth_error(exc) or is_rate_limit_error(exc) or is_overload_error(exc):
        return True
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if _node_blocks_format_fallback(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


@dataclass
class RetryBudget:
    """Shared attempt and wall-clock circuit-breaker budget across nested retry loops."""

    max_total_attempts: int
    max_wall_clock_seconds: float | None = None
    clock: Callable[[], float] = _default_clock
    attempts_used: int = 0
    started_at: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        self.max_total_attempts = max(1, int(self.max_total_attempts))
        if self.max_wall_clock_seconds is not None:
            self.max_wall_clock_seconds = max(0.0, float(self.max_wall_clock_seconds))
        self.started_at = float(self.clock())

    def elapsed_seconds(self) -> float:
        """Return non-negative elapsed seconds since budget initialization."""
        return max(0.0, float(self.clock()) - self.started_at)

    def remaining_attempts(self) -> int:
        """Return remaining attempt capacity before hitting max_total_attempts."""
        return max(0, self.max_total_attempts - self.attempts_used)

    def remaining_seconds(self) -> float | None:
        """Return remaining wall-clock seconds, or None when unbounded."""
        if self.max_wall_clock_seconds is None:
            return None
        return max(0.0, self.max_wall_clock_seconds - self.elapsed_seconds())

    def exhaustion_reason(self) -> str | None:
        """Return 'attempt_budget', 'wall_clock_deadline', or None if budget remains."""
        if self.attempts_used >= self.max_total_attempts:
            return "attempt_budget"
        if (
            self.max_wall_clock_seconds is not None
            and self.elapsed_seconds() >= self.max_wall_clock_seconds
        ):
            return "wall_clock_deadline"
        return None

    def is_exhausted(self) -> bool:
        """Return True when either attempt or wall-clock budget has been exhausted."""
        return self.exhaustion_reason() is not None

    def record_attempt(self) -> int:
        """Record a single outbound attempt and return total attempts used."""
        self.attempts_used += 1
        return self.attempts_used

    def clamp_sleep_delay(self, delay: float) -> float | None:
        """Validate a planned retry sleep against remaining wall-clock budget."""
        if self.is_exhausted():
            return None
        if self.max_wall_clock_seconds is None:
            return max(0.0, delay)
        rem = self.remaining_seconds()
        if rem is None:
            return max(0.0, delay)
        if delay >= rem:
            return None
        return max(0.0, delay)


def create_retry_budget(
    *,
    max_retries: int,
    timeout: float | None = None,
    max_total_attempts: int | None = None,
    max_wall_clock_seconds: float | None = None,
    clock: Callable[[], float] = _default_clock,
) -> RetryBudget:
    """Create a RetryBudget sized from max_retries and provider timeout."""
    if max_total_attempts is not None:
        resolved_attempts = max(1, int(max_total_attempts))
    elif max_retries <= 0:
        resolved_attempts = 1
    else:
        resolved_attempts = max(6, 2 * (1 + max_retries))

    if max_wall_clock_seconds is not None:
        resolved_wall_clock = float(max_wall_clock_seconds)
    elif timeout is not None and timeout > 0:
        resolved_wall_clock = max(120.0, float(timeout) * 3.0)
    else:
        resolved_wall_clock = 300.0

    return RetryBudget(
        max_total_attempts=resolved_attempts,
        max_wall_clock_seconds=resolved_wall_clock,
        clock=clock,
    )


def _notify_rate_pacer(exc: Exception, rate_pacer: Any | None) -> None:
    """Forward 429 rate-limit exceptions to the active AdaptiveRatePacer."""
    if rate_pacer is not None:
        rate_pacer.handle_exception(exc)
        return
    try:
        from erboard.llm.rate_pacer import get_global_rate_pacer

        get_global_rate_pacer().handle_exception(exc)
    except Exception:
        pass


def _resolve_attempt_limits(max_retries: int) -> tuple[int, int, int]:
    """Compute (standard, rate_limit, overload) total attempt caps for one retry loop."""
    standard_total_attempts = 1 + max(0, max_retries)
    rate_limit_total_attempts = max(standard_total_attempts, 5) if max_retries > 0 else 1
    overload_total_attempts = max(standard_total_attempts, 4) if max_retries > 0 else 1
    return standard_total_attempts, rate_limit_total_attempts, overload_total_attempts


def _raise_if_pre_exhausted_budget(
    retry_budget: RetryBudget | None,
    *,
    prefix: str,
    next_attempt: int,
) -> None:
    """Abort before invoking `operation()` when a shared RetryBudget is already exhausted."""
    if retry_budget is None or not retry_budget.is_exhausted():
        return
    reason = retry_budget.exhaustion_reason()
    log_event(
        _logger,
        logging.WARNING,
        "retry_budget_exhausted",
        f"{prefix} retry budget exhausted ({reason}) before attempt {next_attempt}",
        data={
            "reason": reason,
            "attempts_used": retry_budget.attempts_used,
            "max_total_attempts": retry_budget.max_total_attempts,
            "elapsed_seconds": round(float(retry_budget.elapsed_seconds()), 3),
            "max_wall_clock_seconds": retry_budget.max_wall_clock_seconds,
        },
    )
    raise LLMProviderError(
        f"{prefix} retry budget exhausted ({reason}) after "
        f"{retry_budget.attempts_used}/{retry_budget.max_total_attempts} attempt(s)"
    )


def _is_retry_exhausted(
    exc: Exception,
    *,
    prefix: str,
    attempt: int,
    total_attempts: int,
    duration: float,
    error_class: str,
    status_code: Any,
    retry_budget: RetryBudget | None,
) -> bool:
    """Log exhaustion event and return True if retry budget or call attempts are exhausted."""
    if retry_budget is not None and retry_budget.is_exhausted():
        reason = retry_budget.exhaustion_reason()
        log_event(
            _logger,
            logging.WARNING,
            "retry_budget_exhausted",
            f"{prefix} retry budget exhausted ({reason}) after "
            f"{retry_budget.attempts_used}/{retry_budget.max_total_attempts} attempt(s)",
            data={
                "reason": reason,
                "attempts_used": retry_budget.attempts_used,
                "max_total_attempts": retry_budget.max_total_attempts,
                "elapsed_seconds": round(float(retry_budget.elapsed_seconds()), 3),
                "max_wall_clock_seconds": retry_budget.max_wall_clock_seconds,
                "error_type": error_class,
                "status_code": status_code,
            },
        )
        return True

    if attempt >= total_attempts:
        log_event(
            _logger,
            logging.ERROR,
            "llm_retry_exhausted",
            f"{prefix} retry attempts exhausted after {attempt}/{total_attempts} ({error_class})",
            data={
                "attempt": attempt,
                "total_attempts": total_attempts,
                "status_code": status_code,
                "error_type": error_class,
                "error_message": str(exc),
                "duration_seconds": round(float(duration), 3),
            },
        )
        return True

    return False


def _compute_retry_delay(
    exc: Exception,
    *,
    attempt: int,
    is_rate_limit: bool,
    is_overload: bool,
    base_delay: float,
    overload_base_delay: float,
    max_delay: float,
) -> float:
    """Compute retry backoff delay in seconds based on error classification."""
    suggested_delay = _extract_retry_delay(exc)

    if is_rate_limit:
        # 429 TPM errors: respect suggested delay (e.g. 48.33s) + 2s buffer, or 65s default.
        # Never cap with max_delay (which defaults to 60.0).
        if suggested_delay is not None:
            return max(math.ceil(suggested_delay) + 2.0, 5.0)
        return 65.0

    if is_overload:
        overload_delay = min(overload_base_delay * (2 ** (attempt - 1)), max_delay)
        if suggested_delay is not None:
            return max(overload_delay, suggested_delay)
        return overload_delay

    if suggested_delay is not None:
        return min(max(base_delay, suggested_delay), max_delay)
    return min(base_delay * (2 ** (attempt - 1)), max_delay)


def _clamp_budget_sleep(
    retry_budget: RetryBudget,
    delay: float,
    *,
    prefix: str,
    error_class: str,
    status_code: Any,
) -> float | None:
    """Clamp delay against remaining wall-clock budget, logging if deadline is exceeded."""
    sleep_delay = retry_budget.clamp_sleep_delay(delay)
    if sleep_delay is not None:
        return sleep_delay
    log_event(
        _logger,
        logging.WARNING,
        "retry_budget_exhausted",
        f"{prefix} retry budget exhausted (wall_clock_deadline): "
        f"delay {delay:.1f}s exceeds remaining wall-clock budget",
        data={
            "reason": "wall_clock_deadline",
            "attempts_used": retry_budget.attempts_used,
            "max_total_attempts": retry_budget.max_total_attempts,
            "elapsed_seconds": round(float(retry_budget.elapsed_seconds()), 3),
            "max_wall_clock_seconds": retry_budget.max_wall_clock_seconds,
            "requested_delay_seconds": round(float(delay), 3),
            "error_type": error_class,
            "status_code": status_code,
        },
    )
    return None


def _emit_retry_success(
    *,
    attempt: int,
    debug: bool,
    prefix: str,
    duration: float,
    debug_sink: Callable[[str], None] | None,
) -> None:
    if attempt > 1 and debug:
        _emit_debug(
            f"{prefix} attempt {attempt} succeeded after {duration:.1f}s",
            debug_sink,
        )


def _prepare_retry_step(
    exc: Exception,
    *,
    attempt: int,
    duration: float,
    prefix: str,
    attempt_limits: tuple[int, int, int],
    base_delay: float,
    overload_base_delay: float,
    max_delay: float,
    debug: bool,
    debug_sink: Callable[[str], None] | None,
    rate_pacer: Any | None,
    retry_budget: RetryBudget | None,
) -> tuple[float, int, bool, bool] | None:
    """Evaluate retryability, log scheduling, and return (delay, total_attempts, 429, 503)."""
    if is_auth_error(exc):
        return None

    error_class = exc.__class__.__name__
    status_code = _extract_status_code_from_chain(exc)
    standard_total_attempts, rate_limit_total_attempts, overload_total_attempts = attempt_limits

    is_rate_limit = is_rate_limit_error(exc)
    is_overload = not is_rate_limit and is_overload_error(exc)
    if is_rate_limit:
        total_attempts = rate_limit_total_attempts
        _notify_rate_pacer(exc, rate_pacer)
    elif is_overload:
        total_attempts = overload_total_attempts
    else:
        total_attempts = standard_total_attempts

    if _is_retry_exhausted(
        exc,
        prefix=prefix,
        attempt=attempt,
        total_attempts=total_attempts,
        duration=duration,
        error_class=error_class,
        status_code=status_code,
        retry_budget=retry_budget,
    ):
        return None

    delay = _compute_retry_delay(
        exc,
        attempt=attempt,
        is_rate_limit=is_rate_limit,
        is_overload=is_overload,
        base_delay=base_delay,
        overload_base_delay=overload_base_delay,
        max_delay=max_delay,
    )

    if retry_budget is not None:
        clamped = _clamp_budget_sleep(
            retry_budget,
            delay,
            prefix=prefix,
            error_class=error_class,
            status_code=status_code,
        )
        if clamped is None:
            return None
        delay = clamped

    delay_str = f"{int(delay)}s" if float(delay).is_integer() else f"{delay:.1f}s"
    log_event(
        _logger,
        logging.WARNING,
        "llm_retry_scheduled",
        f"{prefix} attempt {attempt} failed ({error_class}); "
        f"backing off {delay_str} before attempt {attempt + 1}",
        data={
            "attempt": attempt,
            "total_attempts": total_attempts,
            "status_code": status_code,
            "delay_seconds": round(float(delay), 3),
            "error_type": error_class,
            "duration_seconds": round(float(duration), 3),
        },
    )

    if debug:
        msg = (
            f"{prefix} attempt {attempt} failed: {error_class} "
            f"after {duration:.1f}s — retrying in {delay_str}"
        )
        _emit_debug(msg, debug_sink)

    return delay, total_attempts, is_rate_limit, is_overload


def _write_countdown_status(
    active_reporter: Any,
    has_live_status: bool,
    status_msg: str,
) -> None:
    if has_live_status and active_reporter is not None:
        active_reporter.update_status(status_msg)
        return
    sys.stderr.write(f"\r{status_msg}")
    sys.stderr.flush()


def _sleep_with_progress(
    delay: float,
    *,
    active_sleeper: Callable[[float], None],
    is_rate_limit: bool,
    is_overload: bool,
    attempt: int,
    total_attempts: int,
    prefix: str,
) -> None:
    """Sleep for `delay` seconds, rendering countdown status for 429/503 under real time.sleep."""
    should_render_countdown = (
        (is_rate_limit or is_overload) and active_sleeper is _REAL_TIME_SLEEP and delay >= 1.0
    )
    if not should_render_countdown:
        active_sleeper(delay)
        return

    from erboard.progress import CLIProgressReporter

    active_reporter = CLIProgressReporter.get_active()
    has_live_status = (
        active_reporter is not None and getattr(active_reporter, "_status", None) is not None
    )
    original_status = getattr(active_reporter, "status_text", "")
    wait_label = "429 Rate Limit" if is_rate_limit else "503 Server Overloaded"

    for rem in range(int(delay), 0, -1):
        status_msg = (
            f"⏳ {wait_label}. Retrying in {rem}s... (attempt {attempt + 1}/{total_attempts})"
        )
        _write_countdown_status(active_reporter, has_live_status, status_msg)
        time.sleep(1.0)

    if has_live_status and active_reporter is not None:
        active_reporter.update_status(original_status or f"{prefix} retrying...")
    else:
        sys.stderr.write(" " * 110 + "\r")
        sys.stderr.flush()


def execute_with_retry[T](
    operation: Callable[[], T],
    *,
    max_retries: int,
    agent_name: str | None = None,
    debug: bool = False,
    debug_sink: Callable[[str], None] | None = None,
    base_delay: float = 2.0,
    overload_base_delay: float = 15.0,
    max_delay: float = 60.0,
    clock: Callable[[], float] = _default_clock,
    sleeper: Callable[[float], None] | None = None,
    rate_pacer: Any | None = None,
    retry_budget: RetryBudget | None = None,
) -> T:
    """Execute an LLM operation with ERBoard-owned retries and debug observability."""
    prefix = f"[{agent_name}]" if agent_name else "[llm]"
    attempt_limits = _resolve_attempt_limits(max_retries)
    active_sleeper = time.sleep if sleeper is None else sleeper

    attempt = 0
    while True:
        _raise_if_pre_exhausted_budget(retry_budget, prefix=prefix, next_attempt=attempt + 1)
        attempt += 1
        if retry_budget is not None:
            retry_budget.record_attempt()
        start_time = clock()
        try:
            result = operation()
            _emit_retry_success(
                attempt=attempt,
                debug=debug,
                prefix=prefix,
                duration=clock() - start_time,
                debug_sink=debug_sink,
            )
            return result
        except NON_RETRYABLE_EXCEPTIONS:
            raise
        except Exception as exc:
            retry_step = _prepare_retry_step(
                exc,
                attempt=attempt,
                duration=clock() - start_time,
                prefix=prefix,
                attempt_limits=attempt_limits,
                base_delay=base_delay,
                overload_base_delay=overload_base_delay,
                max_delay=max_delay,
                debug=debug,
                debug_sink=debug_sink,
                rate_pacer=rate_pacer,
                retry_budget=retry_budget,
            )
            if retry_step is None:
                raise
            delay, total_attempts, is_rate_limit, is_overload = retry_step
            _sleep_with_progress(
                delay,
                active_sleeper=active_sleeper,
                is_rate_limit=is_rate_limit,
                is_overload=is_overload,
                attempt=attempt,
                total_attempts=total_attempts,
                prefix=prefix,
            )


def _to_finite_positive_float(raw: Any) -> float | None:
    """Convert raw numeric or string value to a finite positive float, or None."""
    if isinstance(raw, bool):
        return None
    try:
        parsed = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def _parse_delay_value(val: Any) -> float | None:
    """Parse delay value from string or number (e.g. '48s', '48.33s', 48)."""
    if isinstance(val, (int, float)):
        return _to_finite_positive_float(val)
    if isinstance(val, str):
        val_clean = val.strip().rstrip("s").rstrip("S").strip()
        return _to_finite_positive_float(val_clean)
    return None


def _extract_delay_from_headers(exc: BaseException) -> float | None:
    """Extract positive Retry-After header delay from an attached HTTP response."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if not headers or not hasattr(headers, "get"):
        return None
    hdr_val = headers.get("retry-after") or headers.get("Retry-After")
    if not hdr_val:
        return None
    return _to_finite_positive_float(str(hdr_val).strip())


def _extract_delay_from_details(details: Any) -> float | None:
    """Extract retryDelay from Google GenAI / RPC details sequence."""
    if not isinstance(details, (list, tuple)):
        return None
    for item in details:
        if not isinstance(item, dict):
            continue
        raw_delay = item.get("retryDelay") or item.get("retry_delay")
        if raw_delay is None:
            continue
        parsed = _parse_delay_value(raw_delay)
        if parsed is not None:
            return parsed
    return None


def _collect_exception_texts(exc: BaseException, details: Any) -> list[str]:
    """Collect string representations from an exception for delay pattern matching."""
    candidates: list[str] = [str(exc)]
    if hasattr(exc, "message") and exc.message:
        candidates.append(str(exc.message))
    for arg in getattr(exc, "args", ()):
        if isinstance(arg, (str, dict)):
            candidates.append(str(arg))
    if details:
        candidates.append(str(details))
    return candidates


def _match_delay_pattern(text: str) -> float | None:
    """Return the first positive finite retry delay matched in `text`."""
    for pattern in _RETRY_DELAY_PATTERNS:
        match = re.search(pattern, text, re.IGNORECASE)
        if match is None:
            continue
        val = _to_finite_positive_float(match.group(1))
        if val is not None:
            return val
    return None


def _extract_delay_from_texts(candidates: list[str]) -> float | None:
    """Search candidate exception strings for a positive retry delay."""
    for text in candidates:
        matched = _match_delay_pattern(text)
        if matched is not None:
            return matched
    return None


def _extract_retry_delay_single(node: BaseException) -> float | None:
    """Extract suggested retry delay in seconds from a single exception node."""
    # 1. Direct retry_after attribute
    retry_after = getattr(node, "retry_after", None)
    if isinstance(retry_after, (int, float)):
        parsed_attr = _to_finite_positive_float(retry_after)
        if parsed_attr is not None:
            return parsed_attr

    # 2. Check HTTP response headers if attached to exception
    header_delay = _extract_delay_from_headers(node)
    if header_delay is not None:
        return header_delay

    # 3. Check Google GenAI / RPC details structure
    details = getattr(node, "details", None)
    details_delay = _extract_delay_from_details(details)
    if details_delay is not None:
        return details_delay

    # 4. Search across all string representations (str, repr, args, message, details)
    return _extract_delay_from_texts(_collect_exception_texts(node, details))


def _extract_retry_delay(exc: Exception) -> float | None:
    """Extract suggested retry delay in seconds from exception or its cause/context chain."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        delay = _extract_retry_delay_single(cur)
        if delay is not None:
            return delay
        cur = cur.__cause__ or cur.__context__
    return None


def _emit_debug(message: str, debug_sink: Callable[[str], None] | None = None) -> None:
    """Emit diagnostic message to debug_sink or sys.stderr without polluting stdout."""
    if debug_sink is not None:
        debug_sink(message)
    else:
        sys.stderr.write(message + "\n")
        sys.stderr.flush()
