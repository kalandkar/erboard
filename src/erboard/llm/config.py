from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, field_validator


class LLMProviderName(StrEnum):
    GEMINI = "gemini"
    VERTEX_AI = "vertex-ai"
    OPENROUTER = "openrouter"
    OLLAMA = "ollama"

    @classmethod
    def _missing_(cls, value: object) -> LLMProviderName | None:
        if isinstance(value, str):
            normalized = value.lower().replace("_", "-")
            if normalized in ("vertex", "vertexai", "vertex-ai"):
                return cls.VERTEX_AI
        return None


class LLMConfig(BaseModel):
    provider: LLMProviderName | str
    model: str = "gemini-3.5-flash-lite"
    api_key: str | None = None
    base_url: str | None = None
    vertex_project: str | None = None
    vertex_location: str | None = None
    openrouter_zdr: bool = False
    debug: bool = False
    timeout: float | None = None
    max_retries: int | None = None

    @field_validator("provider", mode="before")
    @classmethod
    def _validate_provider(cls, v: Any) -> LLMProviderName | str:
        if isinstance(v, str):
            try:
                return LLMProviderName(v.lower())
            except ValueError:
                return v
        return v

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
        from erboard.llm.configuration import build_llm_config

        return build_llm_config(provider=provider, model=model)
