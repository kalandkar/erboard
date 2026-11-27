from __future__ import annotations

import subprocess
from pathlib import Path

from erboard.repository.ignore import IgnoreMatcher, filter_gitignored
from erboard.repository.scanner import RepositoryScanner


def test_ignore_matcher_pure_python_rules(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(
        "\n".join(
            [
                "# Ignore logs and env files",
                "*.log",
                "build/",
                "/root_only.txt",
                "nested/**/temp.txt",
                ".env.*",
                "!.env.example",
                "config.json",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (tmp_path / ".erboardignore").write_text(
        "\n".join(
            [
                "local_notes.md",
                "!important.log",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    matcher = IgnoreMatcher(tmp_path)

    # Ignored by .gitignore
    assert matcher.is_ignored(Path("debug.log")) is True
    assert matcher.is_ignored(Path("src/app.log")) is True
    assert matcher.is_ignored(Path("build/out.js")) is True
    assert matcher.is_ignored(Path("src/build/out.js")) is True
    assert matcher.is_ignored(Path("root_only.txt")) is True
    assert matcher.is_ignored(Path("sub/root_only.txt")) is False
    assert matcher.is_ignored(Path("nested/a/b/temp.txt")) is True
    assert matcher.is_ignored(Path(".env.local")) is True
    assert matcher.is_ignored(Path("config.json")) is True

    # Negation preserved
    assert matcher.is_ignored(Path(".env.example")) is False

    # .erboardignore additions and overrides
    assert matcher.is_ignored(Path("local_notes.md")) is True
    assert matcher.is_ignored(Path("important.log")) is False
    assert matcher.is_ignored(Path("src/main.py")) is False


def test_ignore_matcher_real_git_repo_and_erboardignore(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / ".gitignore").write_text(
        "config.json\n*.log\n.env.*\n!.env.example\nscratch/\n",
        encoding="utf-8",
    )
    (tmp_path / ".erboardignore").write_text("private_notes.txt\n", encoding="utf-8")

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / "config.json").write_text('{"api_key": "secret"}\n', encoding="utf-8")
    (tmp_path / "app.log").write_text("log\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("API_KEY=sample\n", encoding="utf-8")
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch" / "dump.txt").write_text("scratch\n", encoding="utf-8")
    (tmp_path / "private_notes.txt").write_text("private\n", encoding="utf-8")

    batched = filter_gitignored(
        tmp_path,
        ["src/app.py", "config.json", "app.log", ".env.example", "scratch/dump.txt"],
    )
    assert batched is not None
    assert "config.json" in batched
    assert "app.log" in batched
    assert "scratch/dump.txt" in batched
    assert ".env.example" not in batched
    assert "src/app.py" not in batched

    files = RepositoryScanner(tmp_path).relative_files()
    assert "src/app.py" in files
    assert ".env.example" in files
    assert "config.json" not in files
    assert "app.log" not in files
    assert "scratch/dump.txt" not in files
    assert "private_notes.txt" not in files


def test_ignore_matcher_is_ignored_honors_nested_gitignore_in_git_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    (subdir / ".gitignore").write_text("local_secret.json\n*.tmp\n", encoding="utf-8")
    (subdir / "local_secret.json").write_text('{"token": "secret"}\n', encoding="utf-8")
    (subdir / "notes.tmp").write_text("temp\n", encoding="utf-8")
    (subdir / "keep.py").write_text("print('keep')\n", encoding="utf-8")

    matcher = IgnoreMatcher(tmp_path)

    assert matcher.is_ignored(Path("subdir/local_secret.json")) is True
    assert matcher.is_ignored(Path("subdir/notes.tmp")) is True
    assert matcher.is_ignored(Path("subdir/keep.py")) is False
