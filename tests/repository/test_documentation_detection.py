from __future__ import annotations

from pathlib import Path

from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.repository.documentation import detect_documentation
from erboard.repository.scripts import detect_scripts


def test_detect_documentation_root_nested_and_github_files() -> None:
    files = [
        "README.md",
        "HACKING.md",
        "AI_POLICY.md",
        "CONTRIBUTING.md",
        "LICENSE.txt",
        "requirements.txt",
        "docs/a/b.mdx",
        "packages/web/docs/guide.rst",
        ".github/SECURITY.md",
        ".github/workflows/ci.yml",
        "src/app.py",
        "docs/diagram.png",
    ]

    docs = detect_documentation(files)

    assert "README.md" in docs
    assert "HACKING.md" in docs
    assert "AI_POLICY.md" in docs
    assert "CONTRIBUTING.md" in docs
    assert "LICENSE.txt" in docs
    assert "docs/a/b.mdx" in docs
    assert "packages/web/docs/guide.rst" in docs
    assert ".github/SECURITY.md" in docs
    assert "requirements.txt" not in docs
    assert ".github/workflows/ci.yml" not in docs
    assert "src/app.py" not in docs
    assert "docs/diagram.png" not in docs


def test_detect_scripts_and_analyzer_populates_script_files(tmp_path: Path) -> None:
    (tmp_path / "install.sh").write_text("#!/bin/bash\necho install\n", encoding="utf-8")
    (tmp_path / "uninstall.sh").write_text("#!/bin/bash\necho uninstall\n", encoding="utf-8")
    (tmp_path / "install.ps1").write_text("Write-Output 'install'\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "build.bat").write_text("@echo off\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")

    detected = detect_scripts(
        ["install.sh", "uninstall.sh", "install.ps1", "scripts/build.bat", "src/main.py"]
    )
    assert detected == ["install.ps1", "install.sh", "scripts/build.bat", "uninstall.sh"]

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    assert intelligence.script_files == [
        "install.ps1",
        "install.sh",
        "scripts/build.bat",
        "uninstall.sh",
    ]
