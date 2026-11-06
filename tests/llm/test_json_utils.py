import json

from pydantic import BaseModel

from erb.llm.json_utils import append_schema_to_prompt, extract_json_payload


class SampleModel(BaseModel):
    summary: str
    items: list[str] = []


def test_extract_json_payload_plain_json() -> None:
    raw = '{"summary": "all good", "items": ["a", "b"]}'
    assert json.loads(extract_json_payload(raw)) == {"summary": "all good", "items": ["a", "b"]}


def test_extract_json_payload_strip_think_tags() -> None:
    raw = (
        "<think>Let me ponder this for a moment...\nDone pondering.</think>"
        '{"summary": "after thought"}'
    )
    assert json.loads(extract_json_payload(raw)) == {"summary": "after thought"}


def test_extract_json_payload_markdown_fences() -> None:
    raw = """Here is the result:
```json
{
  "summary": "inside fence",
  "items": []
}
```
Hope this helps!"""
    assert json.loads(extract_json_payload(raw)) == {"summary": "inside fence", "items": []}


def test_extract_json_payload_conversational_text_outermost() -> None:
    raw = (
        'Sure thing! The data is: {"summary": "no fences", "nested": {"k": "}"}} '
        "Thanks! Note: {x} is ignored."
    )
    extracted = extract_json_payload(raw)
    assert json.loads(extracted) == {"summary": "no fences", "nested": {"k": "}"}}


def test_extract_json_payload_repairs_trailing_commas() -> None:
    raw = '{"summary": "with commas", "items": ["one", "two", ], }'
    extracted = extract_json_payload(raw)
    assert json.loads(extracted) == {"summary": "with commas", "items": ["one", "two"]}


def test_extract_json_payload_preserves_commas_inside_strings() -> None:
    raw = '{"summary": "hello, } world", "items": ["a, ] b", ], }'
    extracted = extract_json_payload(raw)
    data = json.loads(extracted)
    assert data["summary"] == "hello, } world"
    assert data["items"] == ["a, ] b"]


def test_extract_json_payload_empty_and_whitespace() -> None:
    assert extract_json_payload("") == ""
    assert extract_json_payload("   \n  ") == ""
    assert extract_json_payload("<think>only thoughts</think>") == ""


def test_append_schema_to_prompt() -> None:
    sys_p, user_p = append_schema_to_prompt("system prompt", "user prompt", SampleModel)
    assert "system prompt" in sys_p
    assert "SampleModel" in sys_p
    assert "user prompt" == user_p

    # When system prompt is empty
    sys_p2, user_p2 = append_schema_to_prompt("", "user prompt", SampleModel)
    assert sys_p2 == ""
    assert "user prompt" in user_p2
    assert "SampleModel" in user_p2


def test_extract_json_payload_unclosed_think_block() -> None:
    raw = (
        "<think>Still thinking about this repository and its architecture...\n"
        '{"summary": "recovered from unclosed think", "items": ["item1"]}'
    )
    extracted = extract_json_payload(raw)
    parsed = json.loads(extracted)
    assert parsed["summary"] == "recovered from unclosed think"
    assert parsed["items"] == ["item1"]


def test_extract_json_payload_orphan_close_think_tag() -> None:
    raw = (
        "Some pre-existing thoughts...</think>\n"
        '{"summary": "orphan close tag", "items": []}'
    )
    extracted = extract_json_payload(raw)
    parsed = json.loads(extracted)
    assert parsed["summary"] == "orphan close tag"


def test_extract_json_payload_escapes_raw_control_chars_in_strings() -> None:
    # Raw literal newline and tab inside string literals
    raw = '{\n  "summary": "Line 1\nLine 2\twith tab",\n  "items": ["multi\nline"]\n}'
    extracted = extract_json_payload(raw)
    parsed = json.loads(extracted)
    assert parsed["summary"] == "Line 1\nLine 2\twith tab"
    assert parsed["items"] == ["multi\nline"]


def test_extract_json_payload_repairs_truncated_closing_brackets() -> None:
    # Truncated missing `]}`
    raw = '{"summary": "almost done", "items": ["a", "b"'
    extracted = extract_json_payload(raw)
    parsed = json.loads(extracted)
    assert parsed["summary"] == "almost done"
    assert parsed["items"] == ["a", "b"]


def test_extract_json_payload_salvages_truncated_array_items() -> None:
    # Truncated in the middle of a second object
    raw = '{"items": [{"title": "complete item 1"}, {"title": "incomplete ite'
    extracted = extract_json_payload(raw)
    parsed = json.loads(extracted)
    assert len(parsed["items"]) >= 1
    assert parsed["items"][0]["title"] == "complete item 1"

