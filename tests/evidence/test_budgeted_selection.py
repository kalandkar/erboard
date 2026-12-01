from __future__ import annotations

import logging
from collections import Counter
from pathlib import Path

import pytest

from erboard.evidence.budget import Candidate, EvidenceProfile, plan_selection
from erboard.evidence.models import EvidenceType
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.scoring import score_candidate
from erboard.evidence.selector import EvidenceSelector
from erboard.repository.analyzer import RepositoryAnalyzer


def test_source_not_starved_by_tests_docs_ci(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    for i in range(30):
        (tmp_path / "src" / f"module_{i:02d}.py").write_text(
            f"def fn_{i}():\n    return {i}\n",
            encoding="utf-8",
        )

    (tmp_path / "tests").mkdir()
    for i in range(118):
        (tmp_path / "tests" / f"test_mod_{i:03d}.py").write_text(
            f"def test_fn_{i}():\n    assert True\n",
            encoding="utf-8",
        )

    (tmp_path / "docs").mkdir()
    for i in range(10):
        (tmp_path / "docs" / f"guide_{i:02d}.md").write_text(
            f"# Guide {i}\n",
            encoding="utf-8",
        )

    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    for i in range(4):
        (tmp_path / ".github" / "workflows" / f"ci_{i}.yml").write_text(
            "name: ci\non: [push]\n",
            encoding="utf-8",
        )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    policy = EvidencePolicy(profile=EvidenceProfile.CODE, max_files=16)
    context = EvidenceSelector(tmp_path, policy=policy).select(intelligence)

    counts = Counter(item.evidence_type for item in context.items)
    assert context.total_items == 16
    assert counts[EvidenceType.SOURCE] >= 9
    assert counts[EvidenceType.TEST] <= 3
    assert counts[EvidenceType.DOCUMENTATION] <= 2
    assert counts[EvidenceType.CI] <= 2


def test_round_robin_step2_does_not_starve_supporting_types() -> None:
    candidates: list[Candidate] = []
    for i in range(10):
        candidates.append(
            Candidate(
                path=f"src/mod_{i}.py",
                evidence_type=EvidenceType.SOURCE,
                score=1.0 - i * 0.01,
            )
        )
        candidates.append(
            Candidate(
                path=f"cfg_{i}.yml",
                evidence_type=EvidenceType.CONFIGURATION,
                score=1.0 - i * 0.01,
            )
        )
        candidates.append(
            Candidate(
                path=f"Dockerfile_{i}",
                evidence_type=EvidenceType.INFRASTRUCTURE,
                score=1.0 - i * 0.01,
            )
        )
        candidates.append(
            Candidate(
                path=f"docs/d_{i}.md",
                evidence_type=EvidenceType.DOCUMENTATION,
                score=1.0 - i * 0.01,
            )
        )
        candidates.append(
            Candidate(
                path=f"tests/test_{i}.py", evidence_type=EvidenceType.TEST, score=1.0 - i * 0.01
            )
        )

    planned = plan_selection(
        candidates,
        profile=EvidenceProfile.CODE,
        max_files=12,
        reserve=0,
    )
    assert len(planned) == 12
    counts = Counter(c.evidence_type for c in planned)
    assert counts[EvidenceType.SOURCE] >= 8
    assert counts[EvidenceType.CONFIGURATION] == 1
    assert counts[EvidenceType.INFRASTRUCTURE] == 1
    assert counts[EvidenceType.DOCUMENTATION] == 1
    assert counts[EvidenceType.TEST] == 1


def test_non_source_char_budget_tracked_independently_of_source(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    # 2 large SOURCE files (~600 chars each -> ~1200 chars > 50% of max_context_chars=1500)
    for i in range(2):
        (tmp_path / "src" / f"app_{i}.py").write_text(
            f"def run_{i}():\n    return '" + ("a" * 580) + "'\n",
            encoding="utf-8",
        )
    (tmp_path / "README.md").write_text("# Small Doc\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_huge.py").write_text(
        "def test_big():\n    s = '" + ("b" * 1000) + "'\n",
        encoding="utf-8",
    )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    # CODE profile: NON_SOURCE_CHAR_SHARE = 0.40 -> non_source_cap = 600 chars out of 1500
    policy = EvidencePolicy(
        profile=EvidenceProfile.CODE,
        max_files=10,
        max_context_chars=1500,
    )
    context = EvidenceSelector(tmp_path, policy=policy).select(intelligence)
    paths = {item.path for item in context.items}

    assert "src/app_0.py" in paths
    assert "src/app_1.py" in paths
    assert "README.md" in paths
    # test_huge.py (~1020 chars) exceeds non_source_cap (600), so it must be skipped
    assert "tests/test_huge.py" not in paths
    assert any("Non-source char budget reached" in w for w in context.warnings)


def test_spillover_when_no_ci_or_infra_files(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    for i in range(20):
        (tmp_path / "src" / f"mod_{i:02d}.py").write_text(f"val_{i} = {i}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    for i in range(10):
        (tmp_path / "tests" / f"test_{i:02d}.py").write_text(
            f"def test_{i}():\n    assert True\n", encoding="utf-8"
        )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    policy = EvidencePolicy(profile=EvidenceProfile.CODE, max_files=16)
    context = EvidenceSelector(tmp_path, policy=policy).select(intelligence)

    counts = Counter(item.evidence_type for item in context.items)
    assert context.total_items == 16
    assert counts[EvidenceType.CI] == 0
    assert counts[EvidenceType.INFRASTRUCTURE] == 0
    # Ceiling for TEST on 16 is ceil(0.15 * 16) = 3; remaining 13 slots spill to SOURCE.
    assert counts[EvidenceType.TEST] == 3
    assert counts[EvidenceType.SOURCE] == 13


def test_oversize_file_returns_bounded_excerpt_and_unreadable_does_not_consume_slot(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    # Oversized text file (> max_file_size=200 bytes)
    (tmp_path / "src" / "main.py").write_text(
        "\n".join(f"line_{i} = {i}" for i in range(1, 50)),
        encoding="utf-8",
    )
    # Binary file disguised as .py
    (tmp_path / "src" / "app.py").write_bytes(b"\x00\xff\xfe\xfd" * 20)
    # Valid fallback source files in reserve
    for i in range(5):
        (tmp_path / "src" / f"service_{i}.py").write_text(
            f"def work_{i}():\n    return {i}\n",
            encoding="utf-8",
        )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    policy = EvidencePolicy(
        profile=EvidenceProfile.CODE,
        max_files=4,
        max_file_size=200,
        max_source_lines=5,
        include_dependencies=False,
        include_infrastructure=False,
        include_ci=False,
        include_documentation=False,
        include_tests=False,
        include_configuration=False,
    )
    context = EvidenceSelector(tmp_path, policy=policy).select(intelligence)

    assert context.total_items == 4
    by_path = {item.path: item for item in context.items}
    assert "src/app.py" not in by_path
    assert "src/main.py" in by_path
    assert by_path["src/main.py"].is_excerpt is True
    assert by_path["src/main.py"].line_start == 1
    assert 1 <= (by_path["src/main.py"].line_end or 0) <= 5
    assert any("Unable to load evidence file: src/app.py" in w for w in context.warnings)


def test_disabled_ci_is_dropped_not_reclassified_as_config(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: [push]\n",
        encoding="utf-8",
    )
    (tmp_path / "config.yml").write_text("env: prod\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    policy = EvidencePolicy(
        profile=EvidenceProfile.CODE,
        include_ci=False,
        include_configuration=True,
    )
    context = EvidenceSelector(tmp_path, policy=policy).select(intelligence)

    paths = {item.path for item in context.items}
    assert ".github/workflows/ci.yml" not in paths
    assert "config.yml" in paths


def test_testing_docs_ops_profiles(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    for i in range(6):
        (tmp_path / "src" / f"mod_{i}.py").write_text(f"x = {i}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    for i in range(8):
        (tmp_path / "tests" / f"test_m_{i}.py").write_text(
            "def test_ok():\n    assert True\n", encoding="utf-8"
        )
    (tmp_path / "docs").mkdir()
    for i in range(6):
        (tmp_path / "docs" / f"doc_{i}.md").write_text(f"# Doc {i}\n", encoding="utf-8")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (tmp_path / "install.sh").write_text("#!/bin/bash\necho ok\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    testing_ctx = EvidenceSelector(
        tmp_path,
        policy=EvidencePolicy(profile=EvidenceProfile.TESTING, max_files=10),
    ).select(intelligence)
    testing_counts = Counter(item.evidence_type for item in testing_ctx.items)
    assert testing_counts[EvidenceType.TEST] >= 4
    assert testing_counts[EvidenceType.SOURCE] >= 4

    docs_ctx = EvidenceSelector(
        tmp_path,
        policy=EvidencePolicy(profile=EvidenceProfile.DOCS, max_files=10),
    ).select(intelligence)
    docs_counts = Counter(item.evidence_type for item in docs_ctx.items)
    assert docs_counts[EvidenceType.DOCUMENTATION] >= 4
    assert docs_counts[EvidenceType.SOURCE] >= 3

    ops_ctx = EvidenceSelector(
        tmp_path,
        policy=EvidencePolicy(profile=EvidenceProfile.OPS, max_files=10),
    ).select(intelligence)
    ops_types = {item.evidence_type for item in ops_ctx.items}
    assert EvidenceType.CI in ops_types
    assert EvidenceType.INFRASTRUCTURE in ops_types
    assert EvidenceType.DEPENDENCY in ops_types
    assert EvidenceType.SOURCE in ops_types
    assert any(item.path == "install.sh" for item in ops_ctx.items)


def test_focus_terms_token_boundary_no_substring_collision() -> None:
    log_logging = score_candidate(
        "src/erboard/logging.py", EvidenceType.SOURCE, focus_terms=("log",)
    )
    log_audit = score_candidate(
        "src/erboard/audit_log.py", EvidenceType.SOURCE, focus_terms=("log",)
    )
    log_catalog = score_candidate(
        "src/erboard/catalog.py", EvidenceType.SOURCE, focus_terms=("log",)
    )
    assert log_logging > log_catalog
    assert log_audit > log_catalog

    auth_handler = score_candidate(
        "src/auth_handler.py", EvidenceType.SOURCE, focus_terms=("auth",)
    )
    auth_author = score_candidate("src/author.py", EvidenceType.SOURCE, focus_terms=("auth",))
    assert auth_handler > auth_author

    retry_fmt = score_candidate("src/format_retry.py", EvidenceType.SOURCE, focus_terms=("retry",))
    retry_plural = score_candidate("src/retries.py", EvidenceType.SOURCE, focus_terms=("retry",))
    retry_other = score_candidate("src/other.py", EvidenceType.SOURCE, focus_terms=("retry",))
    assert retry_fmt > retry_other
    assert retry_plural > retry_other

    # Capped at +1.5 even with many matching focus terms
    base = score_candidate("src/a_b_c_d_e.py", EvidenceType.SOURCE, focus_terms=())
    many = score_candidate(
        "src/a_b_c_d_e.py",
        EvidenceType.SOURCE,
        focus_terms=("a", "b", "c", "d", "e"),
    )
    assert pytest.approx(many - base, abs=1e-6) == 1.5


def test_selection_is_deterministic_and_legacy_fallback_works(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "package.json").write_text('{"name": "demo"}', encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def main():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    for i in range(5):
        (tmp_path / "tests" / f"test_{i}.py").write_text(
            "def test_ok():\n    assert True\n", encoding="utf-8"
        )

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    policy = EvidencePolicy(profile=EvidenceProfile.CODE, max_files=4)

    first = EvidenceSelector(tmp_path, policy=policy).select(intelligence)
    second = EvidenceSelector(tmp_path, policy=policy).select(intelligence)
    assert [(i.path, i.evidence_id) for i in first.items] == [
        (i.path, i.evidence_id) for i in second.items
    ]
    assert any(i.evidence_type == EvidenceType.SOURCE for i in first.items)

    monkeypatch.setenv("ERB_EVIDENCE_STRATEGY", "legacy")
    legacy = EvidenceSelector(tmp_path, policy=policy).select(intelligence)
    # In legacy mode with max_files=4, DEPENDENCY (1) + TEST (3) fill all 4 slots before SOURCE.
    assert legacy.items[0].path == "package.json"
    assert all(i.evidence_type != EvidenceType.SOURCE for i in legacy.items)


def test_debug_telemetry_emits_to_stderr_and_logs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    intelligence = RepositoryAnalyzer(tmp_path).analyze()

    with caplog.at_level(logging.DEBUG, logger="erboard.evidence.selector"):
        EvidenceSelector(
            tmp_path,
            policy=EvidencePolicy(profile=EvidenceProfile.CODE, max_files=4),
            agent_name="reliability",
            debug=True,
        ).select(intelligence)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[debug] evidence(reliability): profile=code total=1 source=1 (100%)" in captured.err
    assert any(
        getattr(rec, "erb_event", None) == "evidence_selection_summary" for rec in caplog.records
    )
