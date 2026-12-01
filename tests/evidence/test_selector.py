from pathlib import Path

from erboard.evidence.models import EvidenceType
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.selector import EvidenceSelector
from erboard.evidence.source_roles import SourceRole
from erboard.repository.analyzer import RepositoryAnalyzer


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
    by_path = {item.path: item for item in context.items}
    assert by_path["package.json"].evidence_type == EvidenceType.DEPENDENCY
    assert by_path["src/server.ts"].evidence_type == EvidenceType.SOURCE
    assert context.items[0].path == "src/server.ts"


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


def test_large_file_returns_bounded_excerpt(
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
    assert context.items[0].content == "x" * 10
    assert context.items[0].is_excerpt is True
    assert context.items[0].line_start == 1
    assert context.items[0].line_end == 1


def test_selector_prioritizes_representative_source_roles(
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

    (tmp_path / "src" / "routes").mkdir()
    (tmp_path / "src" / "routes" / "users.ts").write_text(
        "export const users = {};",
        encoding="utf-8",
    )

    (tmp_path / "src" / "services").mkdir()
    (tmp_path / "src" / "services" / "user.ts").write_text(
        "export const userService = {};",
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

    paths = {item.path for item in context.items}

    assert "package.json" in paths
    assert "src/server.ts" in paths
    assert "src/routes/users.ts" in paths
    assert "src/services/user.ts" in paths

    source_items = [item for item in context.items if item.evidence_type == EvidenceType.SOURCE]

    assert source_items


def test_selector_respects_source_role_policy(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    (tmp_path / "src" / "routes").mkdir()
    (tmp_path / "src" / "routes" / "users.ts").write_text(
        "export const users = {};",
        encoding="utf-8",
    )

    (tmp_path / "src" / "services").mkdir()
    (tmp_path / "src" / "services" / "user.ts").write_text(
        "export const userService = {};",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    policy = EvidencePolicy(
        source_roles=[
            SourceRole.API,
        ],
        include_dependencies=False,
        include_infrastructure=False,
        include_ci=False,
        include_documentation=False,
        include_tests=False,
        include_configuration=False,
    )

    context = EvidenceSelector(
        tmp_path,
        policy=policy,
    ).select(
        intelligence,
    )

    paths = {item.path for item in context.items}

    assert "src/routes/users.ts" in paths
    assert "src/server.ts" not in paths
    assert "src/services/user.ts" not in paths


def test_selector_adds_line_ranges_to_source_evidence(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()

    lines = [f"line {number}" for number in range(1, 201)]

    lines[99] = "def important_function():"

    (tmp_path / "src" / "server.py").write_text(
        "\n".join(lines),
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    policy = EvidencePolicy(
        source_roles=[
            SourceRole.ENTRYPOINT,
        ],
        include_dependencies=False,
        include_infrastructure=False,
        include_ci=False,
        include_documentation=False,
        include_tests=False,
        include_configuration=False,
        max_source_lines=30,
        source_context_lines=3,
    )

    context = EvidenceSelector(
        tmp_path,
        policy=policy,
    ).select(
        intelligence,
    )

    assert len(context.items) == 1

    item = context.items[0]

    assert item.path == "src/server.py"
    assert item.line_start == 97
    assert item.line_end == 126
    assert "def important_function():" in (item.content or "")


def test_selector_assigns_stable_evidence_ids(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Example\n", encoding="utf-8")
    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    first = EvidenceSelector(tmp_path).select(intelligence)
    second = EvidenceSelector(tmp_path).select(intelligence)

    assert first.items[0].evidence_id == second.items[0].evidence_id
    assert first.items[0].evidence_id.startswith("ev-")


def test_evidence_selector_redacts_inline_secrets_and_preserves_lines(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    lines = [
        "def connect():",
        '    api_key = "AIzaSyD-9xYzAbCdEfGhIjKlMnOpQrStUvWxYz12345"',
        '    db_url = "postgres://user:RealP@ss123@host/db"',
        "    return api_key, db_url",
    ]
    (tmp_path / "src" / "app.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (tmp_path / "settings.yml").write_text('db_password: "ProdPassword!99"\n', encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    selector = EvidenceSelector(tmp_path)
    context = selector.select(intelligence)

    py_item = next(item for item in context.items if item.path == "src/app.py")
    yml_item = next(item for item in context.items if item.path == "settings.yml")

    assert "AIzaSyD" not in (py_item.content or "")
    assert "RealP@ss123" not in (py_item.content or "")
    assert "<REDACTED_SECRET:google_api_key>" in (py_item.content or "")
    assert "<REDACTED_SECRET:uri_password>" in (py_item.content or "")
    assert py_item.line_start == 1
    assert py_item.line_end == 4

    assert "ProdPassword!99" not in (yml_item.content or "")
    assert "<REDACTED_SECRET:password>" in (yml_item.content or "")
    assert selector.redacted_files["src/app.py"] == 2
    assert selector.redacted_files["settings.yml"] == 1
