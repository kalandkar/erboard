from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class LLMProviderName(StrEnum):
    GEMINI = "gemini"
    OPENROUTER = "openrouter"
    OLLAMA = "ollama"


class LLMConfig(BaseModel):
    provider: LLMProviderName | str
    model: str = "gemini-3.1-flash-lite"
    api_key: str | None = None
    base_url: str | None = None
    debug: bool = False
    timeout: float | None = None
    max_retries: int | None = None

    def __init__(self, **data: Any) -> None:
        if "gemini_api_key" in data and "api_key" not in data:
            data["api_key"] = data.pop("gemini_api_key")
        super().__init__(**data)

    @classmethod
    def from_environment(
        cls,
        provider: LLMProviderName | None = None,
        model: str | None = None,
    ) -> LLMConfig:
        from erb.llm.configuration import build_llm_config

        return build_llm_config(provider=provider, model=model)
