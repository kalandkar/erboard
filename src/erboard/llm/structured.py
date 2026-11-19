import json

from pydantic import BaseModel, ValidationError

from erboard.llm.errors import StructuredOutputError
from erboard.llm.json_utils import extract_json_payload


def parse_structured_output[T: BaseModel](
    response: str,
    model_type: type[T],
) -> T:
    """Parse and validate an LLM response as a Pydantic model."""

    text = response.strip()

    if not text:
        raise StructuredOutputError(
            "LLM returned an empty response.",
            raw_response=response,
        )

    sanitized = extract_json_payload(text)
    if not sanitized.strip():
        raise StructuredOutputError(
            "LLM returned an empty response.",
            raw_response=response,
        )

    try:
        payload = json.loads(sanitized)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(
            "LLM returned invalid JSON.",
            raw_response=response,
            validation_error=None,
        ) from exc

    if not isinstance(payload, dict):
        raise StructuredOutputError(
            "LLM structured output must be a JSON object.",
            raw_response=response,
            validation_error=None,
        )

    try:
        return model_type.model_validate(payload)
    except ValidationError as exc:
        raise StructuredOutputError(
            f"LLM response failed {model_type.__name__} validation.",
            raw_response=response,
            validation_error=exc,
        ) from exc
