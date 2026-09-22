from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel

from erb.llm.models import LLMRequest, LLMResponse
from erb.llm.structured import parse_structured_output

T = TypeVar("T", bound=BaseModel)


class LLMProviderClient(ABC):
    """Provider-neutral interface for LLM implementations."""

    @abstractmethod
    def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Generate a response from an LLM."""
        raise NotImplementedError

    def generate_structured(
        self,
        request: LLMRequest,
        output_model: type[T],
    ) -> T:
        """Generate and validate structured output using the generic fallback."""

        structured_request = request.model_copy(
            update={
                "response_schema": output_model.model_json_schema(),
            }
        )
        response = self.generate(structured_request)

        return parse_structured_output(
            response.content,
            output_model,
        )
