from erb.llm.models import LLMRequest, LLMResponse
from erb.llm.provider import LLMProviderClient


class LLMService:
    """Application-level interface for LLM generation."""

    def __init__(
        self,
        provider: LLMProviderClient,
    ) -> None:
        self.provider = provider

    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        return self.provider.generate(
            request,
        )
