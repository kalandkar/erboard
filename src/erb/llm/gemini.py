from google import genai
from google.genai import types

from erb.llm.errors import (
    LLMConfigurationError,
    LLMProviderError,
    LLMResponseError,
)
from erb.llm.models import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMUsage,
)
from erb.llm.provider import LLMProviderClient


class GeminiProvider(LLMProviderClient):
    """Google Gemini implementation of the LLM provider contract."""

    def __init__(
        self,
        api_key: str | None,
    ) -> None:
        if not api_key:
            raise LLMConfigurationError("ERB_GEMINI_API_KEY is not configured.")

        self.client = genai.Client(
            api_key=api_key,
        )

    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        system_instruction, user_content = self._split_messages(request)

        try:
            response = self.client.models.generate_content(
                model=request.model,
                contents=user_content,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=request.temperature,
                    max_output_tokens=request.max_output_tokens,
                ),
            )
        except Exception as exc:
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        content = response.text

        if not content:
            raise LLMResponseError("Gemini returned an empty response.")

        usage = self._extract_usage(
            response,
        )

        return LLMResponse(
            content=content,
            model=request.model,
            provider=LLMProvider.GEMINI,
            usage=usage,
            raw_response=response,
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
