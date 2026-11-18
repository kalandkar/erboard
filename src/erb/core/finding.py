"""Backward-compatible import path for the canonical finding models."""

from erb.core.findings import (
    EvidenceCitation,
    Finding,
    FindingCategory,
    FindingSeverity,
)

__all__ = [
    "EvidenceCitation",
    "Finding",
    "FindingCategory",
    "FindingSeverity",
]
