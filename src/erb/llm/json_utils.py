from __future__ import annotations

import json
import re

from pydantic import BaseModel


def _remove_trailing_commas(text: str) -> str:
    """Remove trailing commas before closing braces/brackets while respecting string literals."""
    result: list[str] = []
    in_string = False
    escape = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if escape:
            escape = False
            result.append(ch)
            i += 1
            continue
        if ch == "\\":
            if in_string:
                escape = True
            result.append(ch)
            i += 1
            continue
        if ch == '"':
            in_string = not in_string
            result.append(ch)
            i += 1
            continue
        if not in_string and ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
        result.append(ch)
        i += 1
    return "".join(result)


def _extract_outermost_json_substring(text: str) -> str | None:
    """Find matching outermost JSON object {...} or array [...] in text."""
    first_obj = text.find("{")
    first_arr = text.find("[")
    if first_obj == -1 and first_arr == -1:
        return None
    if first_obj != -1 and (first_arr == -1 or first_obj < first_arr):
        start_char, end_char, start_idx = "{", "}", first_obj
    else:
        start_char, end_char, start_idx = "[", "]", first_arr

    depth = 0
    in_string = False
    escape = False
    for i in range(start_idx, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == "\\":
            if in_string:
                escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string:
            if ch == start_char:
                depth += 1
            elif ch == end_char:
                depth -= 1
                if depth == 0:
                    return text[start_idx : i + 1]

    last_idx = text.rfind(end_char)
    if last_idx > start_idx:
        return text[start_idx : last_idx + 1]
    return None


def extract_json_payload(raw_text: str) -> str:
    """Extract and sanitize JSON payload from raw LLM output.

    1. Strip <think>...</think> reasoning blocks (case-insensitive, dotall).
    2. Extract content from Markdown fenced code blocks (```json ... ``` or ``` ... ```).
    3. Locate matching outermost {...} or [...] from any surrounding conversational text.
    4. Repair common minor LLM JSON quirks (such as trailing commas before } or ]).
    """
    if not raw_text or not raw_text.strip():
        return ""

    # 1. Strip any <think>...</think> reasoning blocks
    text = re.sub(r"(?is)<think>.*?</think>", "", raw_text).strip()
    if not text:
        return ""

    # Check if already valid JSON
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass

    # 2. Extract content from Markdown fenced blocks
    fence_pattern = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
    matches = list(fence_pattern.finditer(text))
    if matches:
        for m in matches:
            candidate = m.group(1).strip()
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                # Try repairing candidate
                repaired = _remove_trailing_commas(candidate)
                try:
                    json.loads(repaired)
                    return repaired
                except json.JSONDecodeError:
                    pass
        text = matches[0].group(1).strip()

    # Check if candidate parses directly
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass

    # 3. Locate matching outermost {...} or [...]
    extracted = _extract_outermost_json_substring(text)
    if extracted is not None:
        text = extracted

    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass

    # 4. Repair common minor LLM quirks (trailing commas)
    repaired = _remove_trailing_commas(text)
    try:
        json.loads(repaired)
        return repaired
    except json.JSONDecodeError:
        pass

    return text


def append_schema_to_prompt(
    system_prompt: str,
    user_prompt: str,
    response_model: type[BaseModel],
) -> tuple[str, str]:
    """Append concise JSON schema specification block to system or user prompt."""
    schema = response_model.model_json_schema()
    schema_str = json.dumps(schema, indent=2)
    schema_instruction = (
        "\n\nYou MUST respond with a valid JSON object matching this schema:\n"
        f"```json\n{schema_str}\n```\n"
        "Do not include any conversational preamble or Markdown formatting "
        "other than the JSON object."
    )

    if schema_str in system_prompt or schema_str in user_prompt:
        return system_prompt, user_prompt

    if system_prompt:
        return f"{system_prompt}{schema_instruction}", user_prompt
    return system_prompt, f"{user_prompt}{schema_instruction}"
