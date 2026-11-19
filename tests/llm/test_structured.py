import pytest
from pydantic import BaseModel

from erboard.llm.errors import StructuredOutputError
from erboard.llm.structured import parse_structured_output


class ExampleResponse(BaseModel):
    summary: str
    count: int


def test_parses_valid_structured_output() -> None:
    result = parse_structured_output(
        '{"summary": "Review complete", "count": 3}',
        ExampleResponse,
    )

    assert result.summary == "Review complete"
    assert result.count == 3


def test_rejects_empty_response() -> None:
    with pytest.raises(
        StructuredOutputError,
        match="empty response",
    ):
        parse_structured_output(
            "",
            ExampleResponse,
        )


def test_rejects_invalid_json() -> None:
    with pytest.raises(
        StructuredOutputError,
        match="invalid JSON",
    ):
        parse_structured_output(
            "not json",
            ExampleResponse,
        )


def test_rejects_non_object_json() -> None:
    with pytest.raises(
        StructuredOutputError,
        match="must be a JSON object",
    ):
        parse_structured_output(
            '["item"]',
            ExampleResponse,
        )


def test_rejects_schema_validation_failure() -> None:
    with pytest.raises(
        StructuredOutputError,
        match="failed ExampleResponse validation",
    ):
        parse_structured_output(
            '{"summary": "Review complete", "count": "invalid"}',
            ExampleResponse,
        )
