from pathlib import Path

DEFAULT_MAX_LINES = 120
DEFAULT_CONTEXT_LINES = 8


def extract_relevant_excerpt(
    path: Path,
    *,
    max_lines: int = DEFAULT_MAX_LINES,
    context_lines: int = DEFAULT_CONTEXT_LINES,
) -> tuple[str, int, int, bool]:
    """Extract a deterministic representative excerpt from a text file."""

    content = path.read_text(
        encoding="utf-8",
    )

    lines = content.splitlines()

    if not lines:
        return "", 1, 1, False

    if len(lines) <= max_lines:
        return "\n".join(lines), 1, len(lines), False

    relevant_lines = _find_relevant_lines(
        lines,
    )

    if not relevant_lines:
        return _head_excerpt(
            lines,
            max_lines,
        )

    start, end = _build_excerpt_range(
        relevant_lines,
        len(lines),
        max_lines,
        context_lines,
    )

    excerpt = "\n".join(lines[start - 1 : end])

    return excerpt, start, end, True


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
