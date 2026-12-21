from __future__ import annotations

import json
import logging
import os
import sys
import warnings
from collections.abc import Callable
from copy import deepcopy
from typing import Any, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from erboard.llm.config import normalize_thinking_level
from erboard.llm.defaults import DEFAULT_MAX_RETRIES
from erboard.llm.errors import (
    LLMConfigurationError,
    LLMProviderError,
    LLMResponseError,
    StructuredOutputError,
)
from erboard.llm.format_retry import (
    append_retry_instruction,
    build_critical_retry_instruction,
    calculate_retry_temperature,
    emit_format_retry_diagnostic,
    raise_if_budget_exhausted,
)
from erboard.llm.models import (
    LLMProvider as LLMProviderEnum,
)
from erboard.llm.models import (
    LLMRequest,
    LLMResponse,
    LLMUsage,
)
from erboard.llm.provider import LLMProvider
from erboard.llm.retry import create_retry_budget, execute_with_retry
from erboard.llm.structured import parse_structured_output
from erboard.logging import get_logger, log_event

_logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)


class _NonRetryableGeminiError(ValueError):
    """Internal sentinel that bypasses execute_with_retry for deterministic 400/404 errors."""

    def __init__(self, original: Exception) -> None:
        super().__init__(str(original))
        self.original = original


def _is_non_retryable_client_error(exc: BaseException) -> bool:
    """Return True for deterministic HTTP 400 (INVALID_ARGUMENT) or 404 (NOT_FOUND) errors."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        is_client_err = (
            isinstance(cur, genai_errors.ClientError) or type(cur).__name__ == "ClientError"
        )
        if is_client_err:
            code = getattr(cur, "code", None)
            if code is None:
                code = getattr(cur, "status_code", None)
            status = getattr(cur, "status", None)
            status_upper = status.strip().upper() if isinstance(status, str) else ""
            if code in (400, 404) or status_upper in ("INVALID_ARGUMENT", "NOT_FOUND"):
                return True
        cur = cur.__cause__ or cur.__context__
    return False


def _format_gemini_error(exc: Exception, is_vertex: bool = False) -> str:
    msg = str(exc)
    if is_vertex:
        return msg
    err_text = msg.upper()
    if (
        "API_KEY_SERVICE_BLOCKED" in err_text
        or "SERVICE_DISABLED" in err_text
        or "PERMISSION_DENIED" in err_text
        or "CREDENTIALS MISMATCH" in err_text
        or (
            "403" in err_text
            and ("API KEY" in err_text or "CREDENTIAL" in err_text or "PERMISSION" in err_text)
        )
        or (
            "400" in err_text
            and (
                "API KEY" in err_text or "CREDENTIAL" in err_text or "INVALID_ARGUMENT" in err_text
            )
        )
    ):
        hint = (
            "\nHint: If you are using Google Cloud Vertex AI, pass '--vertex-ai' or configure "
            "ERB_LLM_PROVIDER=vertex-ai. Use '--gemini' for Google AI Studio API keys."
        )
        return f"{msg}{hint}"
    return msg


class GeminiProvider(LLMProvider):
    """Google Gemini / Vertex AI implementation of the LLM provider contract."""

    model: str = ""
    timeout: float | None = None
    max_retries: int = DEFAULT_MAX_RETRIES
    debug: bool = False
    debug_sink: Callable[[str], None] | None = None
    active_agent: str | None = None
    vertexai: bool = False
    project: str | None = None
    location: str | None = None
    api_key: str | None = None
    thinking_level: str | None = None

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "",
        timeout: float | None = None,
        max_retries: int | None = None,
        debug: bool = False,
        debug_sink: Callable[[str], None] | None = None,
        vertexai: bool = False,
        project: str | None = None,
        location: str | None = None,
        thinking_level: str | None = None,
        **kwargs: Any,
    ) -> None:
        key = api_key or kwargs.get("api_key")
        chosen_model = model or kwargs.get("model", "")
        is_vertex = vertexai or kwargs.get("vertexai", False)

        if is_vertex:
            from erboard.llm.errors import VertexConfigurationError
            from erboard.llm.vertex_diagnostics import resolve_vertex_auth

            auth_state = resolve_vertex_auth(
                vertex_project=project or kwargs.get("project"),
                vertex_location=location or kwargs.get("location"),
                api_key=key,
            )
            if auth_state.mode == "none":
                raise VertexConfigurationError(
                    "Vertex AI requires either a GCP project ID (ERB_VERTEX_PROJECT / "
                    "--vertex-project with ADC) or a Vertex AI API key (ERB_VERTEX_API_KEY). "
                    "Run 'erboard setup --provider vertex-ai' to configure."
                )

            if auth_state.mode == "adc_project":
                self.vertexai = True
                self.project = auth_state.project
                self.location = auth_state.location
                self.api_key = None
            else:
                self.vertexai = True
                self.project = None
                self.location = None
                self.api_key = key or os.getenv("ERB_VERTEX_API_KEY")
        else:
            if not key:
                raise LLMConfigurationError("ERB_GEMINI_API_KEY is required when using Gemini.")
            self.vertexai = False
            self.project = None
            self.location = None
            self.api_key = key

        if not chosen_model:
            raise LLMConfigurationError("ERB_LLM_MODEL is not configured.")

        try:
            self.thinking_level = normalize_thinking_level(thinking_level, label="thinking_level")
        except ValueError as exc:
            raise LLMConfigurationError(str(exc)) from exc

        self.model = chosen_model
        self.timeout = timeout
        self.max_retries = max_retries if max_retries is not None else DEFAULT_MAX_RETRIES
        self.debug = debug
        self.debug_sink = debug_sink
        self.active_agent = None

        # SDK retries disabled (attempts=1) so ERBoard owns retries and observability.
        http_options = types.HttpOptions(
            timeout=int(timeout * 1000) if timeout is not None else None,
            retry_options=types.HttpRetryOptions(attempts=1),
        )

        if self.vertexai:
            if self.project:
                self.client = genai.Client(
                    vertexai=True,
                    project=self.project,
                    location=self.location,
                    http_options=http_options,
                )
            else:
                self.client = genai.Client(
                    vertexai=True,
                    api_key=self.api_key,
                    http_options=http_options,
                )
        else:
            self.client = genai.Client(
                api_key=self.api_key,
                http_options=http_options,
            )

    def _emit_debug(self, message: str) -> None:
        """Emit diagnostic message to debug_sink or sys.stderr without polluting stdout."""
        if self.debug_sink is not None:
            self.debug_sink(message)
        else:
            sys.stderr.write(message + "\n")
            sys.stderr.flush()

    def _run_with_retry(
        self,
        operation: Callable[[], Any],
        *,
        retry_budget: Any = None,
    ) -> Any:
        """Execute an SDK call via execute_with_retry, failing fast on 400/404 ClientErrors."""

        def _guarded() -> Any:
            try:
                return operation()
            except Exception as exc:
                if _is_non_retryable_client_error(exc):
                    raise _NonRetryableGeminiError(exc) from exc
                raise

        try:
            return execute_with_retry(
                _guarded,
                max_retries=self.max_retries,
                agent_name=self.active_agent,
                debug=self.debug,
                debug_sink=self.debug_sink,
                retry_budget=retry_budget,
            )
        except _NonRetryableGeminiError as wrapper:
            raise wrapper.original from wrapper.__cause__

    def _apply_thinking_config(
        self,
        config_kwargs: dict[str, Any],
        *,
        model_name: str,
    ) -> None:
        """Attach thinking_config and emit diagnostics when thinking_level is explicitly set."""
        if self.thinking_level is None:
            return
        if self.thinking_level == "xhigh":
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore",
                    message=r".*is not a valid ThinkingLevel",
                    category=UserWarning,
                )
                config_kwargs["thinking_config"] = types.ThinkingConfig(
                    thinking_level=self.thinking_level,
                )
        else:
            config_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=self.thinking_level,
            )
        prefix = f"[{self.active_agent}]" if self.active_agent else "[gemini]"
        if self.debug:
            self._emit_debug(f"{prefix} thinking_level: {self.thinking_level}")
        log_event(
            _logger,
            logging.DEBUG,
            "gemini_thinking_level",
            f"{prefix} using thinking_level={self.thinking_level}",
            data={
                "model": model_name,
                "thinking_level": self.thinking_level,
                "vertexai": self.vertexai,
            },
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
                provider=LLMProviderEnum.VERTEX_AI if self.vertexai else LLMProviderEnum.GEMINI,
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
        self._apply_thinking_config(config_kwargs, model_name=self.model)

        config = types.GenerateContentConfig(**config_kwargs)

        def _call() -> Any:
            return self.client.models.generate_content(
                model=self.model,
                contents=user_prompt,
                config=config,
            )

        try:
            response = self._run_with_retry(_call)
        except Exception as exc:
            raise LLMProviderError(
                f"Gemini request failed: {_format_gemini_error(exc, is_vertex=self.vertexai)}"
            ) from exc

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
        total_format_attempts = 1 if self.max_retries <= 0 else max(5, 1 + self.max_retries)
        budget = create_retry_budget(max_retries=self.max_retries, timeout=self.timeout)
        last_error: Exception | None = None
        current_user_content = base_user_content

        for attempt in range(1, total_format_attempts + 1):
            if attempt > 1 and last_error is not None:
                raise_if_budget_exhausted(
                    budget,
                    prefix=prefix,
                    format_attempt=attempt,
                    error=last_error,
                    provider_label="Gemini",
                    model_name=target_model.__name__,
                    logger=_logger,
                )
                instruction = build_critical_retry_instruction(last_error)
                current_user_content = append_retry_instruction(base_user_content, instruction)
                emit_format_retry_diagnostic(
                    prefix,
                    attempt - 1,
                    total_format_attempts,
                    debug=self.debug,
                    debug_sink=self.debug_sink,
                    reason=str(last_error),
                    raw_response=getattr(last_error, "raw_response", None),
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
            self._apply_thinking_config(config_kwargs, model_name=model_to_use)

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
                response = self._run_with_retry(_call, retry_budget=budget)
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
                        parsed_res = parse_structured_output(content, target_model)
                        log_event(
                            _logger,
                            logging.INFO,
                            "json_repair_applied",
                            f"{prefix} salvaged Gemini structured output via "
                            "parse_structured_output",
                            data={
                                "target_model": target_model.__name__,
                                "raw_length": len(content),
                            },
                        )
                        return parsed_res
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
                    err_data: dict[str, Any] = {
                        "attempt": attempt,
                        "total_attempts": total_format_attempts,
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                    }
                    raw_resp = getattr(exc, "raw_response", None) or content
                    if raw_resp and _logger.isEnabledFor(logging.DEBUG):
                        err_data["raw_snippet"] = raw_resp[:500]
                    log_event(
                        _logger,
                        logging.ERROR,
                        "format_retry_exhausted",
                        f"{prefix} structured output validation failed after {attempt} attempt(s)",
                        data=err_data,
                    )
                    if isinstance(exc, StructuredOutputError):
                        raise
                    raise StructuredOutputError(
                        f"Gemini response failed {target_model.__name__} validation.",
                        raw_response=content,
                        validation_error=exc if isinstance(exc, ValidationError) else None,
                    ) from exc
                raise_if_budget_exhausted(
                    budget,
                    prefix=prefix,
                    format_attempt=attempt,
                    error=exc,
                    provider_label="Gemini",
                    model_name=target_model.__name__,
                    raw_response=content,
                    logger=_logger,
                )
            except Exception as exc:
                err_text = _format_gemini_error(exc, is_vertex=self.vertexai)
                raise LLMProviderError(f"Gemini request failed: {err_text}") from exc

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
            return self._run_with_retry(_call)
        except Exception as exc:
            raise LLMProviderError(
                f"Gemini request failed: {_format_gemini_error(exc, is_vertex=self.vertexai)}"
            ) from exc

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
        self._apply_thinking_config(config_kwargs, model_name=request.model or self.model)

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
