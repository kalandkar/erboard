from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMProvider:
    """Provider-neutral interface for LLM implementations."""

    def generate(
        self,
        *args: Any,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        **kwargs: Any,
    ) -> Any:
        raise NotImplementedError

    def generate_structured(
        self,
        *args: Any,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        response_model: type[T] | None = None,
        **kwargs: Any,
    ) -> T:
        raise NotImplementedError


LLMProviderClient = LLMProvider
