from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable

from erb.llm.errors import LLMConfigurationError

NON_RETRYABLE_EXCEPTIONS = (
    KeyboardInterrupt,
    SystemExit,
    LLMConfigurationError,
    ValueError,
    TypeError,
)


def execute_with_retry[T](
    operation: Callable[[], T],
    *,
    max_retries: int,
    agent_name: str | None = None,
    debug: bool = False,
    debug_sink: Callable[[str], None] | None = None,
    base_delay: float = 2.0,
    max_delay: float = 60.0,
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
) -> T:
    """Execute an LLM operation with ERB-owned retries and debug observability."""
    prefix = f"[{agent_name}]" if agent_name else "[llm]"
    total_attempts = 1 + max(0, max_retries)

    for attempt in range(1, total_attempts + 1):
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
            duration = clock() - start_time
            error_class = exc.__class__.__name__

            if attempt >= total_attempts:
                raise

            suggested_delay = _extract_retry_delay(exc)
            if suggested_delay is not None:
                delay = min(max(base_delay, suggested_delay), max_delay)
            else:
                delay = min(base_delay * (2 ** (attempt - 1)), max_delay)

            delay_str = f"{int(delay)}s" if float(delay).is_integer() else f"{delay:.1f}s"

            if debug:
                msg = (
                    f"{prefix} attempt {attempt} failed: {error_class} "
                    f"after {duration:.1f}s — retrying in {delay_str}"
                )
                _emit_debug(msg, debug_sink)

            sleeper(delay)

    raise RuntimeError("Unexpected retry loop termination.")


def _extract_retry_delay(exc: Exception) -> float | None:
    """Extract suggested retry delay in seconds from exception or error message."""
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, (int, float)) and retry_after > 0:
        return float(retry_after)

    err_str = str(exc)
    patterns = [
        r"retry in ([0-9.]+)s",
        r"retryDelay[\'\"]?:\s*[\'\"]?([0-9.]+)s?",
        r"retry[_-]after:\s*([0-9.]+)",
    ]
    for pattern in patterns:
        m = re.search(pattern, err_str, re.IGNORECASE)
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
