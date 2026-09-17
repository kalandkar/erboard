from erb.llm.models import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
)
from erb.llm.provider import LLMProviderClient


class MockLLMProvider(LLMProviderClient):
    """Deterministic LLM provider used for development and tests."""

    def __init__(
        self,
        response: str = "Mock LLM response.",
    ) -> None:
        self.response = response

    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        return LLMResponse(
            content=self.response,
            model=request.model,
            provider=LLMProvider.OLLAMA,
        )
