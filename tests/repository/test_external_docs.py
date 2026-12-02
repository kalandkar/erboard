from __future__ import annotations

from pathlib import Path

from erboard.repository.external_docs import detect_external_docs


def test_detects_pyproject_documentation_and_collapses_subpages(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "erboard"\n\n[project.urls]\n'
        'Homepage = "https://erboard.pages.dev"\n'
        'Documentation = "https://erboard.pages.dev/docs/"\n'
        'Repository = "https://github.com/kalandkar/erboard"\n',
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(
        "# ERBoard\n\n"
        "See [Quick Start](https://erboard.pages.dev/docs/quick-start/) and "
        "[Install](https://erboard.pages.dev/docs/installation/).\n",
        encoding="utf-8",
    )

    urls = detect_external_docs(
        tmp_path,
        ["pyproject.toml", "README.md"],
        repository_name="erboard",
    )

    assert urls == ["https://erboard.pages.dev/docs/"]


def test_detects_package_json_and_cargo_toml_docs(tmp_path: Path) -> None:
    node_repo = tmp_path / "node-repo"
    node_repo.mkdir()
    (node_repo / "package.json").write_text(
        '{"name": "my-widget", "homepage": "https://org.github.io/repo/"}',
        encoding="utf-8",
    )
    assert detect_external_docs(node_repo, ["package.json"]) == ["https://org.github.io/repo/"]

    github_only_repo = tmp_path / "gh-only"
    github_only_repo.mkdir()
    (github_only_repo / "package.json").write_text(
        '{"name": "gh-only", "homepage": "https://github.com/org/repo"}',
        encoding="utf-8",
    )
    assert detect_external_docs(github_only_repo, ["package.json"]) == []

    rust_repo = tmp_path / "rust-repo"
    rust_repo.mkdir()
    (rust_repo / "Cargo.toml").write_text(
        '[package]\nname = "fastcrate"\n'
        'documentation = "https://docs.fastcrate.dev/docs/"\n'
        'homepage = "https://github.com/org/fastcrate"\n',
        encoding="utf-8",
    )
    assert detect_external_docs(rust_repo, ["Cargo.toml"]) == ["https://docs.fastcrate.dev/docs/"]


def test_ignores_third_party_dependency_docs_in_readme(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text(
        "# Sample Service\n\n"
        "![build](https://img.shields.io/badge/build-passing-green)\n\n"
        "## Tooling\n\n"
        "- Package manager: [uv docs](https://docs.astral.sh/uv/)\n"
        "- Linter: [Ruff](https://docs.astral.sh/ruff/)\n"
        "- Local LLM: [Ollama](https://ollama.ai/)\n"
        "- Source: [GitHub](https://github.com/org/sample-service)\n",
        encoding="utf-8",
    )

    urls = detect_external_docs(
        tmp_path,
        ["README.md"],
        repository_name="sample-service",
    )

    assert urls == []


def test_detects_docs_readme_redirect_banner(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "README.md").write_text(
        "# Internals\n\n"
        "> [!NOTE]\n"
        "> Looking for end-user guides? See [MyTool Docs](https://mytool.dev/docs/).\n",
        encoding="utf-8",
    )

    urls = detect_external_docs(
        tmp_path,
        ["docs/README.md"],
        repository_name="mytool",
    )

    assert urls == ["https://mytool.dev/docs/"]


def test_handles_malformed_manifests_gracefully(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project\nbroken = toml", encoding="utf-8")
    (tmp_path / "package.json").write_text("{not valid json", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("[package\ninvalid", encoding="utf-8")

    urls = detect_external_docs(
        tmp_path,
        ["pyproject.toml", "package.json", "Cargo.toml"],
        repository_name="broken-repo",
    )

    assert urls == []
