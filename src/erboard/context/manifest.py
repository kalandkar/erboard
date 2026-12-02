from __future__ import annotations

from pathlib import PurePosixPath

from erboard.repository.intelligence import RepositoryIntelligence

MAX_MANIFEST_CHARS = 4_800
MAX_TIER1_CHARS = 2_000
MAX_DIR_LINE_CHARS = 220

_MAX_ROOT_FILES_CHARS = 600
_TIER2_EXPAND_MIN_REMAINING = 400
_TIER2_FOOTER_MARGIN = 60


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


def _format_root_files_line(files: list[str]) -> tuple[str, set[str]]:
    root_files = [f for f in files if "/" not in f]
    if not root_files:
        return "Root files: (none)", set()

    full_line = "Root files: " + ", ".join(root_files)
    if len(full_line) <= _MAX_ROOT_FILES_CHARS:
        return full_line, set(root_files)

    included: list[str] = []
    for fname in root_files:
        candidate_included = [*included, fname]
        remaining = len(root_files) - len(candidate_included)
        suffix = f", ... (+{remaining} more root files)" if remaining > 0 else ""
        candidate_line = "Root files: " + ", ".join(candidate_included) + suffix
        if len(candidate_line) <= _MAX_ROOT_FILES_CHARS or not included:
            included = candidate_included
        else:
            break

    remaining = len(root_files) - len(included)
    suffix = f", ... (+{remaining} more root files)" if remaining > 0 else ""
    return "Root files: " + ", ".join(included) + suffix, set(included)


def _format_tier1_section(tier1_files: list[str]) -> str:
    header = "Key documentation, CI, infrastructure, scripts, and manifests:"
    if not tier1_files:
        return f"{header}\n  (none)"

    lines = [header]
    total_chars = len(header)

    for idx, path in enumerate(tier1_files):
        entry_line = f"  {path}"
        remaining_after = len(tier1_files) - (idx + 1)
        if remaining_after > 0:
            footer = f"  ... (+{remaining_after} more key files)"
            needed = total_chars + 1 + len(entry_line) + 1 + len(footer)
        else:
            needed = total_chars + 1 + len(entry_line)

        if needed <= MAX_TIER1_CHARS:
            lines.append(entry_line)
            total_chars += 1 + len(entry_line)
        else:
            remaining_here = len(tier1_files) - idx
            lines.append(f"  ... (+{remaining_here} more key files)")
            break

    return "\n".join(lines)


def build_repository_manifest(intelligence: RepositoryIntelligence) -> str:
    """Build a deterministic, agent-invariant repository manifest string.

    This function intentionally accepts only ``RepositoryIntelligence`` (never
    per-agent selections or agent names) so the rendered manifest is identical
    across all specialist agents and preserves implicit prompt-prefix caching.
    """
    files = sorted({_normalize_path(f) for f in intelligence.files if f and _normalize_path(f)})

    header_line = f"Total repository files: {len(files)}"
    root_line, shown_root_files = _format_root_files_line(files)

    raw_tier1 = (
        *intelligence.documentation_files,
        *intelligence.ci_files,
        *intelligence.infrastructure_files,
        *intelligence.script_files,
        *intelligence.dependency_manifests,
    )
    tier1_files = sorted({_normalize_path(f) for f in raw_tier1 if f and _normalize_path(f)})
    tier1_set = set(tier1_files)
    tier1_section = _format_tier1_section(tier1_files)

    dir_groups: dict[str, list[str]] = {}
    for file_path in files:
        if file_path in tier1_set or file_path in shown_root_files:
            continue
        posix_path = PurePosixPath(file_path)
        parent_str = posix_path.parent.as_posix()
        dir_key = "(root)" if parent_str == "." else parent_str
        dir_groups.setdefault(dir_key, []).append(posix_path.name)

    sorted_dirs = sorted(dir_groups)
    tier2_header = "Other repository directories:"

    prefix_text = f"{header_line}\n{root_line}\n\n{tier1_section}\n\n{tier2_header}"
    if not sorted_dirs:
        candidate = f"{prefix_text}\n  (none)"
        return candidate if len(candidate) <= MAX_MANIFEST_CHARS else prefix_text

    current_len = len(prefix_text)
    tier2_lines: list[str] = []

    for idx, directory in enumerate(sorted_dirs):
        names = sorted(dir_groups[directory])
        expanded = f"  {directory}/ ({len(names)}): {', '.join(names)}"
        compact = f"  {directory}/ ({len(names)} files)"

        has_more_dirs = idx + 1 < len(sorted_dirs)
        remaining_after_expanded = MAX_MANIFEST_CHARS - (current_len + 1 + len(expanded))

        if len(expanded) <= MAX_DIR_LINE_CHARS and (
            not has_more_dirs or remaining_after_expanded >= _TIER2_EXPAND_MIN_REMAINING
        ):
            candidate = expanded
        else:
            candidate = compact

        if has_more_dirs:
            rem_dirs_after = len(sorted_dirs) - (idx + 1)
            rem_files_after = sum(len(dir_groups[d]) for d in sorted_dirs[idx + 1 :])
            footer_after = f"  ... (+{rem_dirs_after} more directories, {rem_files_after} files)"
            fits = (
                current_len + 1 + len(candidate) <= MAX_MANIFEST_CHARS - _TIER2_FOOTER_MARGIN
                and current_len + 1 + len(candidate) + 1 + len(footer_after) <= MAX_MANIFEST_CHARS
            )
        else:
            fits = current_len + 1 + len(candidate) <= MAX_MANIFEST_CHARS

        if not fits:
            rem_dirs = len(sorted_dirs) - idx
            rem_files = sum(len(dir_groups[d]) for d in sorted_dirs[idx:])
            footer = f"  ... (+{rem_dirs} more directories, {rem_files} files)"
            if current_len + 1 + len(footer) <= MAX_MANIFEST_CHARS:
                tier2_lines.append(footer)
            break

        tier2_lines.append(candidate)
        current_len += 1 + len(candidate)

    if not tier2_lines:
        return prefix_text
    return f"{prefix_text}\n" + "\n".join(tier2_lines)
