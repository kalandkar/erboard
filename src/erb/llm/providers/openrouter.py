from __future__ import annotations

from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from erb.llm.errors import StructuredOutputError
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
