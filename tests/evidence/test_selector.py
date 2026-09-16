from pathlib import Path

from erb.evidence.models import EvidenceType
from erb.evidence.selector import EvidenceSelector
from erb.repository.analyzer import RepositoryAnalyzer


def test_evidence_selector_prioritizes_dependency_files(
    tmp_path: Path,
) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"express": "^5.0.0"}}',
        encoding="utf-8",
    )

    (tmp_path / "src").mkdir()

    (tmp_path / "src" / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    context = EvidenceSelector(
        tmp_path,
    ).select(
        intelligence,
    )

    assert context.total_items == 2
    assert context.items[0].path == "package.json"
    assert context.items[0].evidence_type == EvidenceType.DEPENDENCY


def test_evidence_selector_reads_file_content(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text(
        "# Example Repository\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    context = EvidenceSelector(
        tmp_path,
    ).select(
        intelligence,
    )

    item = next(item for item in context.items if item.path == "README.md")

    assert item.content == "# Example Repository\n"


def test_evidence_selector_respects_max_files(
    tmp_path: Path,
) -> None:
    for index in range(10):
        (tmp_path / f"file_{index}.py").write_text(
            f"print({index})",
            encoding="utf-8",
        )

    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    context = EvidenceSelector(
        tmp_path,
        max_files=3,
    ).select(
        intelligence,
    )

    assert context.total_items == 3


def test_large_file_is_not_loaded(
    tmp_path: Path,
) -> None:
    (tmp_path / "large.py").write_text(
        "x" * 100,
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    context = EvidenceSelector(
        tmp_path,
        max_file_size=10,
    ).select(
        intelligence,
    )

    assert context.total_items == 1
    assert context.items[0].content is None
    assert "size limit" in context.items[0].reason
