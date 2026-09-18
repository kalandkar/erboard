from erb.llm.config import LLMConfig
from erb.llm.errors import LLMConfigurationError
from erb.llm.gemini import GeminiProvider
from erb.llm.provider import LLMProviderClient


def create_llm_provider(
    config: LLMConfig,
) -> LLMProviderClient:
    if config.provider == "gemini":
        return GeminiProvider(
            api_key=config.gemini_api_key,
            model=config.model,
        )

    raise LLMConfigurationError(f"Unsupported LLM provider: {config.provider}")
