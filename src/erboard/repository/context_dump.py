from __future__ import annotations

import fnmatch
import math
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from erboard.evidence.models import EvidenceItem, EvidenceType
from erboard.evidence.provenance import build_evidence_id
from erboard.repository.ignore import IgnoreMatcher
from erboard.repository.scanner import is_secret_or_credential_file
from erboard.repository.secret_redactor import redact_secrets

SKIP_DIRS = {
    ".git",
    ".erboard",
    "node_modules",
    ".next",
    "dist",
    "build",
    "target",
    "__pycache__",
    "pycache",
    ".venv",
    "venv",
    ".idea",
    ".vscode",
    "secrets",
    ".env",
    ".codex",
    ".env.local",
    ".pytest_cache",
    ".ruff_cache",
    "htmlcov",
    ".cache",
    "tmp",
    "reports",
    "uploads",
    "upload",
    "data",
    "dataset",
    "datasets",
    "artifacts",
    "artifact",
    ".mypy_cache",
    ".tox",
    ".coverage",
    "coverage",
    "logs",
    "log",
    ".playwright-mcp",
    ".specify",
    ".clinerules",
    ".agents",
    ".opencode",
    ".gemini",
    ".aws",
    ".ssh",
    ".gnupg",
}

SKIP_FILES = {
    "context.md",
}

SKIP_EXTENSIONS = {
    # Compiled / binary
    ".pyc",
    ".pyo",
    ".pyd",
    ".so",
    ".dll",
    ".class",
    ".exe",
    ".bin",
    ".dat",
    # Database / data storage
    ".db",
    ".sqlite",
    ".sqlite3",
    ".parquet",
    ".arrow",
    ".csv",
    ".tsv",
    # Logs / cache / build metadata
    ".log",
    ".tsbuildinfo",
    ".map",
    # Minified / bundles
    ".min.js",
    ".min.css",
    ".bundle.js",
    # Media / fonts / archives
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".svg",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".zip",
    ".tar",
    ".gz",
}

LOCKFILES = {
    "uv.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "poetry.lock",
    "composer.lock",
    "Gemfile.lock",
    "go.sum",
}

DEFAULT_MAX_TOKENS_PER_CHUNK = 120_000


def is_probably_text_file(path: Path, sample_size: int = 4096) -> bool:
    """Check if file is text by inspecting first bytes for null-bytes and UTF-8 validity."""
    try:
        with path.open("rb") as f:
            chunk = f.read(sample_size)
        if b"\x00" in chunk:
            return False
        chunk.decode("utf-8")
        return True
    except Exception:
        return False


def estimate_tokens(text: str) -> int:
    """Estimate token count using the ~3.5 chars/token heuristic for code and symbols."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 3.5))


def should_skip_directory(path: Path) -> bool:
    """Check if any directory segment should be skipped."""
    parts_lower = [part.lower() for part in path.parts]
    for part in parts_lower:
        if part in SKIP_DIRS:
            return True
        if part.endswith(".egg-info") or part.endswith(".dist-info"):
            return True
    if "evals" in parts_lower and "results" in parts_lower:
        return True
    return False


def should_skip_file(name: str, size: int | None = None) -> bool:
    """Check if a filename is noise, binary/media/data bloat, or generated artifact."""
    if is_secret_or_credential_file(name):
        return True
    if name in SKIP_FILES:
        return True
    name_lower = name.lower()
    for ext in SKIP_EXTENSIONS:
        if name_lower.endswith(ext):
            return True
    patterns = (
        "review-*.txt",
        "review*.json",
        "*-debug.log",
        "*.pyc",
        "*.pyo",
        ".DS_Store",
        "*dump*",
        "*.tmp",
        "tmp.*",
        "*.temp",
    )
    return any(fnmatch.fnmatch(name_lower, pat) for pat in patterns)


def format_file_block(relative_path: str, content: str) -> str:
    """Format single file dump with standard separator headers."""
    cleaned = content if content.endswith("\n") else f"{content}\n"
    return f"\n{'=' * 80}\nFILE: {relative_path}\n{'=' * 80}\n\n{cleaned}\n"


class FileContextBlock(BaseModel):
    """Processed file block ready for chunking and evidence registration."""

    relative_path: str
    content: str
    line_count: int
    byte_count: int
    evidence_id: str
    estimated_tokens: int
    is_lockfile_summary: bool = False


class ContextChunk(BaseModel):
    """A bounded segment of repository context safely fitting under TPM quota."""

    chunk_index: int
    total_chunks: int
    estimated_tokens: int
    file_paths: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    formatted_text: str = ""


class RepoContextDump(BaseModel):
    """Full repository context dump metadata, evidence catalog, and chunked plan."""

    output_path: Path | None = None
    file_blocks: list[FileContextBlock] = Field(default_factory=list)
    chunks: list[ContextChunk] = Field(default_factory=list)
    total_files: int = 0
    total_tokens: int = 0
    total_lines: int = 0
    redacted_files_count: int = 0
    total_redactions: int = 0
    full_text: str = ""
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    evidence_map: dict[str, str] = Field(default_factory=dict)


def split_context_into_chunks(
    file_blocks: list[FileContextBlock],
    max_tokens_per_chunk: int = DEFAULT_MAX_TOKENS_PER_CHUNK,
) -> list[ContextChunk]:
    """Group complete FILE blocks in sorted path order into chunks <= max_tokens_per_chunk.

    If a single large file exceeds max_tokens_per_chunk, split it by line boundaries
    into numbered sub-parts.
    """
    if not file_blocks:
        return [
            ContextChunk(
                chunk_index=1,
                total_chunks=1,
                estimated_tokens=0,
                file_paths=[],
                evidence_ids=[],
                formatted_text="",
            )
        ]

    # Pre-process blocks, splitting any single block exceeding max_tokens_per_chunk
    expanded_blocks: list[tuple[str, str, str, int]] = []
    # (display_path, evidence_id, formatted_block_text, token_count)

    for block in file_blocks:
        block_text = format_file_block(block.relative_path, block.content)
        block_tokens = estimate_tokens(block_text)

        if block_tokens <= max_tokens_per_chunk:
            expanded_blocks.append(
                (block.relative_path, block.evidence_id, block_text, block_tokens)
            )
            continue

        # Single file exceeds max_tokens_per_chunk: slice into sub-parts
        lines = block.content.splitlines(keepends=True)
        # Approximate characters per chunk (with header headroom)
        safe_char_budget = int((max_tokens_per_chunk - 500) * 3.5)
        parts: list[str] = []
        cur_part_lines: list[str] = []
        cur_chars = 0

        for line in lines:
            if cur_chars + len(line) > safe_char_budget and cur_part_lines:
                parts.append("".join(cur_part_lines))
                cur_part_lines = [line]
                cur_chars = len(line)
            else:
                cur_part_lines.append(line)
                cur_chars += len(line)

        if cur_part_lines:
            parts.append("".join(cur_part_lines))

        num_parts = len(parts)
        for p_idx, part_content in enumerate(parts, 1):
            sub_path = f"{block.relative_path} (Part {p_idx}/{num_parts})"
            part_text = format_file_block(sub_path, part_content)
            part_tokens = estimate_tokens(part_text)
            expanded_blocks.append((block.relative_path, block.evidence_id, part_text, part_tokens))

    # Now group expanded blocks into chunks
    chunks_data: list[dict[str, Any]] = []
    cur_chunk_paths: list[str] = []
    cur_chunk_ev_ids: list[str] = []
    cur_chunk_text_parts: list[str] = []
    cur_chunk_tokens = 0

    for path_str, ev_id, text, tokens in expanded_blocks:
        if cur_chunk_text_parts and (cur_chunk_tokens + tokens > max_tokens_per_chunk):
            chunks_data.append(
                {
                    "file_paths": list(dict.fromkeys(cur_chunk_paths)),
                    "evidence_ids": list(dict.fromkeys(cur_chunk_ev_ids)),
                    "formatted_text": "".join(cur_chunk_text_parts),
                    "estimated_tokens": cur_chunk_tokens,
                }
            )
            cur_chunk_paths = [path_str]
            cur_chunk_ev_ids = [ev_id]
            cur_chunk_text_parts = [text]
            cur_chunk_tokens = tokens
        else:
            cur_chunk_paths.append(path_str)
            cur_chunk_ev_ids.append(ev_id)
            cur_chunk_text_parts.append(text)
            cur_chunk_tokens += tokens

    if cur_chunk_text_parts:
        chunks_data.append(
            {
                "file_paths": list(dict.fromkeys(cur_chunk_paths)),
                "evidence_ids": list(dict.fromkeys(cur_chunk_ev_ids)),
                "formatted_text": "".join(cur_chunk_text_parts),
                "estimated_tokens": cur_chunk_tokens,
            }
        )

    total_chunks = max(1, len(chunks_data))
    result: list[ContextChunk] = []
    for idx, cd in enumerate(chunks_data, 1):
        result.append(
            ContextChunk(
                chunk_index=idx,
                total_chunks=total_chunks,
                estimated_tokens=cd["estimated_tokens"],
                file_paths=cd["file_paths"],
                evidence_ids=cd["evidence_ids"],
                formatted_text=cd["formatted_text"],
            )
        )

    return result


def generate_repo_context_dump(
    repo_root: Path | str,
    output_filename: str = "context.md",
    max_tokens_per_chunk: int = DEFAULT_MAX_TOKENS_PER_CHUNK,
) -> RepoContextDump:
    """Scan repo, build file catalog with stable evidence IDs, write context.md, and chunk."""
    root = Path(repo_root).resolve()
    file_blocks: list[FileContextBlock] = []
    evidence_items: list[EvidenceItem] = []
    evidence_map: dict[str, str] = {}

    all_paths = sorted(root.rglob("*"))
    full_text_parts: list[str] = []
    total_lines = 0
    redacted_files_count = 0
    total_redactions = 0

    candidates: list[tuple[Path, Path, str, int]] = []
    for path in all_paths:
        if not path.is_file():
            continue

        rel_path = path.relative_to(root)
        rel_str = str(rel_path).replace("\\", "/")

        if should_skip_directory(rel_path):
            continue

        try:
            byte_size = path.stat().st_size
        except OSError:
            continue

        if byte_size == 0:
            continue

        if should_skip_file(path.name, size=byte_size):
            continue

        is_lockfile = path.name in LOCKFILES
        if not is_lockfile:
            if rel_path.suffix.lower() in (".html", ".htm") and byte_size > 50 * 1024:
                continue
            if byte_size > 200 * 1024:
                continue

        if not is_probably_text_file(path):
            continue

        candidates.append((path, rel_path, rel_str, byte_size))

    matcher = IgnoreMatcher(root, respect_gitignore=True)
    ignored_rel_paths = matcher.filter_ignored([rel_str for _, _, rel_str, _ in candidates])

    for path, rel_path, rel_str, byte_size in candidates:
        if rel_str in ignored_rel_paths:
            continue

        try:
            raw_content = path.read_text(encoding="utf-8", errors="ignore")
            redaction = redact_secrets(raw_content, file_path=path)
            content = redaction.text
            if redaction.redaction_count > 0:
                redacted_files_count += 1
                total_redactions += redaction.redaction_count

            lines = content.splitlines(keepends=True)
            line_count = len(lines)
            total_lines += line_count

            # Summarize massive lockfiles
            is_lockfile = path.name in LOCKFILES
            if is_lockfile:
                first_30 = "".join(lines[:30])
                dump_content = (
                    f"[Lockfile present in repository — {line_count} lines, "
                    f"{byte_size} bytes. Full lockfile hash body omitted from context dump.]\n\n"
                    f"{first_30}"
                )
            else:
                dump_content = content

            # Smart evidence excerpt: skip boilerplate imports if file > 35 lines
            start_idx = 0
            if (
                len(lines) > 35
                and not is_lockfile
                and rel_path.suffix.lower() not in (".md", ".rst", ".txt", ".json", ".yaml", ".yml")
            ):
                for idx, line in enumerate(lines[:60]):
                    stripped = line.strip()
                    if idx >= 4 and (
                        stripped.startswith(
                            (
                                "def ",
                                "async def ",
                                "class ",
                                "export ",
                                "function ",
                                "interface ",
                                "type ",
                                "const ",
                                "struct ",
                                "enum ",
                            )
                        )
                        or (
                            stripped.startswith("@")
                            and idx + 1 < len(lines)
                            and any(k in lines[idx + 1] for k in ("def ", "class "))
                        )
                    ):
                        start_idx = idx
                        break

            excerpt_lines = lines[start_idx : start_idx + 35]
            excerpt_text = "".join(excerpt_lines)
            if len(excerpt_text) > 1500:
                excerpt_text = excerpt_text[:1500]

            line_start = start_idx + 1
            line_end = (
                line_count if start_idx == 0 else min(line_count, start_idx + len(excerpt_lines))
            )

            ev_id = build_evidence_id(
                source=rel_str,
                line_start=line_start,
                line_end=line_end,
                content=excerpt_text,
            )

            # Determine EvidenceType
            ev_type = EvidenceType.SOURCE
            if is_lockfile:
                ev_type = EvidenceType.DEPENDENCY
            elif any(part in ("tests", "test") for part in rel_path.parts):
                ev_type = EvidenceType.TEST
            elif any(part in (".github", ".circleci", ".gitlab-ci") for part in rel_path.parts):
                ev_type = EvidenceType.CI
            elif rel_path.suffix.lower() in (".md", ".rst", ".txt", ".adoc"):
                ev_type = EvidenceType.DOCUMENTATION
            elif rel_path.suffix.lower() in (
                ".toml",
                ".yaml",
                ".yml",
                ".json",
                ".ini",
                ".cfg",
            ):
                ev_type = EvidenceType.CONFIGURATION

            ev_item = EvidenceItem(
                evidence_id=ev_id,
                path=rel_str,
                evidence_type=ev_type,
                content=excerpt_text,
                line_start=line_start,
                line_end=line_end,
                is_excerpt=True,
                relevance=1.0,
                reason=f"Repository file: {rel_str}",
            )
            evidence_items.append(ev_item)
            evidence_map[rel_str] = ev_id
            # Also register without leading ./ or with native slashes
            evidence_map[f"./{rel_str}"] = ev_id
            evidence_map[str(rel_path)] = ev_id

            block_tokens = estimate_tokens(format_file_block(rel_str, dump_content))
            block = FileContextBlock(
                relative_path=rel_str,
                content=dump_content,
                line_count=line_count,
                byte_count=byte_size,
                evidence_id=ev_id,
                estimated_tokens=block_tokens,
                is_lockfile_summary=is_lockfile,
            )
            file_blocks.append(block)
            full_text_parts.append(format_file_block(rel_str, dump_content))

        except Exception as exc:
            sep = "=" * 80
            err_block = (
                f"\n{sep}\nFILE: {rel_str}\n{sep}\n\n[ERROR READING FILE: {rel_str}] {exc}\n\n"
            )
            full_text_parts.append(err_block)

    full_text = "".join(full_text_parts)
    total_tokens = estimate_tokens(full_text)

    # Attempt to write context.md
    out_file: Path | None = None
    try:
        candidate_out = root / output_filename
        candidate_out.write_text(full_text, encoding="utf-8")
        out_file = candidate_out
    except (OSError, PermissionError):
        out_file = None

    # Split into TPM-safe chunks
    chunks = split_context_into_chunks(file_blocks, max_tokens_per_chunk=max_tokens_per_chunk)

    return RepoContextDump(
        output_path=out_file,
        file_blocks=file_blocks,
        chunks=chunks,
        total_files=len(file_blocks),
        total_tokens=total_tokens,
        total_lines=total_lines,
        redacted_files_count=redacted_files_count,
        total_redactions=total_redactions,
        full_text=full_text,
        evidence_items=evidence_items,
        evidence_map=evidence_map,
    )
