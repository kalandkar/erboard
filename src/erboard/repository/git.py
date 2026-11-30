from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BOT_PATTERNS: tuple[str, ...] = (
    "dependabot",
    "github-actions",
    "renovate",
    "pre-commit-ci",
    "codecov",
    "semantic-release",
    "bot@",
    "[bot]",
)

GITHUB_NOREPLY_REGEX = re.compile(
    r"^(?:(\d+)\+)?([^@]+)@users\.noreply\.github\.com$",
    re.IGNORECASE,
)


def is_bot_contributor(name: str, email: str) -> bool:
    """Case-insensitive check for known automated bot accounts."""
    n = name.lower()
    e = email.lower()
    return any(pattern in n or pattern in e for pattern in BOT_PATTERNS)


def extract_github_handle(email: str) -> str | None:
    """Extract GitHub username from noreply email format."""
    m = GITHUB_NOREPLY_REGEX.match(email.strip())
    if m:
        return m.group(2).lower()
    return None


class CanonicalIdentity:
    """Tracks names, emails, handles, and display preferences for a single developer."""

    def __init__(
        self,
        primary_name: str,
        primary_email: str,
        names: set[str],
        emails: set[str],
        handles: set[str],
        latest_date: str | None = None,
    ) -> None:
        self.primary_name = primary_name
        self.primary_email = primary_email
        self.names = names
        self.emails = emails
        self.handles = handles
        self.latest_date = latest_date

    def update(
        self,
        name: str,
        email: str,
        handle: str | None,
        commit_date: str | None,
    ) -> None:
        if name:
            self.names.add(name)
            if self._is_better_name(name, self.primary_name):
                self.primary_name = name
        if email:
            self.emails.add(email)
            if self._is_better_email(email, self.primary_email):
                self.primary_email = email
        if handle:
            self.handles.add(handle)
        if commit_date and (not self.latest_date or commit_date > self.latest_date):
            self.latest_date = commit_date

    def merge_with(self, other: CanonicalIdentity) -> None:
        """Merge all aliases and metadata from another CanonicalIdentity into this one."""
        for name in other.names:
            self.names.add(name)
            if self._is_better_name(name, self.primary_name):
                self.primary_name = name
        for email in other.emails:
            self.emails.add(email)
            if self._is_better_email(email, self.primary_email):
                self.primary_email = email
        for handle in other.handles:
            self.handles.add(handle)
        if other.latest_date and (not self.latest_date or other.latest_date > self.latest_date):
            self.latest_date = other.latest_date

    @staticmethod
    def _is_better_name(candidate: str, current: str) -> bool:
        if not current:
            return True
        if not candidate:
            return False
        candidate_has_space = " " in candidate.strip()
        current_has_space = " " in current.strip()
        if candidate_has_space and not current_has_space:
            return True
        if not candidate_has_space and current_has_space:
            return False
        if any(c.isupper() for c in candidate) and current.islower():
            return True
        return len(candidate.strip()) > len(current.strip())

    @staticmethod
    def _is_better_email(candidate: str, current: str) -> bool:
        if not current:
            return True
        if not candidate:
            return False
        candidate_is_noreply = "noreply" in candidate
        current_is_noreply = "noreply" in current
        if current_is_noreply and not candidate_is_noreply:
            return True
        if not current_is_noreply and candidate_is_noreply:
            return False
        return False


class ContributorIdentityRegistry:
    """Canonical registry mapping varying contributor names and emails to a single identity."""

    def __init__(self) -> None:
        self._identities: list[CanonicalIdentity] = []
        self._key_map: dict[str, CanonicalIdentity] = {}

    @staticmethod
    def _extract_keys(clean_name: str, clean_email: str) -> set[str]:
        keys: set[str] = set()
        if clean_email:
            keys.add(f"email:{clean_email}")
            raw_prefix = clean_email.split("@")[0]
            prefix_match = re.search(r"(?:^\d+\+)?([a-z0-9_.-]+)", raw_prefix)
            if prefix_match:
                prefix = prefix_match.group(1).split("+")[0].strip().replace(".", "")
                if len(prefix) >= 3 and not prefix.isdigit():
                    keys.add(f"handle:{prefix}")
        handle = extract_github_handle(clean_email)
        if handle:
            keys.add(f"handle:{handle}")
        if clean_name:
            norm_name = re.sub(r"[^a-z0-9]", "", clean_name.lower())
            if len(norm_name) >= 3:
                keys.add(f"name:{norm_name}")
            parts = [re.sub(r"[^a-z0-9]", "", p.lower()) for p in clean_name.split() if p.strip()]
            parts = [p for p in parts if p]
            if len(parts) >= 2 and len(parts[0]) >= 2:
                first = parts[0]
                last_init = parts[-1][0]
                keys.add(f"initials:{first}{last_init}")
        return keys

    def register(
        self,
        raw_name: str,
        raw_email: str,
        commit_date: str | None = None,
    ) -> CanonicalIdentity | None:
        if is_bot_contributor(raw_name, raw_email):
            return None

        clean_name = raw_name.strip()
        clean_email = raw_email.strip().lower()
        handle = extract_github_handle(clean_email)
        keys = self._extract_keys(clean_name, clean_email)

        matched_identities: list[CanonicalIdentity] = []
        for k in keys:
            if k in self._key_map:
                ident = self._key_map[k]
                if ident not in matched_identities:
                    matched_identities.append(ident)

        if not matched_identities:
            identity = CanonicalIdentity(
                primary_name=clean_name,
                primary_email=clean_email,
                names={clean_name} if clean_name else set(),
                emails={clean_email} if clean_email else set(),
                handles={handle} if handle else set(),
                latest_date=commit_date,
            )
            self._identities.append(identity)
        else:
            identity = matched_identities[0]
            identity.update(clean_name, clean_email, handle, commit_date)
            for other in matched_identities[1:]:
                identity.merge_with(other)
                if other in self._identities:
                    self._identities.remove(other)
                for k, v in list(self._key_map.items()):
                    if v is other:
                        self._key_map[k] = identity

        for k in keys:
            self._key_map[k] = identity
        for n in identity.names:
            for k in self._extract_keys(n, ""):
                self._key_map[k] = identity
        for e in identity.emails:
            for k in self._extract_keys("", e):
                self._key_map[k] = identity

        return identity

    def get_canonical(self, raw_name: str, raw_email: str) -> tuple[str, str] | None:
        """Resolve raw name and email to (canonical_name, canonical_email).

        Returns None for bots.
        """
        if is_bot_contributor(raw_name, raw_email):
            return None

        clean_name = raw_name.strip()
        clean_email = raw_email.strip().lower()
        keys = self._extract_keys(clean_name, clean_email)

        for k in keys:
            if k in self._key_map:
                identity = self._key_map[k]
                return identity.primary_name, identity.primary_email

        ident = self.register(clean_name, clean_email)
        if ident is not None:
            return ident.primary_name, ident.primary_email
        return clean_name, clean_email


def _run_git(
    repository_path: Path,
    *arguments: str,
) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repository_path), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except (
        subprocess.CalledProcessError,
        FileNotFoundError,
    ):
        return None

    return (result.stdout or "").strip()


def collect_git_metadata(
    repository_path: Path,
) -> dict[str, object]:
    is_git = (repository_path / ".git").exists()
    status_output = _run_git(repository_path, "status", "--porcelain") if is_git else None
    is_dirty = bool(status_output.strip()) if status_output is not None else None
    return {
        "is_git_repository": is_git,
        "branch": (
            _run_git(
                repository_path,
                "branch",
                "--show-current",
            )
            if is_git
            else None
        ),
        "commit": (
            _run_git(
                repository_path,
                "rev-parse",
                "HEAD",
            )
            if is_git
            else None
        ),
        "is_dirty": is_dirty,
    }


def collect_repository_contributors(
    repo_path: Path,
    registry: ContributorIdentityRegistry | None = None,
) -> list[dict[str, Any]]:
    """Collect repository-wide contributor statistics excluding bots and deduplicating aliases."""
    if not (repo_path / ".git").exists():
        return []

    reg = registry if registry is not None else ContributorIdentityRegistry()

    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(repo_path),
                "log",
                "--no-merges",
                "--format=%H\x1f%an\x1f%ae\x1f%aI",
                "--name-only",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode != 0:
            return []
        stdout = proc.stdout or ""
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return []

    commits_data: list[dict[str, Any]] = []
    current_commit: dict[str, Any] | None = None

    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "\x1f" in line:
            parts = line.split("\x1f")
            if len(parts) >= 4:
                sha, name, email, date_str = parts[0], parts[1], parts[2], parts[3]
                date_clean = date_str[:10] if date_str else None
                current_commit = {
                    "sha": sha[:7],
                    "name": name,
                    "email": email,
                    "date": date_clean,
                    "files": set(),
                }
                commits_data.append(current_commit)
                reg.register(name, email, date_clean)
                continue
        if current_commit is not None:
            current_commit["files"].add(line)

    stats_by_contributor: dict[tuple[str, str], dict[str, Any]] = {}
    for c in commits_data:
        canonical = reg.get_canonical(c["name"], c["email"])
        if canonical is None:
            continue
        c_name, c_email = canonical
        key = (c_name, c_email)
        if key not in stats_by_contributor:
            stats_by_contributor[key] = {
                "name": c_name,
                "email": c_email,
                "commits_count": 0,
                "commit_percentage": 0.0,
                "files_touched": set(),
                "latest_commit_sha": c["sha"],
                "latest_commit_date": c["date"],
                "first_commit_date": c["date"],
            }
        entry = stats_by_contributor[key]
        entry["commits_count"] += 1
        entry["files_touched"].update(c["files"])
        entry["first_commit_date"] = c["date"]

    total_commits = sum(s["commits_count"] for s in stats_by_contributor.values())
    result: list[dict[str, Any]] = []
    for entry in stats_by_contributor.values():
        pct = round((entry["commits_count"] / total_commits) * 100, 1) if total_commits > 0 else 0.0
        result.append(
            {
                "name": entry["name"],
                "email": entry["email"],
                "commits_count": entry["commits_count"],
                "commit_percentage": pct,
                "files_touched_count": len(entry["files_touched"]),
                "latest_commit_sha": entry["latest_commit_sha"],
                "latest_commit_date": entry["latest_commit_date"],
                "first_commit_date": entry["first_commit_date"],
            }
        )

    result.sort(key=lambda x: (-x["commits_count"], x["name"]))
    return result


class GitContributorResolver:
    """Caches blame and log outputs to resolve line-range and file-level Git ownership."""

    def __init__(self, repo_path: Path) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.is_git = (self.repo_path / ".git").exists()
        self._registry = ContributorIdentityRegistry()
        self._blame_cache: dict[str, list[dict[str, Any]]] = {}
        self._log_cache: dict[str, list[dict[str, Any]]] = {}
        if self.is_git:
            collect_repository_contributors(self.repo_path, registry=self._registry)

    def _parse_porcelain_blame(self, stdout: str | None) -> list[dict[str, Any]]:
        if not stdout or not stdout.strip():
            return []
        lines: list[dict[str, Any]] = []
        commits: dict[str, dict[str, Any]] = {}
        current_sha: str | None = None
        current_final_line: int | None = None

        for raw_line in stdout.splitlines():
            if not raw_line:
                continue
            if raw_line.startswith("\t"):
                if current_sha and current_final_line is not None:
                    cm = commits.get(current_sha, {})
                    author = cm.get("author", "Unknown")
                    email = cm.get("email", "")
                    time_ts = cm.get("time", 0)
                    lines.append(
                        {
                            "line_num": current_final_line,
                            "sha": current_sha,
                            "author": author,
                            "email": email,
                            "time": time_ts,
                        }
                    )
                current_final_line = None
                continue

            parts = raw_line.split()
            if len(parts) >= 3 and len(parts[0]) == 40:
                current_sha = parts[0]
                try:
                    current_final_line = int(parts[2])
                except ValueError:
                    current_final_line = None
                if current_sha not in commits:
                    commits[current_sha] = {}
            elif current_sha:
                if raw_line.startswith("author "):
                    commits[current_sha]["author"] = raw_line[7:].strip()
                elif raw_line.startswith("author-mail "):
                    commits[current_sha]["email"] = raw_line[12:].strip("<> \t\r\n")
                elif raw_line.startswith("author-time "):
                    try:
                        commits[current_sha]["time"] = int(raw_line[12:].strip())
                    except ValueError:
                        commits[current_sha]["time"] = 0
        return lines

    def resolve_for_location(
        self,
        path: str,
        line_start: int | None = None,
        line_end: int | None = None,
    ) -> list[dict[str, Any]]:
        """Determine contributor attribution for a file path and optional line range."""
        if not path or not self.is_git:
            return []

        norm_path = path.replace("\\", "/").strip().lstrip("/")
        if ":" in norm_path:
            norm_path = norm_path.split(":")[0]

        parts = Path(norm_path).parts
        if ".." in parts:
            return []

        if norm_path not in self._blame_cache:
            cmd = ["git", "-C", str(self.repo_path), "blame", "--porcelain", "-w", "--", norm_path]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                stdout = (proc.stdout or "") if proc.returncode == 0 else ""
            except Exception:
                stdout = ""
            self._blame_cache[norm_path] = self._parse_porcelain_blame(stdout)

        parsed_lines = self._blame_cache[norm_path]
        if parsed_lines:
            if line_start is not None and line_end is not None:
                l_min, l_max = min(line_start, line_end), max(line_start, line_end)
                target_lines = [item for item in parsed_lines if l_min <= item["line_num"] <= l_max]
            elif line_start is not None:
                target_lines = [item for item in parsed_lines if item["line_num"] == line_start]
            else:
                target_lines = parsed_lines

            if not target_lines:
                target_lines = parsed_lines

            contrib_map: dict[tuple[str, str], dict[str, Any]] = {}
            for line_entry in target_lines:
                canonical = self._registry.get_canonical(line_entry["author"], line_entry["email"])
                if canonical is None:
                    continue
                c_name, c_email = canonical
                key = (c_name, c_email)
                if key not in contrib_map:
                    contrib_map[key] = {
                        "name": c_name,
                        "email": c_email,
                        "lines_owned": 0,
                        "shas": set(),
                        "latest_sha": line_entry["sha"],
                        "latest_time": line_entry["time"],
                    }
                item = contrib_map[key]
                item["lines_owned"] += 1
                item["shas"].add(line_entry["sha"])
                if line_entry["time"] > item["latest_time"]:
                    item["latest_time"] = line_entry["time"]
                    item["latest_sha"] = line_entry["sha"]

            total_lines = sum(c["lines_owned"] for c in contrib_map.values())
            if total_lines > 0:
                results: list[dict[str, Any]] = []
                for item in contrib_map.values():
                    pct = round((item["lines_owned"] / total_lines) * 100, 1)
                    latest_date = (
                        datetime.fromtimestamp(item["latest_time"], tz=UTC).strftime("%Y-%m-%d")
                        if item["latest_time"]
                        else None
                    )
                    results.append(
                        {
                            "name": item["name"],
                            "email": item["email"],
                            "ownership_percentage": pct,
                            "lines_owned": item["lines_owned"],
                            "commit_count": len(item["shas"]),
                            "latest_commit_sha": item["latest_sha"][:7]
                            if item["latest_sha"]
                            else None,
                            "latest_commit_date": latest_date,
                        }
                    )
                results.sort(
                    key=lambda x: (
                        -x["lines_owned"],
                        -x["ownership_percentage"],
                        -x["commit_count"],
                        x["name"],
                    )
                )
                return results

        # Fallback to git log
        if norm_path not in self._log_cache:
            cmd = [
                "git",
                "-C",
                str(self.repo_path),
                "log",
                "-n",
                "20",
                "--no-merges",
                "--format=%H\x1f%an\x1f%ae\x1f%aI",
                "--",
                norm_path,
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                out = (proc.stdout or "") if proc.returncode == 0 else ""
            except Exception:
                out = ""

            path_commits: list[dict[str, Any]] = []
            for line in out.splitlines():
                line = line.strip()
                if "\x1f" in line:
                    parts = line.split("\x1f")
                    if len(parts) >= 4:
                        path_commits.append(
                            {
                                "sha": parts[0],
                                "name": parts[1],
                                "email": parts[2],
                                "date": parts[3][:10] if parts[3] else None,
                            }
                        )
            self._log_cache[norm_path] = path_commits

        path_commits = self._log_cache[norm_path]
        log_map: dict[tuple[str, str], dict[str, Any]] = {}
        for pc in path_commits:
            canonical = self._registry.get_canonical(pc["name"], pc["email"])
            if canonical is None:
                continue
            c_name, c_email = canonical
            key = (c_name, c_email)
            if key not in log_map:
                log_map[key] = {
                    "name": c_name,
                    "email": c_email,
                    "commits_count": 0,
                    "latest_sha": pc["sha"],
                    "latest_date": pc["date"],
                }
            log_map[key]["commits_count"] += 1

        total_log_commits = sum(c["commits_count"] for c in log_map.values())
        if total_log_commits > 0:
            results = []
            for item in log_map.values():
                pct = round((item["commits_count"] / total_log_commits) * 100, 1)
                results.append(
                    {
                        "name": item["name"],
                        "email": item["email"],
                        "ownership_percentage": pct,
                        "lines_owned": 0,
                        "commit_count": item["commits_count"],
                        "latest_commit_sha": item["latest_sha"][:7] if item["latest_sha"] else None,
                        "latest_commit_date": item["latest_date"],
                    }
                )
            results.sort(
                key=lambda x: (
                    -x["lines_owned"],
                    -x["ownership_percentage"],
                    -x["commit_count"],
                    x["name"],
                )
            )
            return results

        return []

    def aggregate_for_evidence_list(
        self,
        evidence_items: Sequence[Any],
    ) -> list[dict[str, Any]]:
        """Aggregate contributor attributions across multiple resolved evidence details."""
        if not evidence_items:
            return []

        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        has_any_lines = False

        for ev in evidence_items:
            contribs = getattr(ev, "contributors", None)
            if contribs is None and isinstance(ev, dict):
                contribs = ev.get("contributors", [])
            if not contribs:
                continue
            for c in contribs:
                c_name = getattr(c, "name", None) or (c.get("name") if isinstance(c, dict) else "")
                c_email = getattr(c, "email", None) or (
                    c.get("email") if isinstance(c, dict) else ""
                )
                lines_owned = (
                    getattr(c, "lines_owned", 0)
                    if hasattr(c, "lines_owned")
                    else (c.get("lines_owned", 0) if isinstance(c, dict) else 0)
                )
                commit_count = (
                    getattr(c, "commit_count", 1)
                    if hasattr(c, "commit_count")
                    else (c.get("commit_count", 1) if isinstance(c, dict) else 1)
                )
                sha = getattr(c, "latest_commit_sha", None) or (
                    c.get("latest_commit_sha") if isinstance(c, dict) else None
                )
                dt = getattr(c, "latest_commit_date", None) or (
                    c.get("latest_commit_date") if isinstance(c, dict) else None
                )

                if lines_owned > 0:
                    has_any_lines = True

                key = (c_name, c_email)
                if key not in grouped:
                    grouped[key] = {
                        "name": c_name,
                        "email": c_email,
                        "lines_owned": 0,
                        "commit_count": 0,
                        "latest_commit_sha": sha,
                        "latest_commit_date": dt,
                    }
                entry = grouped[key]
                entry["lines_owned"] += lines_owned
                entry["commit_count"] += commit_count
                if dt and (not entry["latest_commit_date"] or dt > entry["latest_commit_date"]):
                    entry["latest_commit_date"] = dt
                    entry["latest_commit_sha"] = sha

        if not grouped:
            return []

        total_lines = sum(g["lines_owned"] for g in grouped.values())
        total_commits = sum(g["commit_count"] for g in grouped.values())

        results: list[dict[str, Any]] = []
        for g in grouped.values():
            if has_any_lines and total_lines > 0:
                pct = round((g["lines_owned"] / total_lines) * 100, 1)
            elif total_commits > 0:
                pct = round((g["commit_count"] / total_commits) * 100, 1)
            else:
                pct = round(100.0 / len(grouped), 1)

            results.append(
                {
                    "name": g["name"],
                    "email": g["email"],
                    "ownership_percentage": pct,
                    "lines_owned": g["lines_owned"],
                    "commit_count": max(1, g["commit_count"]),
                    "latest_commit_sha": g["latest_commit_sha"],
                    "latest_commit_date": g["latest_commit_date"],
                }
            )

        results.sort(
            key=lambda x: (
                -x["ownership_percentage"],
                -x["lines_owned"],
                -x["commit_count"],
                x["name"],
            )
        )
        return results
