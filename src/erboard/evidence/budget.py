from __future__ import annotations

import math
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from erboard.evidence.models import EvidenceType
from erboard.evidence.source_roles import SourceRole


class EvidenceProfile(StrEnum):
    """Named evidence allocation profiles for specialist review agents."""

    CODE = "code"
    TESTING = "testing"
    DOCS = "docs"
    OPS = "ops"
    BASELINE = "baseline"


PROFILE_BUDGETS: dict[
    EvidenceProfile,
    tuple[dict[EvidenceType, float], dict[EvidenceType, float]],
] = {
    EvidenceProfile.CODE: (
        {EvidenceType.SOURCE: 0.60},
        {
            EvidenceType.TEST: 0.15,
            EvidenceType.DOCUMENTATION: 0.10,
            EvidenceType.CONFIGURATION: 0.12,
            EvidenceType.CI: 0.08,
            EvidenceType.INFRASTRUCTURE: 0.10,
            EvidenceType.DEPENDENCY: 0.08,
        },
    ),
    EvidenceProfile.TESTING: (
        {
            EvidenceType.TEST: 0.40,
            EvidenceType.SOURCE: 0.40,
        },
        {
            EvidenceType.DOCUMENTATION: 0.05,
            EvidenceType.CI: 0.10,
            EvidenceType.CONFIGURATION: 0.10,
            EvidenceType.INFRASTRUCTURE: 0.05,
            EvidenceType.DEPENDENCY: 0.05,
        },
    ),
    EvidenceProfile.DOCS: (
        {
            EvidenceType.DOCUMENTATION: 0.40,
            EvidenceType.SOURCE: 0.30,
            EvidenceType.CONFIGURATION: 0.10,
        },
        {
            EvidenceType.CI: 0.08,
            EvidenceType.TEST: 0.10,
            EvidenceType.INFRASTRUCTURE: 0.10,
            EvidenceType.DEPENDENCY: 0.05,
        },
    ),
    EvidenceProfile.OPS: (
        {
            EvidenceType.CI: 0.20,
            EvidenceType.INFRASTRUCTURE: 0.20,
            EvidenceType.DEPENDENCY: 0.10,
            EvidenceType.SOURCE: 0.20,
        },
        {
            EvidenceType.DOCUMENTATION: 0.10,
            EvidenceType.TEST: 0.10,
            EvidenceType.CONFIGURATION: 0.15,
        },
    ),
    EvidenceProfile.BASELINE: (
        {
            EvidenceType.SOURCE: 0.40,
            EvidenceType.DOCUMENTATION: 0.10,
            EvidenceType.DEPENDENCY: 0.05,
        },
        {
            EvidenceType.CI: 0.10,
            EvidenceType.TEST: 0.15,
            EvidenceType.CONFIGURATION: 0.12,
            EvidenceType.INFRASTRUCTURE: 0.10,
        },
    ),
}

NON_SOURCE_CHAR_SHARE: dict[EvidenceProfile, float] = {
    EvidenceProfile.CODE: 0.40,
    EvidenceProfile.BASELINE: 0.50,
    EvidenceProfile.TESTING: 0.65,
    EvidenceProfile.DOCS: 0.70,
    EvidenceProfile.OPS: 0.70,
}

ROUND_ROBIN_ORDER: tuple[EvidenceType, ...] = (
    EvidenceType.CONFIGURATION,
    EvidenceType.INFRASTRUCTURE,
    EvidenceType.DEPENDENCY,
    EvidenceType.CI,
    EvidenceType.DOCUMENTATION,
    EvidenceType.TEST,
)

SPILLOVER_ORDER: tuple[EvidenceType, ...] = (
    EvidenceType.SOURCE,
    EvidenceType.CONFIGURATION,
    EvidenceType.INFRASTRUCTURE,
    EvidenceType.DEPENDENCY,
    EvidenceType.CI,
    EvidenceType.DOCUMENTATION,
    EvidenceType.TEST,
)


class Candidate(BaseModel):
    """Scored repository file candidate for budgeted evidence selection."""

    model_config = ConfigDict(frozen=True)

    path: str
    evidence_type: EvidenceType
    score: float
    reason: str = ""
    source_role: SourceRole | None = None


def _slot_quota(fraction: float, max_files: int) -> int:
    if fraction <= 0.0 or max_files <= 0:
        return 0
    return max(1, math.ceil(fraction * max_files))


def plan_selection(
    candidates: list[Candidate],
    *,
    profile: EvidenceProfile,
    max_files: int,
    reserve: int = 12,
) -> list[Candidate]:
    """Plan deterministic budgeted selection with floors, round-robin ceilings, and reserve."""
    if max_files <= 0 or not candidates:
        return []

    effective_reserve = max(0, reserve)
    pools: dict[EvidenceType, list[Candidate]] = {t: [] for t in EvidenceType}
    for candidate in candidates:
        pools[candidate.evidence_type].append(candidate)

    for pool in pools.values():
        pool.sort(key=lambda c: (-c.score, c.path))

    cursors: dict[EvidenceType, int] = {t: 0 for t in EvidenceType}
    plan: list[Candidate] = []

    floors, ceilings = PROFILE_BUDGETS[profile]

    # Step 1: Allocate floors, processing SOURCE first so SOURCE is never starved.
    floor_types: list[EvidenceType] = []
    if EvidenceType.SOURCE in floors:
        floor_types.append(EvidenceType.SOURCE)
    for ev_type in SPILLOVER_ORDER:
        if ev_type in floors and ev_type is not EvidenceType.SOURCE:
            floor_types.append(ev_type)

    for ev_type in floor_types:
        if len(plan) >= max_files:
            break
        target = min(_slot_quota(floors[ev_type], max_files), max_files - len(plan))
        pool = pools[ev_type]
        take = min(target, len(pool) - cursors[ev_type])
        if take > 0:
            plan.extend(pool[cursors[ev_type] : cursors[ev_type] + take])
            cursors[ev_type] += take

    # Step 2: Fill remaining primary slots via round-robin across enabled ceiling types.
    caps = {
        ev_type: _slot_quota(ceilings[ev_type], max_files)
        for ev_type in ROUND_ROBIN_ORDER
        if ev_type in ceilings
    }

    while len(plan) < max_files:
        progressed = False
        for ev_type in ROUND_ROBIN_ORDER:
            if len(plan) >= max_files:
                break
            cap = caps.get(ev_type, 0)
            pool = pools[ev_type]
            if cursors[ev_type] < cap and cursors[ev_type] < len(pool):
                plan.append(pool[cursors[ev_type]])
                cursors[ev_type] += 1
                progressed = True
        if not progressed:
            break

    # Step 3: Spillover into remaining primary slots plus reserve tail in deterministic order.
    total_cap = max_files + effective_reserve
    for ev_type in SPILLOVER_ORDER:
        if len(plan) >= total_cap:
            break
        pool = pools[ev_type]
        remaining_slots = total_cap - len(plan)
        available = len(pool) - cursors[ev_type]
        take = min(remaining_slots, available)
        if take > 0:
            plan.extend(pool[cursors[ev_type] : cursors[ev_type] + take])
            cursors[ev_type] += take

    return plan
