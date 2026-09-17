from abc import ABC, abstractmethod

from erb.llm.models import LLMRequest, LLMResponse


class LLMProviderClient(ABC):
    """Provider-neutral interface for LLM implementations."""

    @abstractmethod
    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Generate a response from an LLM."""
        raise NotImplementedError
