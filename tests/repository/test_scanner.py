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


def test_scanner_excludes_default_evaluation_fixtures(tmp_path: Path) -> None:
    (tmp_path / "evals" / "fixtures" / "planted-issues").mkdir(parents=True)
    (tmp_path / "evals" / "fixtures" / "planted-issues" / "api.py").write_text("insecure = True")
    (tmp_path / "evals" / "fixtures" / "clean-controls").mkdir(parents=True)
    (tmp_path / "evals" / "fixtures" / "clean-controls" / "app.py").write_text("clean = True")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('main')")

    scanner = RepositoryScanner(tmp_path)
    files = scanner.relative_files()

    assert not any(path.startswith("evals/fixtures/") for path in files)
    assert "src/main.py" in files


def test_scanner_excludes_evaluation_results(tmp_path: Path) -> None:
    (tmp_path / "evals" / "results").mkdir(parents=True)
    (tmp_path / "evals" / "results" / "report.json").write_text("{}")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("pass")

    scanner = RepositoryScanner(tmp_path)
    files = scanner.relative_files()

    assert not any(path.startswith("evals/results/") for path in files)
    assert "src/app.py" in files


def test_scanner_retains_evaluation_infrastructure(tmp_path: Path) -> None:
    (tmp_path / "evals").mkdir(parents=True)
    (tmp_path / "evals" / "run.py").write_text("# run")
    (tmp_path / "evals" / "score.py").write_text("# score")
    (tmp_path / "evals" / "BASELINE.md").write_text("# Baseline")
    (tmp_path / "evals" / "expected").mkdir(parents=True)
    (tmp_path / "evals" / "expected" / "planted-issues.json").write_text("{}")

    scanner = RepositoryScanner(tmp_path)
    files = scanner.relative_files()

    assert "evals/run.py" in files
    assert "evals/score.py" in files
    assert "evals/BASELINE.md" in files
    assert "evals/expected/planted-issues.json" in files


def test_scanner_retains_similar_directory_names(tmp_path: Path) -> None:
    (tmp_path / "evals" / "fixtures-extra").mkdir(parents=True)
    (tmp_path / "evals" / "fixtures-extra" / "example.py").write_text("# extra")
    (tmp_path / "evals" / "results-extra").mkdir(parents=True)
    (tmp_path / "evals" / "results-extra" / "example.json").write_text("{}")
    (tmp_path / "docs" / "fixtures").mkdir(parents=True)
    (tmp_path / "docs" / "fixtures" / "sample.md").write_text("# Sample")

    scanner = RepositoryScanner(tmp_path)
    files = scanner.relative_files()

    assert "evals/fixtures-extra/example.py" in files
    assert "evals/results-extra/example.json" in files
    assert "docs/fixtures/sample.md" in files


def test_scanner_excludes_deeply_nested_fixture_paths(tmp_path: Path) -> None:
    nested = tmp_path / "evals" / "fixtures" / "planted-issues" / "src" / "service"
    nested.mkdir(parents=True)
    (nested / "api.py").write_text("def run(): pass")

    scanner = RepositoryScanner(tmp_path)
    files = scanner.relative_files()

    assert "evals/fixtures/planted-issues/src/service/api.py" not in files
    assert not any(path.startswith("evals/fixtures/") for path in files)


def test_scanner_supports_custom_path_patterns(tmp_path: Path) -> None:
    (tmp_path / "docs" / "generated").mkdir(parents=True)
    (tmp_path / "docs" / "generated" / "api.md").write_text("# Auto API")
    (tmp_path / "docs" / "generated-extra").mkdir(parents=True)
    (tmp_path / "docs" / "generated-extra" / "info.md").write_text("# Info")
    (tmp_path / "docs" / "README.md").write_text("# Docs")

    scanner = RepositoryScanner(
        tmp_path,
        ignored_path_patterns={"docs/generated/**"},
    )
    files = scanner.relative_files()

    assert "docs/generated/api.md" not in files
    assert "docs/generated-extra/info.md" in files
    assert "docs/README.md" in files


def test_scanner_ignores_standard_directories(tmp_path: Path) -> None:
    for ignored_dir in ["node_modules", ".venv", ".git", "build", "dist"]:
        dir_path = tmp_path / ignored_dir
        dir_path.mkdir(parents=True)
        (dir_path / "file.txt").write_text("ignored")

    (tmp_path / "src" / "nested" / ".venv").mkdir(parents=True)
    (tmp_path / "src" / "nested" / ".venv" / "lib.py").write_text("ignored")

    (tmp_path / "src" / "valid.py").write_text("print(1)")

    scanner = RepositoryScanner(tmp_path)
    files = scanner.relative_files()

    assert "src/valid.py" in files
    for ignored_dir in ["node_modules", ".venv", ".git", "build", "dist"]:
        assert not any(path.startswith(f"{ignored_dir}/") for path in files)
    assert not any(".venv" in path.split("/") for path in files)


def test_scanner_respects_explicit_configuration(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("git config")
    (tmp_path / "evals" / "fixtures").mkdir(parents=True)
    (tmp_path / "evals" / "fixtures" / "test.py").write_text("test")
    (tmp_path / "custom_ignored").mkdir()
    (tmp_path / "custom_ignored" / "skip.py").write_text("skip")

    scanner_no_ignore = RepositoryScanner(
        tmp_path,
        ignored_directories=set(),
        ignored_path_patterns=set(),
    )
    files_no_ignore = scanner_no_ignore.relative_files()
    assert ".git/config" in files_no_ignore
    assert "evals/fixtures/test.py" in files_no_ignore

    scanner_custom = RepositoryScanner(
        tmp_path,
        ignored_directories={"custom_ignored"},
        ignored_path_patterns={"evals/fixtures/**"},
    )
    files_custom = scanner_custom.relative_files()
    assert ".git/config" in files_custom
    assert "custom_ignored/skip.py" not in files_custom
    assert "evals/fixtures/test.py" not in files_custom
