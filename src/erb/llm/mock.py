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
        model: str = "mock-model",
    ) -> None:
        self.response = response
        self.model = model

    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        return LLMResponse(
            content=self.response,
            model=request.model or self.model,
            provider=LLMProvider.OLLAMA,
        )
