from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from erboard.llm.errors import StructuredOutputError
from erboard.llm.retry import RetryBudget
from erboard.logging import get_logger, log_event

FORMAT_RETRY_MAX_ATTEMPTS = 5
_logger = get_logger(__name__)


def build_critical_retry_instruction(error: Exception | str) -> str:
    """Construct the critical retry instruction to append to the prompt on format failure."""
    if isinstance(error, StructuredOutputError):
        if error.validation_error is not None:
            raw_err = str(error.validation_error).splitlines()[0]
        else:
            raw_err = error.message
    elif isinstance(error, ValidationError):
        raw_err = str(error).splitlines()[0]
    else:
        raw_err = str(error).splitlines()[0] if str(error) else "invalid JSON"

    # Truncate overly long error details to keep instruction focused
    if len(raw_err) > 200:
        raw_err = raw_err[:200] + "..."

    # Neutralize brackets so append_retry_instruction() never stops early on nested [...]
    raw_err = raw_err.replace("[", "(").replace("]", ")")

    return (
        f"[CRITICAL RETRY INSTRUCTION: Your previous response could not be parsed as "
        f"valid JSON ({raw_err}). You MUST return ONLY a single valid, complete RFC 8259 "
        f'JSON object matching the required schema. Properly escape all quotes (\\") and newlines '
        f"(\\n) inside strings, and do NOT include markdown fences or conversational text.]"
    )


def append_retry_instruction(user_prompt: str, instruction: str) -> str:
    """Append a fresh retry instruction while removing any previous retry instructions."""
    clean_prompt = re.sub(
        r"\n\n\[CRITICAL RETRY INSTRUCTION:[^\]]*\]",
        "",
        user_prompt,
    )
    return f"{clean_prompt}\n\n{instruction}"


def calculate_retry_temperature(base_temp: float | None, attempt: int) -> float | None:
    """Increment temperature slightly on subsequent format-retry attempts."""
    if attempt <= 1:
        return base_temp
    if base_temp is None or base_temp < 0.05:
        return min(1.0, round(0.1 * (attempt - 1), 2))
    return min(1.0, round(base_temp + 0.05 * (attempt - 1), 2))


def emit_format_retry_diagnostic(
    prefix: str,
    attempt: int,
    total_attempts: int,
    *,
    debug: bool = False,
    debug_sink: Callable[[str], None] | None = None,
    reason: str | None = None,
    raw_response: str | None = None,
) -> None:
    """Log retry diagnostic to stderr/debug sink when debug or progress is active."""
    msg = (
        f"⚠ {prefix} Invalid JSON from LLM (attempt {attempt}/{total_attempts}) "
        "— retrying with JSON repair instructions..."
    )
    data: dict[str, Any] = {
        "attempt": attempt,
        "total_attempts": total_attempts,
        "prefix": prefix,
    }
    if reason:
        data["reason"] = reason
    if raw_response and _logger.isEnabledFor(logging.DEBUG):
        data["raw_snippet"] = raw_response[:500]
    log_event(_logger, logging.WARNING, "format_retry_triggered", msg, data=data)
    if debug:
        if debug_sink is not None:
            debug_sink(msg)
        else:
            sys.stderr.write(f"{msg}\n")
            sys.stderr.flush()
    else:
        try:
            from erboard.progress import CLIProgressReporter

            active = CLIProgressReporter.get_active()
            if active is not None and getattr(active, "_status", None) is not None:
                active.update_status(
                    f"⚠ {prefix} Retrying JSON format (attempt {attempt + 1}/{total_attempts})..."
                )
            else:
                sys.stderr.write(f"{msg}\n")
                sys.stderr.flush()
        except Exception:
            sys.stderr.write(f"{msg}\n")
            sys.stderr.flush()


def raise_if_budget_exhausted(
    budget: RetryBudget,
    *,
    prefix: str,
    format_attempt: int,
    error: Exception | None,
    provider_label: str,
    model_name: str,
    raw_response: str | None = None,
    logger: logging.Logger | None = None,
) -> None:
    """Emit retry_budget_exhausted and raise StructuredOutputError if retry budget is exhausted."""
    if not budget.is_exhausted():
        return
    reason = budget.exhaustion_reason()
    log_event(
        logger or _logger,
        logging.ERROR,
        "retry_budget_exhausted",
        f"{prefix} retry budget exhausted before format retry ({reason})",
        data={
            "reason": reason,
            "attempts_used": budget.attempts_used,
            "max_total_attempts": budget.max_total_attempts,
            "elapsed_seconds": round(budget.elapsed_seconds(), 3),
            "max_wall_clock_seconds": budget.max_wall_clock_seconds,
            "format_attempt": format_attempt,
        },
    )
    if isinstance(error, StructuredOutputError):
        raise error
    resolved_raw = getattr(error, "raw_response", None) or raw_response
    raise StructuredOutputError(
        f"{provider_label} response failed {model_name} validation.",
        raw_response=resolved_raw,
        validation_error=error if isinstance(error, ValidationError) else None,
    ) from error
