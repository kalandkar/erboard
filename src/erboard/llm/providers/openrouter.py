from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable
from typing import Any, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from erboard.llm.defaults import DEFAULT_MAX_RETRIES
from erboard.llm.errors import StructuredOutputError
from erboard.llm.format_retry import (
    append_retry_instruction,
    build_critical_retry_instruction,
    calculate_retry_temperature,
    emit_format_retry_diagnostic,
    raise_if_budget_exhausted,
)
from erboard.llm.json_utils import append_schema_to_prompt
from erboard.llm.models import LLMUsage
from erboard.llm.provider import LLMProvider
from erboard.llm.retry import (
    create_retry_budget,
    execute_with_retry,
    is_non_format_fallback_error,
)
from erboard.llm.structured import parse_structured_output
from erboard.logging import get_logger, log_event

_logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)


class OpenRouterProvider(LLMProvider):
    model: str = ""
    timeout: float | None = None
    max_retries: int = DEFAULT_MAX_RETRIES
    debug: bool = False
    debug_sink: Callable[[str], None] | None = None
    active_agent: str | None = None
    zdr: bool = False

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        timeout: float | None = None,
        max_retries: int | None = None,
        debug: bool = False,
        debug_sink: Callable[[str], None] | None = None,
        zdr: bool = False,
    ) -> None:
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries if max_retries is not None else DEFAULT_MAX_RETRIES
        self.debug = debug
        self.debug_sink = debug_sink
        self.active_agent: str | None = None
        self._zdr = bool(zdr)
        self.zdr = self._zdr

        # SDK retries disabled (max_retries=0) so ERBoard owns retries and observability.
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
        )
        self.last_usage: LLMUsage | None = None

    def _extra_body(self) -> dict[str, Any] | None:
        """Return OpenRouter provider routing extra_body when ZDR is enabled."""
        if self._zdr:
            return {"provider": {"zdr": True}}
        return None

    def _emit_debug(self, message: str) -> None:
        """Emit diagnostic message to debug_sink or sys.stderr without polluting stdout."""
        if self.debug_sink is not None:
            self.debug_sink(message)
        else:
            sys.stderr.write(message + "\n")
            sys.stderr.flush()

    @staticmethod
    def _extract_usage(response: Any) -> LLMUsage | None:
        usage = getattr(response, "usage", None)
        if usage is None:
            return None
        prompt_tokens = getattr(usage, "prompt_tokens", None)
        completion_tokens = getattr(usage, "completion_tokens", None)
        total_tokens = getattr(usage, "total_tokens", None)
        if prompt_tokens is None and completion_tokens is None and total_tokens is None:
            return None
        return LLMUsage(
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            total_tokens=total_tokens
            if total_tokens is not None
            else ((prompt_tokens or 0) + (completion_tokens or 0)),
        )

    @staticmethod
    def _is_empty_unparsed_response(response: Any) -> bool:
        """Return True if parse() returned parsed=None alongside empty content."""
        choice = response.choices[0] if getattr(response, "choices", None) else None
        msg = getattr(choice, "message", None) if choice else None
        if msg is None or getattr(msg, "parsed", None) is not None:
            return False
        raw_c = getattr(msg, "content", None) or ""
        return not raw_c.strip()

    def _fallback_create_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float | None,
    ) -> Any:
        """Fall back from json_schema to json_object, then plain completion on format errors."""
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": 8192,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        extra_body = self._extra_body()
        if extra_body is not None:
            kwargs["extra_body"] = extra_body
        try:
            kwargs["response_format"] = {"type": "json_object"}
            return self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            if is_non_format_fallback_error(exc):
                raise
            kwargs.pop("response_format", None)
            return self.client.chat.completions.create(**kwargs)

    def _call_structured_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float | None,
        prefix: str,
    ) -> Any:
        """Execute one structured call via parse(), falling back only on schema/format errors."""
        parse_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": response_model,
        }
        if temperature is not None:
            parse_kwargs["temperature"] = temperature
        extra_body = self._extra_body()
        if extra_body is not None:
            parse_kwargs["extra_body"] = extra_body

        try:
            resp = self.client.beta.chat.completions.parse(**parse_kwargs)
        except Exception as exc:
            if is_non_format_fallback_error(exc):
                raise
            if self.debug:
                self._emit_debug(
                    f"{prefix} parse() failed ({exc}); falling back to chat.completions.create"
                )
            return self._fallback_create_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
            )

        if self._is_empty_unparsed_response(resp):
            if self.debug:
                self._emit_debug(
                    f"{prefix} parse() returned parsed=None with empty content; "
                    "falling back to chat.completions.create"
                )
            return self._fallback_create_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
            )
        return resp

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        def _call() -> Any:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": system_prompt,
                    },
                    {
                        "role": "user",
                        "content": user_prompt,
                    },
                ],
            }
            extra_body = self._extra_body()
            if extra_body is not None:
                kwargs["extra_body"] = extra_body
            return self.client.chat.completions.create(**kwargs)

        response = execute_with_retry(
            _call,
            max_retries=self.max_retries,
            agent_name=self.active_agent,
            debug=self.debug,
            debug_sink=self.debug_sink,
        )

        self.last_usage = self._extract_usage(response)
        content = response.choices[0].message.content

        if not content:
            raise StructuredOutputError(
                "OpenRouter returned an empty response.",
            )

        return content

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        prefix = f"[{self.active_agent}]" if self.active_agent else "[openrouter]"
        if self.debug:
            self._emit_debug(f"{prefix} LLM request started")
            self._emit_debug(f"{prefix} model: {self.model}")

        total_format_attempts = 1 if self.max_retries <= 0 else max(5, 1 + self.max_retries)
        budget = create_retry_budget(max_retries=self.max_retries, timeout=self.timeout)
        last_error: Exception | None = None
        current_user_prompt = user_prompt

        for attempt in range(1, total_format_attempts + 1):
            if attempt > 1 and last_error is not None:
                raise_if_budget_exhausted(
                    budget,
                    prefix=prefix,
                    format_attempt=attempt,
                    error=last_error,
                    provider_label="OpenRouter",
                    model_name=response_model.__name__,
                    logger=_logger,
                )
                instruction = build_critical_retry_instruction(last_error)
                current_user_prompt = append_retry_instruction(user_prompt, instruction)
                emit_format_retry_diagnostic(
                    prefix,
                    attempt - 1,
                    total_format_attempts,
                    debug=self.debug,
                    debug_sink=self.debug_sink,
                    reason=str(last_error),
                    raw_response=getattr(last_error, "raw_response", None),
                )

            current_temp = calculate_retry_temperature(None, attempt)
            eff_system_prompt, eff_user_prompt = append_schema_to_prompt(
                system_prompt, current_user_prompt, response_model
            )

            def _call(
                sys_p: str = eff_system_prompt,
                usr_p: str = eff_user_prompt,
                temp: float | None = current_temp,
            ) -> Any:
                return self._call_structured_once(
                    system_prompt=sys_p,
                    user_prompt=usr_p,
                    response_model=response_model,
                    temperature=temp,
                    prefix=prefix,
                )

            content: str | None = None
            try:
                response = execute_with_retry(
                    _call,
                    max_retries=self.max_retries,
                    agent_name=self.active_agent,
                    debug=self.debug,
                    debug_sink=self.debug_sink,
                    retry_budget=budget,
                )

                self.last_usage = self._extract_usage(response)
                message = response.choices[0].message

                if getattr(message, "parsed", None) is not None:
                    try:
                        return response_model.model_validate(message.parsed)
                    except ValidationError as exc:
                        content = getattr(message, "content", None)
                        if content and content.strip():
                            try:
                                return parse_structured_output(
                                    content,
                                    response_model,
                                )
                            except Exception:
                                pass
                        content_str = content or str(message.parsed)
                        raise StructuredOutputError(
                            f"OpenRouter response failed {response_model.__name__} validation.",
                            raw_response=content_str,
                            validation_error=exc,
                        ) from exc

                content = getattr(message, "content", None)
                if content and content.strip():
                    return parse_structured_output(
                        content,
                        response_model,
                    )

                raise StructuredOutputError(
                    "OpenRouter returned no structured response.",
                )
            except (StructuredOutputError, ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt >= total_format_attempts:
                    raw_resp = getattr(exc, "raw_response", None) or (
                        content if "content" in locals() and content else None
                    )
                    err_data: dict[str, Any] = {
                        "attempt": attempt,
                        "total_attempts": total_format_attempts,
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                    }
                    if raw_resp and _logger.isEnabledFor(logging.DEBUG):
                        err_data["raw_snippet"] = raw_resp[:500]
                    log_event(
                        _logger,
                        logging.ERROR,
                        "format_retry_exhausted",
                        f"{prefix} structured output validation failed after {attempt} attempt(s)",
                        data=err_data,
                    )
                    if self.debug:
                        if raw_resp:
                            preview = (
                                raw_resp[:500] + "... [truncated]"
                                if len(raw_resp) > 500
                                else raw_resp
                            )
                            self._emit_debug(
                                f"{prefix} raw response preview (first 500 chars):\n{preview}"
                            )
                        val_err = getattr(exc, "validation_error", None) or (
                            exc if isinstance(exc, ValidationError) else None
                        )
                        if val_err:
                            self._emit_debug(f"{prefix} validation error details:\n{val_err}")
                    raise
                raise_if_budget_exhausted(
                    budget,
                    prefix=prefix,
                    format_attempt=attempt,
                    error=exc,
                    provider_label="OpenRouter",
                    model_name=response_model.__name__,
                    raw_response=content,
                    logger=_logger,
                )

        if last_error is not None:
            raise last_error
        raise StructuredOutputError("OpenRouter returned no structured response.")
