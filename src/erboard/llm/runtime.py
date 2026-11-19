from __future__ import annotations

from erboard.llm.config import LLMProviderName
from erboard.llm.configuration import build_llm_config
from erboard.llm.factory import create_llm_provider
from erboard.llm.service import LLMService


def create_llm_service(
    provider: LLMProviderName | None = None,
    model: str | None = None,
) -> LLMService:
    config = build_llm_config(
        provider=provider,
        model=model,
    )

    llm_provider = create_llm_provider(
        config,
    )

    return LLMService(
        llm_provider,
    )
