from pathlib import Path

from erboard.repository.secret_redactor import RedactionResult, redact_secrets

DEFAULT_MAX_LINES = 120
DEFAULT_CONTEXT_LINES = 8


def extract_relevant_excerpt(
    path: Path,
    *,
    max_lines: int = DEFAULT_MAX_LINES,
    context_lines: int = DEFAULT_CONTEXT_LINES,
) -> tuple[str, int, int, bool]:
    """Extract a deterministic representative excerpt from a text file (with secret redaction)."""
    excerpt, start, end, is_excerpt, _ = extract_relevant_excerpt_with_redaction(
        path,
        max_lines=max_lines,
        context_lines=context_lines,
    )
    return excerpt, start, end, is_excerpt


def extract_relevant_excerpt_with_redaction(
    path: Path,
    *,
    max_lines: int = DEFAULT_MAX_LINES,
    context_lines: int = DEFAULT_CONTEXT_LINES,
) -> tuple[str, int, int, bool, RedactionResult]:
    """Extract a deterministic representative excerpt after redacting inline secrets."""
    raw_content = path.read_text(
        encoding="utf-8",
    )
    redaction = redact_secrets(raw_content, file_path=path)
    lines = redaction.text.splitlines()

    if not lines:
        return "", 1, 1, False, redaction

    if len(lines) <= max_lines:
        return "\n".join(lines), 1, len(lines), False, redaction

    relevant_lines = _find_relevant_lines(
        lines,
    )

    if not relevant_lines:
        excerpt, start, end, is_excerpt = _head_excerpt(
            lines,
            max_lines,
        )
        return excerpt, start, end, is_excerpt, redaction

    start, end = _build_excerpt_range(
        relevant_lines,
        len(lines),
        max_lines,
        context_lines,
    )

    excerpt = "\n".join(lines[start - 1 : end])

    return excerpt, start, end, True, redaction


def _find_relevant_lines(
    lines: list[str],
) -> list[int]:
    markers = (
        "class ",
        "interface ",
        "type ",
        "def ",
        "async def ",
        "function ",
        "export function ",
        "export const ",
        "public ",
        "private ",
        "protected ",
        "@app.",
        "@router.",
        "@GetMapping",
        "@PostMapping",
        "@PutMapping",
        "@DeleteMapping",
        "@RequestMapping",
        "app.get(",
        "app.post(",
        "app.put(",
        "app.delete(",
        "router.get(",
        "router.post(",
        "router.put(",
        "router.delete(",
    )

    relevant: list[int] = []

    for number, line in enumerate(
        lines,
        start=1,
    ):
        stripped = line.strip()

        if any(stripped.startswith(marker) or marker in stripped for marker in markers):
            relevant.append(number)

    return relevant


def _build_excerpt_range(
    relevant_lines: list[int],
    total_lines: int,
    max_lines: int,
    context_lines: int,
) -> tuple[int, int]:
    first_relevant = relevant_lines[0]

    start = max(
        1,
        first_relevant - context_lines,
    )

    end = min(
        total_lines,
        start + max_lines - 1,
    )

    if end - start + 1 < max_lines:
        start = max(
            1,
            end - max_lines + 1,
        )

    return start, end


def _head_excerpt(
    lines: list[str],
    max_lines: int,
) -> tuple[str, int, int, bool]:
    end = min(
        len(lines),
        max_lines,
    )

    return ("\n".join(lines[:end]), 1, end, True)
