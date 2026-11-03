from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from erb.llm.defaults import DEFAULT_MAX_RETRIES
from erb.llm.errors import StructuredOutputError
from erb.llm.json_utils import append_schema_to_prompt
from erb.llm.models import LLMUsage
from erb.llm.provider import LLMProvider
from erb.llm.retry import execute_with_retry
from erb.llm.structured import parse_structured_output

T = TypeVar("T", bound=BaseModel)


class OpenRouterProvider(LLMProvider):
    model: str = ""
    timeout: float | None = None
    max_retries: int = DEFAULT_MAX_RETRIES
    debug: bool = False
    debug_sink: Callable[[str], None] | None = None
    active_agent: str | None = None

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
    ) -> None:
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries if max_retries is not None else DEFAULT_MAX_RETRIES
        self.debug = debug
        self.debug_sink = debug_sink
        self.active_agent: str | None = None

        # SDK retries disabled (max_retries=0) so ERB owns retries and observability.
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
        )
        self.last_usage: LLMUsage | None = None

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

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        def _call() -> Any:
            return self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt,
                    },
                    {
                        "role": "user",
                        "content": user_prompt,
                    },
                ],
            )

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

        eff_system_prompt, eff_user_prompt = append_schema_to_prompt(
            system_prompt, user_prompt, response_model
        )

        def _fallback_create() -> Any:
            try:
                return self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": eff_system_prompt},
                        {"role": "user", "content": eff_user_prompt},
                    ],
                    response_format={"type": "json_object"},
                )
            except Exception:
                return self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": eff_system_prompt},
                        {"role": "user", "content": eff_user_prompt},
                    ],
                )

        def _call() -> Any:
            try:
                resp = self.client.beta.chat.completions.parse(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": eff_system_prompt},
                        {"role": "user", "content": eff_user_prompt},
                    ],
                    response_format=response_model,
                )
                choice = resp.choices[0] if getattr(resp, "choices", None) else None
                msg = getattr(choice, "message", None) if choice else None
                if msg is not None and getattr(msg, "parsed", None) is None:
                    raw_c = getattr(msg, "content", None) or ""
                    if not raw_c.strip():
                        if self.debug:
                            self._emit_debug(
                                f"{prefix} parse() returned parsed=None with empty content; "
                                "falling back to chat.completions.create"
                            )
                        return _fallback_create()
                return resp
            except Exception as exc:
                if "connection" in str(exc).lower() or "timeout" in str(exc).lower():
                    raise
                if self.debug:
                    self._emit_debug(
                        f"{prefix} parse() failed ({exc}); falling back to chat.completions.create"
                    )
                return _fallback_create()

        response = execute_with_retry(
            _call,
            max_retries=self.max_retries,
            agent_name=self.active_agent,
            debug=self.debug,
            debug_sink=self.debug_sink,
        )

        self.last_usage = self._extract_usage(response)
        message = response.choices[0].message

        if getattr(message, "parsed", None) is not None:
            try:
                return response_model.model_validate(message.parsed)
            except ValidationError as exc:
                content = getattr(message, "content", None) or str(message.parsed)
                if self.debug:
                    preview = content[:500] + "... [truncated]" if len(content) > 500 else content
                    self._emit_debug(f"{prefix} raw response preview (first 500 chars):\n{preview}")
                    self._emit_debug(f"{prefix} validation error details:\n{exc}")
                raise StructuredOutputError(
                    f"OpenRouter response failed {response_model.__name__} validation.",
                    raw_response=content,
                    validation_error=exc,
                ) from exc

        content = getattr(message, "content", None)
        if content and content.strip():
            try:
                return parse_structured_output(
                    content,
                    response_model,
                )
            except StructuredOutputError as exc:
                if self.debug:
                    preview = (
                        content[:500] + "... [truncated]"
                        if len(content) > 500
                        else content
                    )
                    self._emit_debug(
                        f"{prefix} raw response preview (first 500 chars):\n{preview}"
                    )
                    if exc.validation_error:
                        self._emit_debug(
                            f"{prefix} validation error details:\n{exc.validation_error}"
                        )
                raise

        raise StructuredOutputError(
            "OpenRouter returned no structured response.",
        )
