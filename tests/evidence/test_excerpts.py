from pathlib import Path

from erboard.evidence.excerpts import (
    extract_relevant_excerpt,
)


def test_small_file_is_returned_in_full(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.py"

    path.write_text(
        "line 1\nline 2\nline 3\n",
        encoding="utf-8",
    )

    content, start, end, is_excerpt = extract_relevant_excerpt(
        path,
        max_lines=10,
    )

    assert content == "line 1\nline 2\nline 3"
    assert start == 1
    assert end == 3


def test_large_file_selects_structural_excerpt(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.py"

    lines = [f"line {number}" for number in range(1, 201)]

    lines[99] = "def important_function():"

    path.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )

    content, start, end, is_excerpt = extract_relevant_excerpt(
        path,
        max_lines=30,
        context_lines=3,
    )

    assert "def important_function():" in content
    assert start == 97
    assert end == 126


def test_large_file_without_markers_uses_head(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.txt"

    lines = [f"line {number}" for number in range(1, 201)]

    path.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )

    content, start, end, is_excerpt = extract_relevant_excerpt(
        path,
        max_lines=20,
    )

    assert start == 1
    assert end == 20
    assert "line 20" in content
    assert "line 21" not in content
