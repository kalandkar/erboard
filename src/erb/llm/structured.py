import json

from pydantic import BaseModel, ValidationError

from erb.llm.errors import StructuredOutputError


def parse_structured_output[T: BaseModel](
    response: str,
    model_type: type[T],
) -> T:
    """Parse and validate an LLM response as a Pydantic model."""

    text = response.strip()

    if not text:
        raise StructuredOutputError(
            "LLM returned an empty response.",
        )

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(
            "LLM returned invalid JSON.",
        ) from exc

    if not isinstance(payload, dict):
        raise StructuredOutputError(
            "LLM structured output must be a JSON object.",
        )

    try:
        return model_type.model_validate(payload)
    except ValidationError as exc:
        raise StructuredOutputError(
            f"LLM response failed {model_type.__name__} validation.",
        ) from exc
