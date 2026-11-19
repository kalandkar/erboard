from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from erboard.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
    LLMResponse,
    LLMUsage,
)
from erboard.llm.models import (
    LLMProvider as LLMProviderEnum,
)
from erboard.llm.provider import LLMProvider
from erboard.llm.structured import parse_structured_output

T = TypeVar("T", bound=BaseModel)


class MockLLMProvider(LLMProvider):
    """Deterministic LLM provider used for development and tests."""

    def __init__(
        self,
        response: str = "Mock LLM response.",
        model: str = "mock-model",
        *,
        usage: LLMUsage | None = None,
    ) -> None:
        self.response = response
        self.model = model
        self.configured_usage = usage
        self.last_usage: LLMUsage | None = usage

    def generate(
        self,
        request: LLMRequest | None = None,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
    ) -> Any:
        if self.configured_usage is not None:
            self.last_usage = self.configured_usage.model_copy()

        if request is not None:
            return LLMResponse(
                content=self.response,
                model=request.model or self.model,
                provider=LLMProviderEnum.OLLAMA,
                usage=self.last_usage,
            )

        return self.response

    def generate_structured(
        self,
        request: LLMRequest | None = None,
        output_model: type[T] | None = None,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        response_model: type[T] | None = None,
    ) -> T:
        target_model = response_model or output_model
        if target_model is None:
            raise ValueError("response_model or output_model is required.")

        if request is None:
            messages = []
            if system_prompt:
                messages.append(
                    LLMMessage(
                        role=LLMMessageRole.SYSTEM,
                        content=system_prompt,
                    )
                )
            if user_prompt:
                messages.append(
                    LLMMessage(
                        role=LLMMessageRole.USER,
                        content=user_prompt,
                    )
                )
            request = LLMRequest(
                messages=messages,
                model=self.model,
                response_schema=target_model.model_json_schema(),
            )

        response = self.generate(request)
        content = response.content if isinstance(response, LLMResponse) else str(response)

        if content == "Mock LLM response.":
            try:
                return parse_structured_output(
                    content,
                    target_model,
                )
            except Exception:
                content = '{"summary": "Mock LLM response.", "findings": []}'

        return parse_structured_output(
            content,
            target_model,
        )
