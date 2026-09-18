from erb.llm.config import LLMConfig
from erb.llm.factory import create_llm_provider
from erb.llm.service import LLMService


def create_llm_service() -> LLMService:
    config = LLMConfig.from_environment()

    provider = create_llm_provider(
        config,
    )

    return LLMService(
        provider,
    )
