from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from erboard.evidence.models import EvidenceType
from erboard.evidence.source_roles import SourceRole

PATH_TOKEN_RE = re.compile(r"[/_\-.]+")

ENTRYPOINT_STEMS: frozenset[str] = frozenset(
    {
        "main",
        "app",
        "cli",
        "server",
        "__main__",
        "index",
        "init",
        "router",
        "urls",
        "wsgi",
        "asgi",
    }
)

ROLE_WEIGHT: dict[SourceRole, float] = {
    SourceRole.ENTRYPOINT: 1.0,
    SourceRole.API: 0.85,
    SourceRole.SERVICE: 0.75,
    SourceRole.DATA: 0.65,
    SourceRole.WORKER: 0.60,
    SourceRole.CONFIGURATION: 0.50,
    SourceRole.INFRASTRUCTURE: 0.50,
    SourceRole.TEST: 0.40,
    SourceRole.GENERIC: 0.30,
}

_PRIMARY_MANIFEST_NAMES: frozenset[str] = frozenset(
    {
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
    }
)

_PRIMARY_INFRA_NAMES: frozenset[str] = frozenset(
    {
        "Dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
        "install.sh",
        "install.ps1",
    }
)


def tokenize_path(path: str) -> set[str]:
    """Split a repository-relative path into lowercased tokens plus file stem."""
    p = Path(path)
    raw_tokens = [tok for tok in PATH_TOKEN_RE.split(path.lower()) if tok]
    tokens = set(raw_tokens)
    if p.stem:
        tokens.add(p.stem.lower())
    return tokens


def _term_variants(term: str) -> set[str]:
    """Build exact and inflectional token variants for a focus term."""
    variants = {
        term,
        f"{term}s",
        f"{term}es",
        f"{term}ed",
        f"{term}ing",
        f"{term}er",
        f"{term}ers",
    }
    if term.endswith("y") and len(term) >= 3:
        variants.update(
            {
                f"{term[:-1]}ies",
                f"{term[:-1]}ied",
                f"{term[:-1]}ying",
            }
        )
    if term.endswith("e") and len(term) >= 3:
        variants.update(
            {
                f"{term[:-1]}ing",
                f"{term[:-1]}ed",
                f"{term[:-1]}ion",
                f"{term[:-1]}ions",
                f"{term[:-1]}or",
                f"{term[:-1]}ors",
            }
        )
    if len(term) >= 3 and term[-1] not in "aeiouy":
        doubled = f"{term}{term[-1]}"
        variants.update(
            {
                f"{doubled}ing",
                f"{doubled}ed",
                f"{doubled}er",
                f"{doubled}ers",
            }
        )
    return variants


def _token_matches_focus_term(tokens: set[str], raw_term: str) -> bool:
    """Match a focus term against path tokens without substring or short-prefix collisions."""
    term = raw_term.strip().lower()
    if not term:
        return False

    if tokens & _term_variants(term):
        return True

    if len(term) >= 5:
        return any(tok.startswith(term) for tok in tokens)

    return False


def score_candidate(
    path: str,
    evidence_type: EvidenceType,
    *,
    source_role: SourceRole | None = None,
    allowed_source_roles: Sequence[SourceRole] | None = None,
    focus_terms: tuple[str, ...] = (),
) -> float:
    """Compute a deterministic, stack-neutral priority score for a repository candidate."""
    _ = allowed_source_roles
    p = Path(path)
    parts = p.parts
    score = 0.0

    # 1. Depth bias: slightly prefer shallower files.
    if parts:
        score -= 0.04 * (len(parts) - 1)

    # 2. Entrypoint boost and 3. Source role weight.
    if evidence_type == EvidenceType.SOURCE:
        if p.stem.lower() in ENTRYPOINT_STEMS:
            score += 0.9
        role = source_role if source_role is not None else SourceRole.GENERIC
        score += ROLE_WEIGHT.get(role, 0.30)

    # 4. Token-boundary focus_terms boost (capped at 1.5).
    if focus_terms:
        tokens = tokenize_path(path)
        seen_terms: set[str] = set()
        match_count = 0
        for raw_term in focus_terms:
            norm = raw_term.strip().lower()
            if not norm or norm in seen_terms:
                continue
            seen_terms.add(norm)
            if _token_matches_focus_term(tokens, norm):
                match_count += 1
        score += min(1.5, 0.55 * match_count)

    # 5. Type-specific tie-breakers.
    if evidence_type == EvidenceType.DOCUMENTATION:
        name_upper = p.name.upper()
        stem_upper = p.stem.upper()
        if name_upper.startswith("README"):
            score += 1.0
        elif stem_upper in {"CONTRIBUTING", "HACKING"}:
            score += 0.6
        if len(parts) == 1:
            score += 0.4
    elif evidence_type == EvidenceType.TEST:
        tokens = tokenize_path(path)
        if p.name == "conftest.py":
            score += 0.3
        if "integration" in tokens or "e2e" in tokens:
            score += 0.25
    elif evidence_type == EvidenceType.INFRASTRUCTURE:
        if p.name in _PRIMARY_INFRA_NAMES:
            score += 0.5
    elif evidence_type == EvidenceType.DEPENDENCY:
        if p.name in _PRIMARY_MANIFEST_NAMES:
            score += 0.6

    return round(score, 6)


def normalize_relevance(score: float) -> float:
    """Normalize a candidate score cleanly into [0.1, 1.0] for EvidenceItem.relevance."""
    return round(max(0.1, min(1.0, 0.25 + score * 0.25)), 2)
