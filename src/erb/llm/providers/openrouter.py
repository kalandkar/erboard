from typing import Any, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from erb.llm.errors import StructuredOutputError
from erb.llm.models import LLMUsage
from erb.llm.provider import LLMProvider

T = TypeVar("T", bound=BaseModel)


class OpenRouterProvider(LLMProvider):
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
    ) -> None:
        self.model = model
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
        )
        self.last_usage: LLMUsage | None = None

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
        response = self.client.chat.completions.create(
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
        response = self.client.chat.completions.parse(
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
            response_format=response_model,
        )

        self.last_usage = self._extract_usage(response)
        message = response.choices[0].message

        if message.parsed is None:
            raise StructuredOutputError(
                "OpenRouter returned no structured response.",
            )

        try:
            return response_model.model_validate(message.parsed)
        except ValidationError as exc:
            raise StructuredOutputError(
                f"OpenRouter response failed {response_model.__name__} validation.",
            ) from exc
