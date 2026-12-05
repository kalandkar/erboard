from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EvidenceType(StrEnum):
    SOURCE = "source"
    CONFIGURATION = "configuration"
    DEPENDENCY = "dependency"
    INFRASTRUCTURE = "infrastructure"
    CI = "ci"
    DOCUMENTATION = "documentation"
    TEST = "test"
    GIT = "git"
    METADATA = "metadata"


class EvidenceItem(BaseModel):
    evidence_id: str = Field(
        pattern=r"^ev-[0-9a-f]{16}$",
    )

    path: str
    evidence_type: EvidenceType

    content: str | None = None

    line_start: int | None = None
    line_end: int | None = None

    is_excerpt: bool = False

    relevance: float = Field(
        ge=0.0,
        le=1.0,
    )

    reason: str


class EvidenceCitation(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence_id: str
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _normalize_line_bounds(self) -> Self:
        if (
            self.line_start is not None
            and self.line_end is not None
            and self.line_start > self.line_end
        ):
            start, end = self.line_end, self.line_start
            object.__setattr__(self, "line_start", start)
            object.__setattr__(self, "line_end", end)
        return self


class ContributorAttribution(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    email: str = ""
    ownership_percentage: float = 100.0
    lines_owned: int = 0
    commit_count: int = 1
    latest_commit_sha: str | None = None
    latest_commit_date: str | None = None


class ResolvedEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence_id: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    location: str
    role: str | None = None
    excerpt: str | None = None
    is_excerpt: bool = False
    contributors: list[ContributorAttribution] = Field(default_factory=list)


class EvidenceContext(BaseModel):
    repository_name: str
    repository_path: str

    items: list[EvidenceItem] = Field(
        default_factory=list,
    )

    total_items: int = 0
    total_characters: int = 0

    warnings: list[str] = Field(
        default_factory=list,
    )
