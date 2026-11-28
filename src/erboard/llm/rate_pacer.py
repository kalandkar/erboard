from __future__ import annotations

import collections
import logging
import math
import re
import sys
import time
from collections.abc import Callable
from typing import Any

from erboard.llm.retry import is_rate_limit_error
from erboard.logging import get_logger, log_event

_logger = get_logger(__name__)


def _parse_int_value(val: Any) -> int | None:
    """Parse integer value from string or number."""
    if isinstance(val, int) and val > 0:
        return val
    if isinstance(val, float) and val > 0:
        return int(val)
    if isinstance(val, str):
        val_clean = re.sub(r"[^\d]", "", val.strip())
        try:
            parsed = int(val_clean)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    return None


def _parse_delay_value(val: Any) -> float | None:
    """Parse delay value in seconds from string or number."""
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


def extract_quota_metadata(exc: Exception) -> dict[str, Any]:
    """Extract quota metadata (quotaValue, quotaId, quotaMetric, retryDelay) from 429 exception."""
    result: dict[str, Any] = {
        "quota_value": None,
        "quota_id": None,
        "quota_metric": None,
        "retry_delay": None,
    }

    # 1. Search RPC / GenAI details structures
    details = getattr(exc, "details", None)
    if isinstance(details, (list, tuple)):
        for item in details:
            if isinstance(item, dict):
                # RetryInfo
                raw_delay = item.get("retryDelay") or item.get("retry_delay")
                if raw_delay is not None and result["retry_delay"] is None:
                    result["retry_delay"] = _parse_delay_value(raw_delay)

                # QuotaFailure violations
                violations = item.get("violations")
                if isinstance(violations, (list, tuple)):
                    for v in violations:
                        if isinstance(v, dict):
                            qv = v.get("quotaValue") or v.get("quota_value")
                            if qv is not None and result["quota_value"] is None:
                                result["quota_value"] = _parse_int_value(qv)
                            qid = v.get("quotaId") or v.get("quota_id")
                            if qid is not None and result["quota_id"] is None:
                                result["quota_id"] = str(qid)
                            qm = v.get("quotaMetric") or v.get("quota_metric")
                            if qm is not None and result["quota_metric"] is None:
                                result["quota_metric"] = str(qm)

                # Direct quota attributes
                qv = item.get("quotaValue") or item.get("quota_value")
                if qv is not None and result["quota_value"] is None:
                    result["quota_value"] = _parse_int_value(qv)
                qid = item.get("quotaId") or item.get("quota_id")
                if qid is not None and result["quota_id"] is None:
                    result["quota_id"] = str(qid)
                qm = item.get("quotaMetric") or item.get("quota_metric")
                if qm is not None and result["quota_metric"] is None:
                    result["quota_metric"] = str(qm)

    # 2. Check candidate strings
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

    for text in candidates:
        if result["retry_delay"] is None:
            m_delay = re.search(
                r"(?:retry in|retryDelay[\'\"]?\s*:|retry[_-]after\s*:?)\s*[\'\"]?([0-9.]+)s?",
                text,
                re.IGNORECASE,
            )
            if m_delay:
                result["retry_delay"] = _parse_delay_value(m_delay.group(1))

        if result["quota_value"] is None:
            m_qv = re.search(
                r"[\'\"]?quotaValue[\'\"]?\s*:\s*[\'\"]?([0-9]+)[\'\"]?",
                text,
                re.IGNORECASE,
            )
            if m_qv:
                result["quota_value"] = _parse_int_value(m_qv.group(1))
            else:
                m_lim = re.search(
                    r"(?:limit:\s*|limit of\s*)([0-9]+)",
                    text,
                    re.IGNORECASE,
                )
                if m_lim:
                    result["quota_value"] = _parse_int_value(m_lim.group(1))

        if result["quota_id"] is None:
            m_qid = re.search(
                r"[\'\"]?quotaId[\'\"]?\s*:\s*[\'\"]?([a-zA-Z0-9_-]+)[\'\"]?",
                text,
                re.IGNORECASE,
            )
            if m_qid:
                result["quota_id"] = m_qid.group(1)

        if result["quota_metric"] is None:
            m_qm = re.search(
                r"[\'\"]?quotaMetric[\'\"]?\s*:\s*[\'\"]?([a-zA-Z0-9_-]+)[\'\"]?",
                text,
                re.IGNORECASE,
            )
            if m_qm:
                result["quota_metric"] = m_qm.group(1)

        # Detect metric from descriptive error phrases
        if result["quota_metric"] is None and result["quota_id"] is None:
            text_lower = text.lower()
            if (
                "tokens per minute" in text_lower
                or "input tokens" in text_lower
                or "tpm" in text_lower
            ):
                result["quota_metric"] = "GenerateContentInputTokensPerMinute"
            elif "requests per minute" in text_lower or "requests" in text_lower:
                result["quota_metric"] = "GenerateRequestsPerMinute"

    # Default fallback for Gemini 429 when no explicit quota was identified
    if is_rate_limit_error(exc) and result["quota_value"] is None:
        err_lower = " ".join(candidates).lower()
        if (
            "gemini" in err_lower
            or "generate content" in err_lower
            or "free tier" in err_lower
            or "resource_exhausted" in err_lower
        ):
            result["quota_value"] = 250_000
            if not result["quota_metric"]:
                result["quota_metric"] = "GenerateContentInputTokensPerMinute"

    return result


class AdaptiveRatePacer:
    """Dynamic, zero-config adaptive sliding-window rate pacer.

    - Starts optimistically with 0s wait for Paid API keys (fast path).
    - Automatically discovers RPM/TPM ceilings from Google 429 metadata.
    - Proactively paces subsequent requests using a rolling 60s sliding window.
    """

    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        headroom_factor: float = 0.92,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.window_seconds = window_seconds
        self.headroom_factor = headroom_factor
        self.clock = clock
        self.sleeper = sleeper

        # Sliding window: deque of (call_start_time, call_end_time, input_tokens)
        self.history: collections.deque[tuple[float, float, int]] = collections.deque()

        # Discovered limits (None until dynamically learned)
        self.discovered_tpm_limit: int | None = None
        self.discovered_rpm_limit: int | None = None

    def prune_window(self, now: float | None = None) -> None:
        """Evict history entries older than rolling window_seconds."""
        current_time = now if now is not None else self.clock()
        cutoff = current_time - self.window_seconds
        while self.history and self.history[0][0] < cutoff:
            self.history.popleft()

    def window_tokens(self, now: float | None = None) -> int:
        """Return total input tokens consumed in the current rolling window."""
        self.prune_window(now)
        return sum(entry[2] for entry in self.history)

    def window_requests(self, now: float | None = None) -> int:
        """Return total requests recorded in the current rolling window."""
        self.prune_window(now)
        return len(self.history)

    def record_request(
        self,
        call_start_time: float,
        call_end_time: float,
        actual_input_tokens: int,
    ) -> None:
        """Record successful request in sliding window."""
        self.history.append((call_start_time, call_end_time, actual_input_tokens))
        self.prune_window(call_end_time)

    def handle_exception(self, exc: Exception) -> None:
        """Extract quota metrics and update discovered rate limits from 429 error."""
        if not is_rate_limit_error(exc):
            return

        meta = extract_quota_metadata(exc)
        quota_val = meta.get("quota_value")
        metric_str = f"{meta.get('quota_metric') or ''} {meta.get('quota_id') or ''}".lower()

        if "request" in metric_str and quota_val is not None:
            self.discovered_rpm_limit = quota_val
            quota_type = "rpm"
            discovered_limit = self.discovered_rpm_limit
        elif "inputtokens" in metric_str or "token" in metric_str or "tpm" in metric_str:
            self.discovered_tpm_limit = quota_val if quota_val is not None else 250_000
            quota_type = "tpm"
            discovered_limit = self.discovered_tpm_limit
        else:
            if quota_val is not None:
                self.discovered_tpm_limit = quota_val
            elif self.discovered_tpm_limit is None:
                self.discovered_tpm_limit = 250_000
            quota_type = "tpm"
            discovered_limit = self.discovered_tpm_limit

        log_event(
            _logger,
            logging.INFO,
            "rate_pacer_quota_discovered",
            f"Discovered {quota_type.upper()} quota limit: {discovered_limit}",
            data={
                "quota_type": quota_type,
                "discovered_limit": discovered_limit,
                "quota_metric": meta.get("quota_metric"),
                "quota_id": meta.get("quota_id"),
            },
        )

    def calculate_wait_seconds(
        self,
        estimated_input_tokens: int = 0,
        now: float | None = None,
    ) -> float:
        """Compute seconds to wait before dispatching next request."""
        current_time = now if now is not None else self.clock()
        self.prune_window(current_time)

        # Optimistic fast path: if no limits discovered yet, 0.0s delay!
        if self.discovered_tpm_limit is None and self.discovered_rpm_limit is None:
            return 0.0

        wait_seconds = 0.0

        # Check TPM limit
        if self.discovered_tpm_limit is not None:
            effective_tpm = int(self.discovered_tpm_limit * self.headroom_factor)
            current_tokens = sum(entry[2] for entry in self.history)
            if current_tokens + estimated_input_tokens > effective_tpm:
                # Find how long until enough tokens age out of the 60s window
                tokens_needed = (current_tokens + estimated_input_tokens) - effective_tpm
                aged_out = 0
                for start_t, _, tokens in self.history:
                    aged_out += tokens
                    # Wait 61.0s from start of entry to fully clear safety window
                    needed = max(0.0, (self.window_seconds + 1.0) - (current_time - start_t))
                    if needed > wait_seconds:
                        wait_seconds = needed
                    if aged_out >= tokens_needed:
                        break

        # Check RPM limit
        if self.discovered_rpm_limit is not None:
            if len(self.history) >= self.discovered_rpm_limit:
                excess = len(self.history) - self.discovered_rpm_limit + 1
                for idx, (start_t, _, _) in enumerate(self.history):
                    if idx < excess:
                        needed = max(0.0, (self.window_seconds + 1.0) - (current_time - start_t))
                        if needed > wait_seconds:
                            wait_seconds = needed

        return max(0.0, wait_seconds)

    calculate_wait = calculate_wait_seconds

    def wait_before_request(
        self,
        estimated_input_tokens: int = 0,
        progress: Any = None,
    ) -> float:
        """Wait if needed before request dispatch and render live status countdown."""
        wait_seconds = self.calculate_wait_seconds(estimated_input_tokens)
        if wait_seconds <= 0.0:
            return 0.0

        total_wait = int(math.ceil(wait_seconds))
        now = self.clock()
        tokens_used = self.window_tokens(now)
        tpm_lim = self.discovered_tpm_limit or 250_000
        quota_type = "tpm" if self.discovered_tpm_limit is not None else "rpm"
        discovered_limit = (
            self.discovered_tpm_limit
            if self.discovered_tpm_limit is not None
            else self.discovered_rpm_limit
        )
        log_event(
            _logger,
            logging.INFO,
            "rate_pacer_wait",
            f"Adaptive rate pacer waiting {wait_seconds:.1f}s ({quota_type.upper()} limit: "
            f"{discovered_limit})",
            data={
                "wait_seconds": round(float(wait_seconds), 3),
                "quota_type": quota_type,
                "discovered_limit": discovered_limit,
                "estimated_input_tokens": estimated_input_tokens,
                "window_tokens": tokens_used,
            },
        )

        if self.sleeper == time.sleep:
            for rem in range(total_wait, 0, -1):
                msg = (
                    f"⏳ [Adaptive TPM Pacer] Waiting {rem}s for rolling 60s token window to clear "
                    f"({tokens_used:,}/{tpm_lim:,} TPM used)..."
                )
                if progress is not None and hasattr(progress, "update_status"):
                    progress.update_status(msg)
                else:
                    sys.stderr.write(f"\r{msg}")
                    sys.stderr.flush()
                time.sleep(1.0)

            if progress is not None and hasattr(progress, "_stop_status"):
                progress._stop_status()
            else:
                sys.stderr.write(" " * 110 + "\r")
                sys.stderr.flush()
        else:
            self.sleeper(wait_seconds)

        return wait_seconds


_GLOBAL_RATE_PACER: AdaptiveRatePacer | None = None


def get_global_rate_pacer() -> AdaptiveRatePacer:
    """Return the global AdaptiveRatePacer instance."""
    global _GLOBAL_RATE_PACER
    if _GLOBAL_RATE_PACER is None:
        _GLOBAL_RATE_PACER = AdaptiveRatePacer()
    return _GLOBAL_RATE_PACER


def reset_global_rate_pacer() -> None:
    """Reset the global AdaptiveRatePacer instance (useful in tests)."""
    global _GLOBAL_RATE_PACER
    _GLOBAL_RATE_PACER = None
