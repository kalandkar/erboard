from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

from erboard.repository.git import GitContributorResolver, collect_repository_contributors

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "erboard"


def _is_true_constant(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _get_str_constant(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_subprocess_run_or_popen(func: ast.expr) -> bool:
    if isinstance(func, ast.Attribute):
        return (
            isinstance(func.value, ast.Name)
            and func.value.id == "subprocess"
            and func.attr in {"run", "Popen"}
        )
    return False


def test_all_text_subprocess_calls_specify_utf8_encoding() -> None:
    """Guardrail: every text-mode subprocess.run/Popen call under src/erboard must set UTF-8."""
    violations: list[str] = []

    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not _is_subprocess_run_or_popen(node.func):
                continue

            kw = {k.arg: k.value for k in node.keywords if k.arg is not None}
            is_text_mode = _is_true_constant(kw.get("text")) or _is_true_constant(
                kw.get("universal_newlines")
            )
            if not is_text_mode:
                continue

            encoding_val = _get_str_constant(kw.get("encoding"))
            errors_val = _get_str_constant(kw.get("errors"))
            if encoding_val not in {"utf-8", "utf8"} or errors_val not in {"replace", "ignore"}:
                rel = py_file.relative_to(SRC_ROOT.parent.parent)
                violations.append(
                    f"{rel}:{node.lineno} (encoding={encoding_val!r}, errors={errors_val!r})"
                )

    assert not violations, (
        "Text-mode subprocess calls missing explicit UTF-8 encoding/error handling:\n"
        + "\n".join(violations)
    )


def test_git_blame_handles_utf8_0x8f_bytes_without_crash(tmp_path: Path) -> None:
    """Verify git blame and contributor collection handle UTF-8 sequences containing 0x8f."""
    repo = tmp_path / "utf8-repo"
    repo.mkdir()

    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)

    # \u200f (Right-to-Left Mark) encodes in UTF-8 as b"\xe2\x80\x8f", which contains 0x8f
    # (undefined in Windows cp1252). Include it in both file contents and author metadata.
    rlm = "\u200f"
    assert b"\x8f" in rlm.encode("utf-8")

    target_file = repo / "utf8_file.py"
    target_file.write_text(
        f'MSG = "hello {rlm} 世界 🚀"\nVALUE = 42\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "utf8_file.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            f"user.name=José García {rlm}",
            "-c",
            "user.email=jose@example.com",
            "commit",
            "-m",
            f"Add UTF-8 content {rlm}",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    contributors = collect_repository_contributors(repo)
    assert len(contributors) == 1
    assert "José García" in contributors[0]["name"]

    resolver = GitContributorResolver(repo)
    blamed = resolver.resolve_for_location("utf8_file.py", line_start=1, line_end=2)
    assert len(blamed) == 1
    assert "José García" in blamed[0]["name"]
    assert blamed[0]["lines_owned"] == 2
    assert blamed[0]["ownership_percentage"] == 100.0


def test_git_subprocess_passes_utf8_and_handles_none_stdout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify git subprocesses pass encoding='utf-8', errors='replace' and survive stdout=None."""
    repo = tmp_path / "mocked-git-repo"
    (repo / ".git").mkdir(parents=True)

    recorded_kwargs: list[dict[str, object]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded_kwargs.append(dict(kwargs))
        # Simulate Windows _readerthread failure where returncode == 0 but stdout is None
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=None, stderr=None)  # type: ignore[arg-type]

    monkeypatch.setattr("erboard.repository.git.subprocess.run", _fake_run)

    assert collect_repository_contributors(repo) == []

    resolver = GitContributorResolver(repo)
    assert resolver._parse_porcelain_blame(None) == []
    assert resolver.resolve_for_location("src/app.py", line_start=1, line_end=10) == []

    assert len(recorded_kwargs) >= 3
    for call_kwargs in recorded_kwargs:
        assert call_kwargs.get("text") is True
        assert call_kwargs.get("encoding") == "utf-8"
        assert call_kwargs.get("errors") == "replace"
