from copy import deepcopy
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from erb.llm.errors import (
    LLMConfigurationError,
    LLMProviderError,
    LLMResponseError,
    StructuredOutputError,
)
from erb.llm.models import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMUsage,
)
from erb.llm.provider import LLMProviderClient

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(LLMProviderClient):
    """Google Gemini implementation of the LLM provider contract."""

    def __init__(
        self,
        api_key: str | None,
        model: str,
    ) -> None:
        if not api_key:
            raise LLMConfigurationError("ERB_GEMINI_API_KEY is not configured.")

        if not model:
            raise LLMConfigurationError("ERB_LLM_MODEL is not configured.")

        self.model = model

        self.client = genai.Client(
            api_key=api_key,
        )

    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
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

        content = response.text

        if not content:
            raise LLMResponseError("Gemini returned an empty response.")

        usage = self._extract_usage(
            response,
        )

        return LLMResponse(
            content=content,
            model=request.model or self.model,
            provider=LLMProvider.GEMINI,
            usage=usage,
            raw_response=response,
        )

    def generate_structured(
        self,
        request: LLMRequest,
        output_model: type[T],
    ) -> T:
        """Generate structured output using Gemini's native Pydantic schema support."""

        system_instruction, user_content = self._split_messages(request)
        response = self._generate_content(
            request,
            user_content,
            self._build_config(
                request,
                response_schema=output_model,
                system_instruction=system_instruction,
            ),
        )
        content = getattr(response, "text", None)

        if not content:
            raise StructuredOutputError(
                "Gemini returned an empty structured response.",
            )

        try:
            return output_model.model_validate_json(content)
        except ValidationError as exc:
            raise StructuredOutputError(
                f"Gemini response failed {output_model.__name__} validation.",
            ) from exc

    def _generate_content(
        self,
        request: LLMRequest,
        user_content: str,
        config: types.GenerateContentConfig,
    ) -> object:
        try:
            return self.client.models.generate_content(
                model=request.model or self.model,
                contents=user_content,
                config=config,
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

        # Gemini 3.x has deprecated the traditional sampling
        # parameters such as temperature. Only send temperature
        # when explicitly requested by a caller.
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
