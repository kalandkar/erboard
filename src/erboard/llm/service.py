from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from erboard.llm.models import LLMRequest, LLMUsage
from erboard.llm.provider import LLMProvider

T = TypeVar("T", bound=BaseModel)


class LLMService:
    """Application-level interface for LLM generation."""

    def __init__(
        self,
        provider: LLMProvider,
        *,
        rate_pacer: Any | None = None,
    ) -> None:
        self.provider = provider
        self._rate_pacer = rate_pacer

    @property
    def rate_pacer(self) -> Any:
        if self._rate_pacer is not None:
            return self._rate_pacer
        from erboard.llm.rate_pacer import get_global_rate_pacer

        return get_global_rate_pacer()

    @property
    def last_usage(self) -> LLMUsage | None:
        return getattr(self.provider, "last_usage", None)

    def get_last_usage(self) -> LLMUsage | None:
        if hasattr(self.provider, "get_last_usage"):
            return self.provider.get_last_usage()
        return getattr(self.provider, "last_usage", None)

    def reset_usage(self) -> None:
        if hasattr(self.provider, "reset_usage"):
            self.provider.reset_usage()
        elif hasattr(self.provider, "last_usage"):
            self.provider.last_usage = None

    def generate(
        self,
        request: LLMRequest | None = None,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
    ) -> Any:
        if request is not None:
            return self.provider.generate(request)

        return self.provider.generate(
            system_prompt=system_prompt or "",
            user_prompt=user_prompt or "",
        )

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

        if request is not None:
            return self.provider.generate_structured(
                request,
                target_model,
            )

        return self.provider.generate_structured(
            system_prompt=system_prompt or "",
            user_prompt=user_prompt or "",
            response_model=target_model,
        )
