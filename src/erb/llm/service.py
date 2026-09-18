from typing import TypeVar

from pydantic import BaseModel

from erb.llm.models import LLMRequest, LLMResponse
from erb.llm.provider import LLMProviderClient

T = TypeVar("T", bound=BaseModel)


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

    def generate_structured(
        self,
        request: LLMRequest,
        output_model: type[T],
    ) -> T:
        structured_request = request.model_copy(
            update={
                "response_schema": output_model.model_json_schema(),
            }
        )

        response = self.generate(
            structured_request,
        )

        return output_model.model_validate_json(
            response.content,
        )
