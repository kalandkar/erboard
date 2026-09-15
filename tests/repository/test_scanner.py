from pathlib import Path

from erb.repository.scanner import RepositoryScanner


def test_scanner_finds_files(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hello')")

    scanner = RepositoryScanner(tmp_path)

    files = scanner.relative_files()

    assert "src/main.py" in files


def test_scanner_ignores_git_directory(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("git")

    (tmp_path / "README.md").write_text("# Test")

    scanner = RepositoryScanner(tmp_path)

    files = scanner.relative_files()

    assert ".git/config" not in files
    assert "README.md" in files
