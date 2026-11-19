from erboard.evidence.formatter import EvidenceFormatter
from erboard.evidence.models import (
    EvidenceContext,
    EvidenceItem,
    EvidenceType,
)


def test_formatter_includes_repository_metadata() -> None:
    context = EvidenceContext(
        repository_name="example",
        repository_path="/tmp/example",
        items=[],
        total_items=0,
        total_characters=0,
    )

    result = EvidenceFormatter().format(
        context,
    )

    assert "## Repository" in result
    assert "Name: example" in result
    assert "Evidence items: 0" in result


def test_formatter_includes_evidence_content() -> None:
    context = EvidenceContext(
        repository_name="example",
        repository_path="/tmp/example",
        items=[
            EvidenceItem(
                evidence_id="ev-7c9d2f4a8b31e612",
                path="package.json",
                evidence_type=EvidenceType.DEPENDENCY,
                content='{"dependencies": {}}',
                relevance=1.0,
                reason="Dependency manifest.",
            )
        ],
        total_items=1,
        total_characters=22,
    )

    result = EvidenceFormatter().format(
        context,
    )

    assert "Path: package.json" in result
    assert "Type: dependency" in result
    assert "Dependency manifest." in result
    assert '{"dependencies": {}}' in result


def test_formatter_marks_omitted_content() -> None:
    context = EvidenceContext(
        repository_name="example",
        repository_path="/tmp/example",
        items=[
            EvidenceItem(
                evidence_id="ev-7c9d2f4a8b31e612",
                path="large.py",
                evidence_type=EvidenceType.SOURCE,
                content=None,
                relevance=0.5,
                reason="File exceeds size limit.",
            )
        ],
        total_items=1,
        total_characters=0,
    )

    result = EvidenceFormatter().format(
        context,
    )

    assert "Content: [omitted]" in result


def test_formatter_marks_excerpts() -> None:
    context = EvidenceContext(
        repository_name="example",
        repository_path="/tmp/example",
        items=[
            EvidenceItem(
                evidence_id="ev-7c9d2f4a8b31e612",
                path="src/server.py",
                evidence_type=EvidenceType.SOURCE,
                content="def main():\n    pass",
                line_start=40,
                line_end=41,
                is_excerpt=True,
                relevance=0.8,
                reason="Representative source excerpt.",
            )
        ],
        total_items=1,
        total_characters=20,
    )

    formatted = EvidenceFormatter().format(
        context,
    )

    assert "Lines: 40-41" in formatted
    assert ("Scope: representative excerpt; the complete file was not provided.") in formatted


def test_formatter_includes_evidence_id() -> None:
    context = EvidenceContext(
        repository_name="example",
        repository_path="/tmp/example",
        items=[
            EvidenceItem(
                evidence_id="ev-7c9d2f4a8b31e612",
                path="src/server.py",
                evidence_type=EvidenceType.SOURCE,
                content="pass",
                relevance=0.8,
                reason="Representative source excerpt.",
            )
        ],
    )

    formatted = EvidenceFormatter().format(context)

    assert "Evidence ID: ev-7c9d2f4a8b31e612" in formatted
