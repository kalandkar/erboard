from __future__ import annotations

import json
import logging
import re

from pydantic import BaseModel

from erboard.logging import get_logger, log_event

_logger = get_logger(__name__)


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


def _escape_control_chars_in_strings(text: str) -> str:
    """Escape raw unescaped control characters (\n, \r, \t, etc.) inside JSON string literals."""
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
        if in_string:
            if ch == "\n":
                result.append("\\n")
                i += 1
                continue
            if ch == "\r":
                result.append("\\r")
                i += 1
                continue
            if ch == "\t":
                result.append("\\t")
                i += 1
                continue
            if ord(ch) < 32:
                result.append(f"\\u{ord(ch):04x}")
                i += 1
                continue
        result.append(ch)
        i += 1
    return "".join(result)


def _close_unbalanced_delimiters(text: str) -> str:
    """Close unclosed strings and unbalanced { / [ delimiters in truncated JSON."""
    stack: list[str] = []
    in_string = False
    escape = False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if escape:
            escape = False
            i += 1
            continue
        if ch == "\\":
            if in_string:
                escape = True
            i += 1
            continue
        if ch == '"':
            in_string = not in_string
            i += 1
            continue
        if not in_string:
            if ch in "{[":
                stack.append(ch)
            elif ch in "}]":
                if stack:
                    top = stack[-1]
                    if (ch == "}" and top == "{") or (ch == "]" and top == "["):
                        stack.pop()
        i += 1

    if not stack and not in_string:
        return text

    closing = []
    repaired = text
    if in_string:
        if repaired.endswith("\\"):
            repaired = repaired[:-1]
        repaired += '"'

    stripped = repaired.rstrip()
    if stripped.endswith(":"):
        repaired = stripped + " null"

    for delim in reversed(stack):
        if delim == "{":
            closing.append("}")
        elif delim == "[":
            closing.append("]")

    repaired = repaired + "".join(closing)
    return _remove_trailing_commas(repaired)


def _salvage_truncated_json(text: str) -> str | None:
    """Salvage truncated JSON by closing delimiters or truncating to last valid comma."""
    # Attempt 1: direct closing of unbalanced delimiters
    candidate = _close_unbalanced_delimiters(text)
    candidate = _remove_trailing_commas(candidate)
    try:
        json.loads(candidate)
        return candidate
    except json.JSONDecodeError:
        pass

    # Attempt 2: If candidate ends with dangling key or incomplete item,
    # cut back to preceding comma outside strings and retry delimiter closing
    cur = text
    for _ in range(10):
        last_comma = -1
        in_str = False
        esc = False
        for idx, ch in enumerate(cur):
            if esc:
                esc = False
                continue
            if ch == "\\":
                if in_str:
                    esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if not in_str and ch == ",":
                last_comma = idx

        if last_comma == -1:
            break

        cur = cur[:last_comma]
        cand = _close_unbalanced_delimiters(cur)
        cand = _remove_trailing_commas(cand)
        try:
            json.loads(cand)
            return cand
        except json.JSONDecodeError:
            pass

    return None


def _apply_progressive_repairs(text: str) -> str:
    """Apply progressive, deterministic repairs to a candidate JSON string."""
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass

    # 1. Remove trailing commas
    candidate = _remove_trailing_commas(text)
    try:
        json.loads(candidate)
        log_event(
            _logger,
            logging.INFO,
            "json_repair_applied",
            "Applied JSON trailing-comma repair",
            data={
                "stage": "trailing_commas",
                "raw_length": len(text),
                "repaired_length": len(candidate),
            },
        )
        return candidate
    except json.JSONDecodeError:
        pass

    # 2. Escape raw control characters inside JSON strings
    candidate = _escape_control_chars_in_strings(text)
    try:
        json.loads(candidate)
        log_event(
            _logger,
            logging.INFO,
            "json_repair_applied",
            "Applied JSON control-character escape repair",
            data={
                "stage": "control_chars",
                "raw_length": len(text),
                "repaired_length": len(candidate),
            },
        )
        return candidate
    except json.JSONDecodeError:
        pass

    # 3. Escape control characters + remove trailing commas
    candidate = _remove_trailing_commas(_escape_control_chars_in_strings(text))
    try:
        json.loads(candidate)
        log_event(
            _logger,
            logging.INFO,
            "json_repair_applied",
            "Applied JSON control-char and trailing-comma repair",
            data={
                "stage": "control_chars_and_trailing_commas",
                "raw_length": len(text),
                "repaired_length": len(candidate),
            },
        )
        return candidate
    except json.JSONDecodeError:
        pass

    # 4. Salvage truncated / unbalanced delimiters
    salvaged = _salvage_truncated_json(candidate)
    if salvaged is not None:
        log_event(
            _logger,
            logging.INFO,
            "json_repair_applied",
            "Applied truncated JSON delimiter salvage",
            data={
                "stage": "salvage_truncated",
                "raw_length": len(text),
                "repaired_length": len(salvaged),
            },
        )
        return salvaged

    if candidate != text:
        salvaged = _salvage_truncated_json(text)
        if salvaged is not None:
            log_event(
                _logger,
                logging.INFO,
                "json_repair_applied",
                "Applied truncated JSON delimiter salvage",
                data={
                    "stage": "salvage_truncated",
                    "raw_length": len(text),
                    "repaired_length": len(salvaged),
                },
            )
            return salvaged

    return candidate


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

    1. Strip <think>...</think> reasoning blocks, including unclosed or orphan tags.
    2. Extract content from Markdown fenced code blocks (```json ... ``` or ``` ... ```).
    3. Locate matching outermost {...} or [...] from any surrounding conversational text.
    4. Progressively repair common LLM JSON quirks (trailing commas, unescaped control chars,
       and truncated/unbalanced delimiters).
    """
    if not raw_text or not raw_text.strip():
        return ""

    # 1. Strip reasoning blocks (<think>...</think>, orphan </think>, unclosed <think>)
    text = re.sub(r"(?is)<think>.*?</think>", "", raw_text).strip()

    if re.search(r"(?i)</think>", text):
        text = re.sub(r"(?is)^.*?</think>", "", text).strip()

    if re.search(r"(?i)<think>", text):
        m = re.search(r"(```(?:json)?\s*[{\[]|```[{\[]|[{\[])", text, re.IGNORECASE)
        if m:
            text = text[m.start() :].strip()
        else:
            text = re.sub(r"(?is)<think>.*", "", text).strip()

    if not text:
        return ""

    # Check if candidate parses directly or with progressive repairs
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        repaired = _apply_progressive_repairs(text)
        try:
            json.loads(repaired)
            return repaired
        except json.JSONDecodeError:
            pass

    # 2. Extract content from Markdown fenced blocks
    fence_pattern = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
    matches = list(fence_pattern.finditer(text))
    if matches:
        for m in matches:
            candidate = m.group(1).strip()
            repaired = _apply_progressive_repairs(candidate)
            try:
                json.loads(repaired)
                return repaired
            except json.JSONDecodeError:
                pass
        text = matches[0].group(1).strip()
    else:
        # Check for unclosed markdown code fence
        unclosed_fence = re.search(r"```(?:json)?\s*([\s\S]+)", text, re.IGNORECASE)
        if unclosed_fence:
            candidate = unclosed_fence.group(1).strip()
            repaired = _apply_progressive_repairs(candidate)
            try:
                json.loads(repaired)
                return repaired
            except json.JSONDecodeError:
                text = candidate

    # 3. Locate matching outermost {...} or [...]
    extracted = _extract_outermost_json_substring(text)
    if extracted is not None:
        repaired = _apply_progressive_repairs(extracted)
        try:
            json.loads(repaired)
            return repaired
        except json.JSONDecodeError:
            text = extracted
    else:
        # If no balanced closing delimiter, check if candidate starts from first { or [
        first_obj = text.find("{")
        first_arr = text.find("[")
        if first_obj != -1 or first_arr != -1:
            start_idx = (
                first_obj
                if (first_obj != -1 and (first_arr == -1 or first_obj < first_arr))
                else first_arr
            )
            candidate = text[start_idx:]
            repaired = _apply_progressive_repairs(candidate)
            try:
                json.loads(repaired)
                return repaired
            except json.JSONDecodeError:
                pass

    return _apply_progressive_repairs(text)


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
