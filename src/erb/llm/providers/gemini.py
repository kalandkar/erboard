from __future__ import annotations

import json
from collections.abc import Callable
from copy import deepcopy
from typing import Any, TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from erb.llm.defaults import DEFAULT_MAX_RETRIES
from erb.llm.errors import (
    LLMConfigurationError,
    LLMProviderError,
    LLMResponseError,
    StructuredOutputError,
)
from erb.llm.format_retry import (
    append_retry_instruction,
    build_critical_retry_instruction,
    calculate_retry_temperature,
    emit_format_retry_diagnostic,
)
from erb.llm.models import (
    LLMProvider as LLMProviderEnum,
)
from erb.llm.models import (
    LLMRequest,
    LLMResponse,
    LLMUsage,
)
from erb.llm.provider import LLMProvider
from erb.llm.retry import execute_with_retry
from erb.llm.structured import parse_structured_output

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(LLMProvider):
    """Google Gemini implementation of the LLM provider contract."""

    model: str = ""
    timeout: float | None = None
    max_retries: int = DEFAULT_MAX_RETRIES
    debug: bool = False
    debug_sink: Callable[[str], None] | None = None
    active_agent: str | None = None

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "",
        timeout: float | None = None,
        max_retries: int | None = None,
        debug: bool = False,
        debug_sink: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        key = api_key or kwargs.get("api_key")
        chosen_model = model or kwargs.get("model", "")

        if not key:
            raise LLMConfigurationError("ERB_GEMINI_API_KEY is required when using Gemini.")

        if not chosen_model:
            raise LLMConfigurationError("ERB_LLM_MODEL is not configured.")

        self.model = chosen_model
        self.timeout = timeout
        self.max_retries = max_retries if max_retries is not None else DEFAULT_MAX_RETRIES
        self.debug = debug
        self.debug_sink = debug_sink
        self.active_agent: str | None = None

        # SDK retries disabled (attempts=1) so ERB owns retries and observability.
        http_options = types.HttpOptions(
            timeout=int(timeout * 1000) if timeout is not None else None,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        self.client = genai.Client(
            api_key=key,
            http_options=http_options,
        )

    def generate(
        self,
        request: LLMRequest | None = None,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
    ) -> Any:
        if request is not None:
            system_instruction, user_content = self._split_messages(request)
            response = self._generate_content(
                request,
                user_content,
                self._build_config(
                    request,
                    response_schema=request.response_schema,
                    system_instruction=system_instruction,
                ),
            )
            content = getattr(response, "text", None)
            if not content:
                raise LLMResponseError("Gemini returned an empty response.")
            usage = self._extract_usage(response)
            self.last_usage = usage
            return LLMResponse(
                content=content,
                model=request.model or self.model,
                provider=LLMProviderEnum.GEMINI,
                usage=usage,
                raw_response=response,
            )

        if not user_prompt:
            raise LLMResponseError("LLM request must contain at least one user message.")

        config_kwargs: dict[str, object] = {
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(
                disable=True,
            ),
        }
        if system_prompt:
            config_kwargs["system_instruction"] = system_prompt

        config = types.GenerateContentConfig(**config_kwargs)

        def _call() -> Any:
            return self.client.models.generate_content(
                model=self.model,
                contents=user_prompt,
                config=config,
            )

        try:
            response = execute_with_retry(
                _call,
                max_retries=self.max_retries,
                agent_name=self.active_agent,
                debug=self.debug,
                debug_sink=self.debug_sink,
            )
        except Exception as exc:
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        self.last_usage = self._extract_usage(response)

        content = getattr(response, "text", None)
        if not content:
            raise LLMResponseError("Gemini returned an empty response.")

        return content

    def generate_structured(
        self,
        request: LLMRequest | None = None,
        output_model: type[T] | None = None,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        response_model: type[T] | None = None,
    ) -> T:
        """Generate structured output using Gemini's native Pydantic schema support."""

        target_model = response_model or output_model
        if target_model is None:
            raise ValueError("response_model or output_model is required.")

        model_to_use = self.model

        if request is not None:
            sys_msg, user_msg = self._split_messages(request)
            system_instruction = sys_msg
            base_user_content = user_msg
            if request.model:
                model_to_use = request.model
            base_temp = request.temperature
        else:
            system_instruction = system_prompt
            base_user_content = user_prompt
            base_temp = None

        if not base_user_content:
            raise LLMResponseError("LLM request must contain at least one user message.")

        prefix = f"[{self.active_agent}]" if self.active_agent else "[gemini]"
        total_format_attempts = 1 if self.max_retries == 0 else max(5, 1 + self.max_retries)
        last_error: Exception | None = None
        current_user_content = base_user_content

        for attempt in range(1, total_format_attempts + 1):
            if attempt > 1 and last_error is not None:
                instruction = build_critical_retry_instruction(last_error)
                current_user_content = append_retry_instruction(base_user_content, instruction)
                emit_format_retry_diagnostic(
                    prefix,
                    attempt - 1,
                    total_format_attempts,
                    debug=self.debug,
                    debug_sink=self.debug_sink,
                )

            current_temp = calculate_retry_temperature(base_temp, attempt)
            config_kwargs: dict[str, Any] = {
                "system_instruction": system_instruction,
                "response_mime_type": "application/json",
                "response_schema": target_model,
                "automatic_function_calling": types.AutomaticFunctionCallingConfig(
                    disable=True,
                ),
            }
            if current_temp is not None:
                config_kwargs["temperature"] = current_temp

            config = types.GenerateContentConfig(**config_kwargs)

            def _call(
                contents: str = current_user_content,
                cfg: types.GenerateContentConfig = config,
            ) -> Any:
                return self.client.models.generate_content(
                    model=model_to_use,
                    contents=contents,
                    config=cfg,
                )

            content: str | None = None
            try:
                response = execute_with_retry(
                    _call,
                    max_retries=self.max_retries,
                    agent_name=self.active_agent,
                    debug=self.debug,
                    debug_sink=self.debug_sink,
                )
                self.last_usage = self._extract_usage(response)
                content = getattr(response, "text", None)
                if not content:
                    raise StructuredOutputError(
                        "Gemini returned an empty structured response.",
                    )

                try:
                    return target_model.model_validate_json(content)
                except ValidationError as exc:
                    # Attempt salvage via parse_structured_output and hardened extract_json_payload
                    try:
                        return parse_structured_output(content, target_model)
                    except Exception:
                        raise StructuredOutputError(
                            f"Gemini response failed {target_model.__name__} validation.",
                            raw_response=content,
                            validation_error=exc,
                        ) from exc
            except (
                StructuredOutputError,
                ValidationError,
                json.JSONDecodeError,
                LLMResponseError,
            ) as exc:
                last_error = exc
                if attempt >= total_format_attempts:
                    if isinstance(exc, StructuredOutputError):
                        raise
                    raise StructuredOutputError(
                        f"Gemini response failed {target_model.__name__} validation.",
                        raw_response=content,
                        validation_error=exc if isinstance(exc, ValidationError) else None,
                    ) from exc
            except Exception as exc:
                raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        if last_error is not None:
            if isinstance(last_error, StructuredOutputError):
                raise last_error
            raise StructuredOutputError(
                f"Gemini response failed {target_model.__name__} validation.",
                raw_response=content,
                validation_error=last_error if isinstance(last_error, ValidationError) else None,
            ) from last_error
        raise StructuredOutputError("Gemini returned an empty structured response.")

    def _generate_content(
        self,
        request: LLMRequest,
        user_content: str,
        config: types.GenerateContentConfig,
    ) -> object:
        def _call() -> Any:
            return self.client.models.generate_content(
                model=request.model or self.model,
                contents=user_content,
                config=config,
            )

        try:
            return execute_with_retry(
                _call,
                max_retries=self.max_retries,
                agent_name=self.active_agent,
                debug=self.debug,
                debug_sink=self.debug_sink,
            )
        except Exception as exc:
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc

    def _build_config(
        self,
        request: LLMRequest,
        response_schema: dict[str, object] | type[BaseModel] | None,
        system_instruction: str | None,
    ) -> types.GenerateContentConfig:
        config_kwargs: dict[str, object] = {
            "system_instruction": system_instruction,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(
                disable=True,
            ),
        }

        if response_schema is not None:
            schema: dict[str, object] | type[BaseModel]

            if isinstance(response_schema, dict):
                schema = self._prepare_response_schema(response_schema)
            else:
                schema = response_schema

            config_kwargs.update(
                {
                    "response_mime_type": "application/json",
                    "response_schema": schema,
                }
            )

        if request.max_output_tokens is not None:
            config_kwargs["max_output_tokens"] = request.max_output_tokens

        if request.temperature is not None:
            config_kwargs["temperature"] = request.temperature

        return types.GenerateContentConfig(
            **config_kwargs,
        )

    @staticmethod
    def _split_messages(
        request: LLMRequest,
    ) -> tuple[str | None, str]:
        system_messages: list[str] = []
        user_messages: list[str] = []

        for message in request.messages:
            if message.role.value == "system":
                system_messages.append(
                    message.content,
                )
            else:
                user_messages.append(
                    message.content,
                )

        if not user_messages:
            raise LLMResponseError("LLM request must contain at least one user message.")

        return (
            "\n\n".join(system_messages) or None,
            "\n\n".join(user_messages),
        )

    @staticmethod
    def _extract_usage(
        response: object,
    ) -> LLMUsage | None:
        usage_metadata = getattr(
            response,
            "usage_metadata",
            None,
        )

        if usage_metadata is None:
            return None

        input_tokens = getattr(
            usage_metadata,
            "prompt_token_count",
            None,
        )

        output_tokens = getattr(
            usage_metadata,
            "candidates_token_count",
            None,
        )

        total_tokens = getattr(
            usage_metadata,
            "total_token_count",
            None,
        )

        return LLMUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )

    @staticmethod
    def _prepare_response_schema(
        schema: dict[str, object],
    ) -> dict[str, object]:
        """Remove JSON Schema keywords unsupported by Gemini Developer API."""

        def clean(value: object) -> object:
            if isinstance(value, dict):
                return {
                    key: clean(child)
                    for key, child in value.items()
                    if key != "additionalProperties"
                }

            if isinstance(value, list):
                return [clean(item) for item in value]

            return value

        prepared = clean(deepcopy(schema))

        if not isinstance(prepared, dict):
            raise TypeError("Response schema must be a dictionary.")

        return prepared
