from pathlib import Path

from erboard.repository.analyzer import RepositoryAnalyzer


def test_analyzer_builds_repository_intelligence(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()

    (tmp_path / "src" / "main.py").write_text(
        "print('hello')\n",
        encoding="utf-8",
    )

    (tmp_path / "tests" / "test_main.py").write_text(
        "def test_example():\n    assert True\n",
        encoding="utf-8",
    )

    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'example'\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    assert intelligence.repository_name == tmp_path.name
    assert "src/main.py" in intelligence.files
    assert "Python" in intelligence.languages
    assert "pyproject.toml" in intelligence.dependency_manifests
    assert intelligence.characteristics["has_tests"] is True
    assert intelligence.application_context is not None
    assert isinstance(intelligence.application_context.types, list)


def test_analyzer_excludes_evaluation_fixtures_and_results(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('app')\n", encoding="utf-8")
    (tmp_path / "evals" / "fixtures" / "planted-issues").mkdir(parents=True)
    (tmp_path / "evals" / "fixtures" / "planted-issues" / "vuln.py").write_text(
        "import pickle\n", encoding="utf-8"
    )
    (tmp_path / "evals" / "results").mkdir(parents=True)
    (tmp_path / "evals" / "results" / "run_1.json").write_text("{}", encoding="utf-8")
    (tmp_path / "evals" / "run.py").write_text("print('eval')\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    assert "src/app.py" in intelligence.files
    assert "evals/run.py" in intelligence.files
    assert not any(f.startswith("evals/fixtures/") for f in intelligence.files)
    assert not any(f.startswith("evals/results/") for f in intelligence.files)
