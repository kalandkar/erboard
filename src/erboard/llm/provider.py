from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from erboard.llm.models import LLMUsage

T = TypeVar("T", bound=BaseModel)


class LLMProvider:
    """Provider-neutral interface for LLM implementations."""

    last_usage: LLMUsage | None = None

    def get_last_usage(self) -> LLMUsage | None:
        """Return the token usage of the most recent LLM invocation, if available."""
        return getattr(self, "last_usage", None)

    def reset_usage(self) -> None:
        """Reset the recorded token usage for the next step."""
        self.last_usage = None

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
