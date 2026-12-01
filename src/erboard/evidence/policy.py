from __future__ import annotations

from typing import Self

from pydantic import BaseModel, Field, model_validator

from erboard.evidence.budget import EvidenceProfile
from erboard.evidence.models import EvidenceType
from erboard.evidence.source_roles import SourceRole


class EvidencePolicy(BaseModel):
    """Controls what repository evidence an agent should receive."""

    evidence_types: set[EvidenceType] | None = None
    max_items: int | None = None

    source_roles: list[SourceRole] = Field(
        default_factory=lambda: [
            SourceRole.ENTRYPOINT,
            SourceRole.API,
            SourceRole.SERVICE,
            SourceRole.DATA,
            SourceRole.WORKER,
            SourceRole.GENERIC,
        ]
    )

    include_dependencies: bool = True
    include_infrastructure: bool = True
    include_ci: bool = True
    include_documentation: bool = True
    include_tests: bool = True
    include_configuration: bool = True

    max_files: int = 40
    max_file_size: int = 100_000

    max_source_lines: int = 120
    source_context_lines: int = 8

    profile: EvidenceProfile | None = None
    focus_terms: tuple[str, ...] = ()
    max_context_chars: int | None = 240_000
    max_non_source_chars_per_file: int = 20_000

    @model_validator(mode="after")
    def _sync_fields(self) -> Self:
        if self.max_items is not None:
            self.max_files = self.max_items
        if self.evidence_types is not None:
            self.include_dependencies = EvidenceType.DEPENDENCY in self.evidence_types
            self.include_infrastructure = EvidenceType.INFRASTRUCTURE in self.evidence_types
            self.include_ci = EvidenceType.CI in self.evidence_types
            self.include_documentation = EvidenceType.DOCUMENTATION in self.evidence_types
            self.include_tests = EvidenceType.TEST in self.evidence_types
            self.include_configuration = EvidenceType.CONFIGURATION in self.evidence_types
        return self

    def resolved_profile(self) -> EvidenceProfile:
        """Return explicit profile or derive a deterministic fallback from policy flags."""
        if self.profile is not None:
            return self.profile
        if SourceRole.TEST in self.source_roles:
            return EvidenceProfile.TESTING
        if self.include_ci and self.include_infrastructure and not self.include_documentation:
            return EvidenceProfile.OPS
        return EvidenceProfile.CODE
