from __future__ import annotations

from erboard.context.manifest import (
    MAX_MANIFEST_CHARS,
    MAX_TIER1_CHARS,
    build_repository_manifest,
)
from erboard.repository.intelligence import RepositoryIntelligence


def test_manifest_is_agent_invariant_and_deterministic() -> None:
    intelligence = RepositoryIntelligence(
        repository_path="/tmp/sample",
        repository_name="sample",
        files=[
            "src/app/main.py",
            "src/app/service.py",
            "tests/test_main.py",
            "README.md",
            "pyproject.toml",
        ],
        documentation_files=["README.md"],
        dependency_manifests=["pyproject.toml"],
        test_files=["tests/test_main.py"],
    )

    first = build_repository_manifest(intelligence)
    second = build_repository_manifest(intelligence)

    assert first == second
    assert "Total repository files: 5" in first
    assert "agent" not in first.lower()
    assert "selected" not in first.lower()


def test_manifest_lists_root_docs_ci_scripts_and_manifests() -> None:
    intelligence = RepositoryIntelligence(
        repository_path="/tmp/erboard",
        repository_name="erboard",
        files=[
            "AI_POLICY.md",
            "CONTRIBUTING.md",
            "HACKING.md",
            "README.md",
            "install.ps1",
            "install.sh",
            "pyproject.toml",
            ".github/workflows/tests.yml",
            "src/erboard/cli.py",
            "tests/test_cli.py",
        ],
        documentation_files=["AI_POLICY.md", "CONTRIBUTING.md", "HACKING.md", "README.md"],
        ci_files=[".github/workflows/tests.yml"],
        script_files=["install.ps1", "install.sh"],
        dependency_manifests=["pyproject.toml"],
        test_files=["tests/test_cli.py"],
    )

    manifest = build_repository_manifest(intelligence)

    for expected in (
        "HACKING.md",
        "AI_POLICY.md",
        "install.sh",
        "install.ps1",
        ".github/workflows/tests.yml",
        "pyproject.toml",
        "src/erboard/",
        "tests/",
    ):
        assert expected in manifest


def test_manifest_respects_max_chars_without_midline_truncation() -> None:
    files: list[str] = ["README.md", "pyproject.toml"]
    for d in range(150):
        for f in range(4):
            files.append(f"packages/module_{d:03d}/sub/file_name_very_long_{f:02d}.py")

    intelligence = RepositoryIntelligence(
        repository_path="/tmp/monorepo",
        repository_name="monorepo",
        files=files,
        documentation_files=["README.md"],
        dependency_manifests=["pyproject.toml"],
    )

    manifest = build_repository_manifest(intelligence)

    assert len(manifest) <= MAX_MANIFEST_CHARS
    assert "Total repository files: 602" in manifest
    assert "... (+" in manifest

    lines = manifest.splitlines()
    assert lines[-1].strip().startswith("... (+")
    assert lines[-1].strip().endswith("files)")
    # Every directory line emitted before the footer must be complete (either '): ...' or 'files)')
    dir_section_started = False
    for line in lines[:-1]:
        if line == "Other repository directories:":
            dir_section_started = True
            continue
        if dir_section_started and line.strip():
            assert line.startswith("  ")
            assert ("/" in line) and ("): " in line or line.endswith(" files)"))


def test_manifest_tier1_cap_does_not_starve_tier2() -> None:
    docs = [f"docs/guides/section_{i:03d}/detailed_guide_{i:03d}.md" for i in range(200)]
    src_files = [f"src/core/module_{i:02d}.py" for i in range(20)]

    intelligence = RepositoryIntelligence(
        repository_path="/tmp/docs-heavy",
        repository_name="docs-heavy",
        files=[*docs, *src_files],
        documentation_files=docs,
    )

    manifest = build_repository_manifest(intelligence)

    assert len(manifest) <= MAX_MANIFEST_CHARS
    tier1_part, tier2_part = manifest.split("Other repository directories:", maxsplit=1)
    tier1_header = "Key documentation, CI, infrastructure, scripts, and manifests:"
    tier1_block = tier1_header + tier1_part.split(tier1_header, maxsplit=1)[1].rstrip("\n")
    assert len(tier1_block) <= MAX_TIER1_CHARS
    assert "more key files)" in tier1_block
    assert "src/core/" in tier2_part
