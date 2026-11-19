from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.dependency_security.agent import DependencySecurityAgent
from erboard.context.builder import ReviewContextBuilder
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.repository.dependencies import detect_dependency_manifests


def test_repo_with_pyproject_and_uv_lock(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    (tmp_path / "uv.lock").write_text("version = 1\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    assert "pyproject.toml" in intelligence.dependency_manifests
    assert "uv.lock" in intelligence.dependency_manifests
    assert "uv" in intelligence.package_managers


def test_repo_with_pyproject_only_has_no_lockfile(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    assert intelligence.dependency_manifests == ["pyproject.toml"]
    assert "uv.lock" not in intelligence.dependency_manifests
    assert "uv" not in intelligence.package_managers


@pytest.mark.parametrize(
    ("lockfile", "expected_manager"),
    [
        ("uv.lock", "uv"),
        ("Cargo.lock", "Cargo"),
        ("go.sum", "Go Modules"),
        ("Gemfile.lock", "Bundler"),
        ("composer.lock", "Composer"),
        ("bun.lock", "bun"),
        ("bun.lockb", "bun"),
    ],
)
def test_newly_supported_lockfiles_detected(
    lockfile: str,
    expected_manager: str,
) -> None:
    manifests, package_managers = detect_dependency_manifests([f"dir/{lockfile}"])
    assert manifests == [f"dir/{lockfile}"]
    assert expected_manager in package_managers


def test_lockfile_reaches_dependency_security_agent_evidence(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (tmp_path / "uv.lock").write_text("version = 1\nrevision = 2\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    agent = DependencySecurityAgent()

    context = ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="test instructions",
        intelligence=intelligence,
    )

    # Confirm uv.lock is included in the formatted evidence seen by the LLM
    assert "uv.lock" in context.evidence
    assert "Dependency manifest used to identify" in context.evidence
