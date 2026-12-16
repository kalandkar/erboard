from __future__ import annotations

import json
import logging
import os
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


def is_ollama_cloud_model(model: str | None) -> bool:
    """Return True if model is an Ollama Cloud model."""
    if not model or not isinstance(model, str):
        return False
    norm = model.strip().lower()
    if norm.endswith(":cloud") or norm.endswith("-cloud"):
        return True

    try:
        from erboard.completion import (
            load_ollama_cloud_models,
            load_ollama_local_models,
            to_ollama_cloud_tag,
        )

        cloud_models = {m.strip().lower() for m in load_ollama_cloud_models()}
        tagged = to_ollama_cloud_tag(model).lower()
        if norm in cloud_models or tagged in cloud_models:
            local_models = {
                m.strip().lower()
                for m in load_ollama_local_models()
                if not (
                    m.strip().lower().endswith("-cloud") or m.strip().lower().endswith(":cloud")
                )
            }
            if norm not in local_models:
                return True
    except Exception:
        pass

    return False


class OllamaProvider(LLMProvider):
    model: str = ""
    timeout: float | None = None
    max_retries: int = DEFAULT_MAX_RETRIES
    debug: bool = False
    debug_sink: Callable[[str], None] | None = None
    active_agent: str | None = None
    reasoning_effort: str | None = None

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        timeout: float | None = None,
        max_retries: int | None = None,
        debug: bool = False,
        debug_sink: Callable[[str], None] | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries if max_retries is not None else DEFAULT_MAX_RETRIES
        self.debug = debug
        self.debug_sink = debug_sink
        self.active_agent: str | None = None
        self.reasoning_effort = reasoning_effort or os.getenv("ERB_OLLAMA_REASONING_EFFORT")
        self.last_usage: LLMUsage | None = None
        self.last_thinking: str | None = None

        # SDK retries disabled (max_retries=0) so ERBoard owns retries and observability.
        self.client = OpenAI(
            api_key="ollama",
            base_url=f"{base_url.rstrip('/')}/v1",
            timeout=timeout,
            max_retries=0,
        )

    def _emit_debug(self, message: str) -> None:
        """Emit diagnostic message to debug_sink or sys.stderr without polluting stdout."""
        if self.debug_sink is not None:
            self.debug_sink(message)
        else:
            sys.stderr.write(message + "\n")
            sys.stderr.flush()

    def _render_thinking_debug(self, thinking: str | None) -> None:
        """Render thinking trace diagnostics to debug sink."""
        prefix = f"[{self.active_agent}]" if self.active_agent else "[ollama]"
        if thinking is None:
            self._emit_debug(f"{prefix} thinking trace: not provided")
        elif thinking == "":
            self._emit_debug(f"{prefix} thinking trace: empty")
        else:
            self._emit_debug(f"\n--- Ollama thinking ---\n{thinking}\n--- End thinking ---")

    @staticmethod
    def _extract_usage(response: Any) -> LLMUsage | None:
        usage = getattr(response, "usage", None)
        if usage is None and isinstance(response, dict):
            usage = response.get("usage")
        if usage is None:
            return None
        prompt_tokens = (
            getattr(usage, "prompt_tokens", None)
            if not isinstance(usage, dict)
            else usage.get("prompt_tokens")
        )
        completion_tokens = (
            getattr(usage, "completion_tokens", None)
            if not isinstance(usage, dict)
            else usage.get("completion_tokens")
        )
        total_tokens = (
            getattr(usage, "total_tokens", None)
            if not isinstance(usage, dict)
            else usage.get("total_tokens")
        )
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
    def _extract_content(response: Any) -> str | None:
        """Extract content string from standard choices or raw message dict."""
        if response is None:
            return None
        if isinstance(response, dict):
            if "message" in response and isinstance(response["message"], dict):
                return response["message"].get("content")
            if "choices" in response and response["choices"]:
                c = response["choices"][0]
                if isinstance(c, dict):
                    msg = c.get("message", {})
                    return (
                        msg.get("content")
                        if isinstance(msg, dict)
                        else getattr(msg, "content", None)
                    )
                return getattr(getattr(c, "message", None), "content", None)
        if hasattr(response, "choices") and response.choices:
            return getattr(response.choices[0].message, "content", None)
        if hasattr(response, "message"):
            return getattr(response.message, "content", None)
        return None

    @staticmethod
    def _extract_thinking(response: Any) -> str | None:
        """Extract thinking / reasoning trace from an Ollama response if present."""
        if response is None:
            return None

        message: Any = None
        if isinstance(response, dict):
            if "message" in response:
                message = response["message"]
            elif "choices" in response and response["choices"]:
                c = response["choices"][0]
                message = c.get("message") if isinstance(c, dict) else getattr(c, "message", None)
        else:
            choices = getattr(response, "choices", None)
            if choices and len(choices) > 0:
                choice = choices[0]
                message = getattr(choice, "message", None)
            elif hasattr(response, "message"):
                message = getattr(response, "message", None)

        if message is None:
            return None

        if isinstance(message, dict):
            for key in ("thinking", "reasoning", "reasoning_content"):
                if key in message:
                    val = message[key]
                    return str(val) if val is not None else ""
            return None

        model_extra = getattr(message, "model_extra", None)
        if isinstance(model_extra, dict):
            for key in ("thinking", "reasoning", "reasoning_content"):
                if key in model_extra:
                    val = model_extra[key]
                    return str(val) if val is not None else ""

        for attr in ("thinking", "reasoning", "reasoning_content"):
            if hasattr(message, attr):
                val = getattr(message, attr)
                if val is not None and type(val).__name__ != "MagicMock":
                    return str(val)

        return None

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        prefix = f"[{self.active_agent}]" if self.active_agent else "[ollama]"
        if self.debug:
            self._emit_debug(f"{prefix} LLM request started")
            self._emit_debug(f"{prefix} model: {self.model}")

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
            if self.reasoning_effort:
                kwargs["extra_body"] = {"reasoning_effort": self.reasoning_effort}
            return self.client.chat.completions.create(**kwargs)

        response = execute_with_retry(
            _call,
            max_retries=self.max_retries,
            agent_name=self.active_agent,
            debug=self.debug,
            debug_sink=self.debug_sink,
        )

        self.last_usage = self._extract_usage(response)
        thinking = self._extract_thinking(response)
        self.last_thinking = thinking

        if thinking is not None:
            if _logger.isEnabledFor(logging.DEBUG):
                log_event(
                    _logger,
                    logging.DEBUG,
                    "ollama_thinking_trace",
                    f"{prefix} Ollama thinking trace captured ({len(thinking)} chars)",
                    data={"thinking_length": len(thinking), "thinking_summary": thinking[:500]},
                )
            else:
                log_event(
                    _logger,
                    logging.INFO,
                    "ollama_thinking_metadata",
                    f"{prefix} Ollama thinking trace received ({len(thinking)} chars)",
                    data={"thinking_length": len(thinking)},
                )

        if self.debug:
            self._render_thinking_debug(thinking)

        content = self._extract_content(response)

        if not content:
            raise RuntimeError(
                "Ollama returned an empty response.",
            )

        if self.debug:
            self._emit_debug(f"{prefix} response received")

        return content

    def _fallback_json_object_or_plain(self, kwargs: dict[str, Any]) -> Any:
        """Fall back from json_object to plain completion only on schema/format errors."""
        kwargs["response_format"] = {"type": "json_object"}
        try:
            return self.client.chat.completions.create(**kwargs)
        except Exception as inner_exc:
            if is_non_format_fallback_error(inner_exc):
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
        """Execute one structured call, downgrading response_format only on format errors."""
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
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__,
                    "schema": response_model.model_json_schema(),
                    "strict": True,
                },
            },
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        if self.reasoning_effort:
            kwargs["extra_body"] = {"reasoning_effort": self.reasoning_effort}

        try:
            return self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            if is_non_format_fallback_error(exc):
                raise
            if self.debug:
                self._emit_debug(
                    f"{prefix} json_schema response_format rejected ({exc}); "
                    "falling back to json_object"
                )
            return self._fallback_json_object_or_plain(kwargs)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        prefix = f"[{self.active_agent}]" if self.active_agent else "[ollama]"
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
                    provider_label="Ollama",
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
                thinking = self._extract_thinking(response)
                self.last_thinking = thinking

                if thinking is not None:
                    if _logger.isEnabledFor(logging.DEBUG):
                        log_event(
                            _logger,
                            logging.DEBUG,
                            "ollama_thinking_trace",
                            f"{prefix} Ollama thinking trace captured ({len(thinking)} chars)",
                            data={
                                "thinking_length": len(thinking),
                                "thinking_summary": thinking[:500],
                            },
                        )
                    else:
                        log_event(
                            _logger,
                            logging.INFO,
                            "ollama_thinking_metadata",
                            f"{prefix} Ollama thinking trace received ({len(thinking)} chars)",
                            data={"thinking_length": len(thinking)},
                        )

                if self.debug:
                    self._render_thinking_debug(thinking)

                content = self._extract_content(response)

                if not content:
                    raise StructuredOutputError(
                        "Ollama returned an empty structured response.",
                    )

                parsed = parse_structured_output(
                    content,
                    response_model,
                )

                if self.debug:
                    findings_count = len(getattr(parsed, "findings", []))
                    self._emit_debug(
                        f"{prefix} structured response received\n"
                        f"{prefix} findings: {findings_count}"
                    )

                return parsed
            except (StructuredOutputError, ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt >= total_format_attempts:
                    raw_c = getattr(exc, "raw_response", None) or (
                        content if "content" in locals() and content else None
                    )
                    err_data: dict[str, Any] = {
                        "attempt": attempt,
                        "total_attempts": total_format_attempts,
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                    }
                    if raw_c and _logger.isEnabledFor(logging.DEBUG):
                        err_data["raw_snippet"] = raw_c[:500]
                    log_event(
                        _logger,
                        logging.ERROR,
                        "format_retry_exhausted",
                        f"{prefix} structured output validation failed after {attempt} attempt(s)",
                        data=err_data,
                    )
                    if self.debug:
                        if raw_c:
                            preview = raw_c[:500] + "... [truncated]" if len(raw_c) > 500 else raw_c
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
                    provider_label="Ollama",
                    model_name=response_model.__name__,
                    raw_response=content,
                    logger=_logger,
                )

        if last_error is not None:
            raise last_error
        raise StructuredOutputError("Ollama returned an empty structured response.")
