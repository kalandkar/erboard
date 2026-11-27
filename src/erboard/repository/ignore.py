from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class _IgnoreRule:
    """Compiled single rule from a .gitignore or .erboardignore file."""

    regex: re.Pattern[str]
    negated: bool
    dir_only: bool
    anchored: bool


def _strip_unescaped_trailing_spaces(line: str) -> str:
    """Strip trailing spaces unless escaped with a backslash."""
    end = len(line)
    while end > 0 and line[end - 1] == " ":
        backslashes = 0
        idx = end - 2
        while idx >= 0 and line[idx] == "\\":
            backslashes += 1
            idx -= 1
        if backslashes % 2 == 1:
            break
        end -= 1
    return line[:end]


def _glob_to_regex(pattern: str) -> str:
    """Translate a gitignore-style glob pattern into a regular expression string."""
    parts: list[str] = []
    i = 0
    n = len(pattern)

    while i < n:
        ch = pattern[i]
        if ch == "\\" and i + 1 < n:
            parts.append(re.escape(pattern[i + 1]))
            i += 2
            continue

        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                prev_is_sep = i == 0 or pattern[i - 1] == "/"
                next_is_sep = i + 2 >= n or pattern[i + 2] == "/"
                if prev_is_sep and next_is_sep:
                    if i + 2 < n and pattern[i + 2] == "/":
                        parts.append("(?:.+/)?")
                        i += 3
                        continue
                    parts.append(".*")
                    i += 2
                    continue
            parts.append("[^/]*")
            i += 1
            continue

        if ch == "?":
            parts.append("[^/]")
            i += 1
            continue

        if ch == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                if pattern[j] == "\\" and j + 1 < n:
                    j += 2
                else:
                    j += 1
            if j < n and pattern[j] == "]":
                cls_body = pattern[i + 1 : j]
                if cls_body.startswith("!"):
                    cls_body = "^" + cls_body[1:]
                parts.append(f"[{cls_body}]")
                i = j + 1
                continue

        parts.append(re.escape(ch))
        i += 1

    return "".join(parts)


def _parse_ignore_line(raw_line: str) -> _IgnoreRule | None:
    """Parse a single line from a .gitignore or .erboardignore file."""
    line = raw_line.rstrip("\r\n")
    if not line or not line.strip():
        return None

    if line.startswith("#"):
        return None

    line = _strip_unescaped_trailing_spaces(line)
    if not line:
        return None

    negated = False
    if line.startswith("!"):
        negated = True
        line = line[1:]
    elif line.startswith(("\\#", "\\!")):
        line = line[1:]

    if not line:
        return None

    dir_only = False
    if line.endswith("/") and not line.endswith("\\/"):
        dir_only = True
        line = line[:-1]

    if not line:
        return None

    anchored = line.startswith("/")
    if anchored:
        line = line[1:]
    elif "/" in line:
        anchored = True

    if not line:
        return None

    regex_body = _glob_to_regex(line)
    try:
        compiled = re.compile(f"^{regex_body}$")
    except re.error:
        return None

    return _IgnoreRule(
        regex=compiled,
        negated=negated,
        dir_only=dir_only,
        anchored=anchored,
    )


def _load_rules_from_file(path: Path) -> list[_IgnoreRule]:
    """Read and compile ignore rules from a file if it exists."""
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return []

    rules: list[_IgnoreRule] = []
    for line in lines:
        rule = _parse_ignore_line(line)
        if rule is not None:
            rules.append(rule)
    return rules


def _normalize_rel_posix(path_str: str) -> str:
    """Normalize a relative path to POSIX form without stripping leading dotfiles."""
    normalized = path_str.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized.lstrip("/")


def filter_gitignored(repo_root: Path, rel_paths: Sequence[str]) -> set[str] | None:
    """Return the subset of rel_paths ignored by Git using a single batched check-ignore call.

    Returns None when repo_root is not a Git repository, git is unavailable, or the
    git subprocess fails, allowing callers to fall back to pure-Python rule matching.
    """
    resolved_root = repo_root.resolve()
    if not (resolved_root / ".git").exists():
        return None

    git_bin = shutil.which("git")
    if git_bin is None:
        return None

    normalized = [_normalize_rel_posix(p) for p in rel_paths if p]
    normalized = [p for p in normalized if p]
    if not normalized:
        return set()

    stdin_bytes = "\0".join(normalized).encode("utf-8", errors="surrogateescape") + b"\0"

    try:
        proc = subprocess.run(
            [git_bin, "check-ignore", "--stdin", "-z"],
            cwd=resolved_root,
            input=stdin_bytes,
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    if proc.returncode not in (0, 1):
        return None

    if proc.returncode == 1 or not proc.stdout:
        return set()

    raw_items = proc.stdout.decode("utf-8", errors="replace").split("\0")
    return {item for item in raw_items if item}


class IgnoreMatcher:
    """Evaluate .gitignore and .erboardignore rules for a repository root."""

    def __init__(self, repo_root: Path, *, respect_gitignore: bool = True) -> None:
        self.repo_root = repo_root.resolve()
        self.respect_gitignore = respect_gitignore
        self._gitignore_rules: list[_IgnoreRule] = (
            _load_rules_from_file(self.repo_root / ".gitignore") if respect_gitignore else []
        )
        self._erboardignore_rules: list[_IgnoreRule] = _load_rules_from_file(
            self.repo_root / ".erboardignore"
        )

    @staticmethod
    def _rule_matches(rule: _IgnoreRule, rel_posix: str, is_dir: bool) -> bool:
        parts = rel_posix.split("/")
        dir_parts = parts if is_dir else parts[:-1]

        if rule.dir_only:
            if not dir_parts:
                return False
            if rule.anchored:
                prefix = ""
                for part in dir_parts:
                    prefix = f"{prefix}/{part}" if prefix else part
                    if rule.regex.match(prefix):
                        return True
                return False
            return any(rule.regex.match(part) for part in dir_parts)

        if rule.anchored:
            if rule.regex.match(rel_posix):
                return True
            if not rule.negated and dir_parts:
                prefix = ""
                for part in dir_parts:
                    prefix = f"{prefix}/{part}" if prefix else part
                    if rule.regex.match(prefix):
                        return True
            return False

        if rule.regex.match(parts[-1]):
            return True
        if not rule.negated and dir_parts:
            return any(rule.regex.match(part) for part in dir_parts)
        return False

    @classmethod
    def _evaluate_rules(
        cls,
        rules: Sequence[_IgnoreRule],
        rel_posix: str,
        is_dir: bool,
        initial: bool = False,
    ) -> bool:
        ignored = initial
        for rule in rules:
            if cls._rule_matches(rule, rel_posix, is_dir=is_dir):
                ignored = not rule.negated
        return ignored

    def is_ignored(self, rel_path: Path | str, is_dir: bool = False) -> bool:
        """Return True when rel_path should be ignored under .gitignore/.erboardignore."""
        raw = rel_path.as_posix() if isinstance(rel_path, Path) else rel_path
        rel_posix = _normalize_rel_posix(raw)
        if not rel_posix:
            return False

        ignored = False
        if self.respect_gitignore:
            git_ignored = filter_gitignored(self.repo_root, [rel_posix]) if not is_dir else None
            if git_ignored is not None:
                ignored = rel_posix in git_ignored
            elif self._gitignore_rules:
                ignored = self._evaluate_rules(
                    self._gitignore_rules,
                    rel_posix,
                    is_dir=is_dir,
                    initial=ignored,
                )

        if self._erboardignore_rules:
            ignored = self._evaluate_rules(
                self._erboardignore_rules,
                rel_posix,
                is_dir=is_dir,
                initial=ignored,
            )

        return ignored

    def filter_ignored(self, rel_paths: Sequence[str]) -> set[str]:
        """Return the set of relative POSIX paths that are ignored across the batch."""
        normalized = [_normalize_rel_posix(p) for p in rel_paths if p]
        normalized = [p for p in normalized if p]
        if not normalized:
            return set()

        git_ignored: set[str] | None = None
        if self.respect_gitignore:
            git_ignored = filter_gitignored(self.repo_root, normalized)

        ignored_set: set[str] = set()
        for rel_posix in normalized:
            if git_ignored is not None:
                is_ign = rel_posix in git_ignored
            elif self.respect_gitignore and self._gitignore_rules:
                is_ign = self._evaluate_rules(
                    self._gitignore_rules,
                    rel_posix,
                    is_dir=False,
                    initial=False,
                )
            else:
                is_ign = False

            if self._erboardignore_rules:
                is_ign = self._evaluate_rules(
                    self._erboardignore_rules,
                    rel_posix,
                    is_dir=False,
                    initial=is_ign,
                )

            if is_ign:
                ignored_set.add(rel_posix)

        return ignored_set
