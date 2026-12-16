from __future__ import annotations

from erboard.llm.format_retry import (
    append_retry_instruction,
    build_critical_retry_instruction,
)


def test_append_retry_instruction_replaces_earlier_instruction_with_brackets() -> None:
    base_prompt = "Analyze this repository for reliability issues."
    first_error = (
        "Input should be a valid list [type=list_type, input_value='oops', input_type=str]"
    )
    first_instruction = build_critical_retry_instruction(first_error)
    assert "[type=" not in first_instruction

    prompt_after_first_retry = append_retry_instruction(base_prompt, first_instruction)
    assert prompt_after_first_retry == f"{base_prompt}\n\n{first_instruction}"

    second_error = "Field required [type=missing, input_value={'summary': 'ok'}]"
    second_instruction = build_critical_retry_instruction(second_error)
    prompt_after_second_retry = append_retry_instruction(
        prompt_after_first_retry,
        second_instruction,
    )

    assert prompt_after_second_retry == f"{base_prompt}\n\n{second_instruction}"
    assert prompt_after_second_retry.count("[CRITICAL RETRY INSTRUCTION:") == 1
    assert "input_value='oops'" not in prompt_after_second_retry
