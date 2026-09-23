"""Backward-compatible import path for the canonical finding models."""

from erb.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)

__all__ = [
    "Finding",
    "FindingCategory",
    "FindingSeverity",
]
