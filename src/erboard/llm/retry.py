from __future__ import annotations

import logging
import math
import re
import sys
import time
from collections.abc import Callable
from typing import Any

from erboard.llm.errors import LLMConfigurationError
from erboard.logging import get_logger, log_event

_logger = get_logger(__name__)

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


def is_rate_limit_error(exc: Exception) -> bool:
    """Check if exception represents a 429 or quota/TPM resource exhaustion error."""
    status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status_code == 429:
        return True
    err_str = f"{exc.__class__.__name__}: {exc}".lower()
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

    details = getattr(exc, "details", None)
    if details:
        details_str = str(details).lower()
        detail_indicators = ("429", "resource_exhausted", "quota", "tpm", "retrydelay")
        if any(ind in details_str for ind in detail_indicators):
            return True

    return False


def is_overload_error(exc: Exception) -> bool:
    """Check if exception represents a transient 503 / capacity / overload server error."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    overload_phrases = (
        "unavailable",
        "high demand",
        "overloaded",
        "capacity exhausted",
        "capacity exhaustion",
        "temporarily overloaded",
        "service unavailable",
    )

    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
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
        if re.search(r"\b503\b", combined) or any(
            phrase in combined for phrase in overload_phrases
        ):
            return True

        cur = cur.__cause__ or cur.__context__

    return False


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
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
    rate_pacer: Any | None = None,
) -> T:
    """Execute an LLM operation with ERBoard-owned retries and debug observability."""
    prefix = f"[{agent_name}]" if agent_name else "[llm]"
    standard_total_attempts = 1 + max(0, max_retries)
    rate_limit_total_attempts = max(standard_total_attempts, 5)
    overload_total_attempts = max(standard_total_attempts, 4) if max_retries > 0 else 1

    attempt = 0
    while True:
        attempt += 1
        start_time = clock()
        try:
            result = operation()
            duration = clock() - start_time
            if attempt > 1 and debug:
                _emit_debug(
                    f"{prefix} attempt {attempt} succeeded after {duration:.1f}s",
                    debug_sink,
                )
            return result
        except NON_RETRYABLE_EXCEPTIONS:
            raise
        except Exception as exc:
            if is_auth_error(exc):
                raise
            duration = clock() - start_time
            error_class = exc.__class__.__name__

            is_rate_limit = is_rate_limit_error(exc)
            is_overload = not is_rate_limit and is_overload_error(exc)
            if is_rate_limit:
                total_attempts = rate_limit_total_attempts
            elif is_overload:
                total_attempts = overload_total_attempts
            else:
                total_attempts = standard_total_attempts

            if attempt >= total_attempts:
                status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
                log_event(
                    _logger,
                    logging.ERROR,
                    "llm_retry_exhausted",
                    f"{prefix} retry attempts exhausted after {attempt}/{total_attempts} "
                    f"({error_class})",
                    data={
                        "attempt": attempt,
                        "total_attempts": total_attempts,
                        "status_code": status_code,
                        "error_type": error_class,
                        "error_message": str(exc),
                        "duration_seconds": round(float(duration), 3),
                    },
                )
                raise

            suggested_delay = _extract_retry_delay(exc)

            if is_rate_limit:
                if rate_pacer is not None:
                    rate_pacer.handle_exception(exc)
                else:
                    try:
                        from erboard.llm.rate_pacer import get_global_rate_pacer

                        get_global_rate_pacer().handle_exception(exc)
                    except Exception:
                        pass

                # 429 TPM errors: respect suggested delay (e.g. 48.33s) + 2s buffer, or 65s default.
                # Never cap with max_delay (which defaults to 60.0).
                if suggested_delay is not None:
                    delay = max(math.ceil(suggested_delay) + 2.0, 5.0)
                else:
                    delay = 65.0
            elif is_overload:
                overload_delay = min(overload_base_delay * (2 ** (attempt - 1)), max_delay)
                if suggested_delay is not None:
                    delay = max(overload_delay, suggested_delay)
                else:
                    delay = overload_delay
            elif suggested_delay is not None:
                delay = min(max(base_delay, suggested_delay), max_delay)
            else:
                delay = min(base_delay * (2 ** (attempt - 1)), max_delay)

            delay_str = f"{int(delay)}s" if float(delay).is_integer() else f"{delay:.1f}s"

            status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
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

            if (is_rate_limit or is_overload) and sleeper == time.sleep and delay >= 1.0:
                from erboard.progress import CLIProgressReporter

                active_reporter = CLIProgressReporter.get_active()
                original_status = getattr(active_reporter, "status_text", "")
                wait_label = "429 Rate Limit" if is_rate_limit else "503 Server Overloaded"

                total_wait = int(delay)
                for rem in range(total_wait, 0, -1):
                    status_msg = (
                        f"⏳ {wait_label}. Retrying in {rem}s... "
                        f"(attempt {attempt + 1}/{total_attempts})"
                    )
                    if (
                        active_reporter is not None
                        and getattr(active_reporter, "_status", None) is not None
                    ):
                        active_reporter.update_status(status_msg)
                    else:
                        sys.stderr.write(f"\r{status_msg}")
                        sys.stderr.flush()
                    time.sleep(1.0)

                if (
                    active_reporter is not None
                    and getattr(active_reporter, "_status", None) is not None
                ):
                    active_reporter.update_status(original_status or f"{prefix} retrying...")
                else:
                    sys.stderr.write(" " * 110 + "\r")
                    sys.stderr.flush()
            else:
                # Unit tests / custom sleeper: sleep directly
                sleeper(delay)


def _parse_delay_value(val: Any) -> float | None:
    """Parse delay value from string or number (e.g. '48s', '48.33s', 48)."""
    if isinstance(val, (int, float)) and val > 0:
        return float(val)
    if isinstance(val, str):
        val_clean = val.strip().rstrip("s").rstrip("S").strip()
        try:
            parsed = float(val_clean)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    return None


def _extract_retry_delay(exc: Exception) -> float | None:
    """Extract suggested retry delay in seconds from exception or error message."""
    # 1. Direct retry_after attribute
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, (int, float)) and retry_after > 0:
        return float(retry_after)

    # 2. Check HTTP response headers if attached to exception
    response = getattr(exc, "response", None)
    if response is not None:
        headers = getattr(response, "headers", None)
        if headers and hasattr(headers, "get"):
            hdr_val = headers.get("retry-after") or headers.get("Retry-After")
            if hdr_val:
                try:
                    val = float(str(hdr_val).strip())
                    if val > 0:
                        return val
                except ValueError:
                    pass

    # 3. Check Google GenAI / RPC details structure
    details = getattr(exc, "details", None)
    if isinstance(details, (list, tuple)):
        for item in details:
            if isinstance(item, dict):
                raw_delay = item.get("retryDelay") or item.get("retry_delay")
                if raw_delay is not None:
                    parsed = _parse_delay_value(raw_delay)
                    if parsed is not None:
                        return parsed

    # 4. Search across all string representations (str, repr, args, message, details)
    candidates: list[str] = [str(exc)]
    if hasattr(exc, "message") and exc.message:
        candidates.append(str(exc.message))
    for arg in getattr(exc, "args", ()):
        if isinstance(arg, str):
            candidates.append(arg)
        elif isinstance(arg, dict):
            candidates.append(str(arg))
    if details:
        candidates.append(str(details))

    patterns = [
        r"retry in\s+([0-9.]+)s",
        r"[\'\"]?retryDelay[\'\"]?\s*:\s*[\'\"]?([0-9.]+)s?",
        r"retry[_-]after\s*:\s*([0-9.]+)",
        r"retry[_-]after\s+([0-9.]+)s?",
    ]
    for text in candidates:
        for pattern in patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                try:
                    val = float(m.group(1))
                    if val > 0:
                        return val
                except ValueError:
                    pass

    return None


def _emit_debug(message: str, debug_sink: Callable[[str], None] | None = None) -> None:
    """Emit diagnostic message to debug_sink or sys.stderr without polluting stdout."""
    if debug_sink is not None:
        debug_sink(message)
    else:
        sys.stderr.write(message + "\n")
        sys.stderr.flush()
