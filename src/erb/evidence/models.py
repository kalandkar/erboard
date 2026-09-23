from enum import StrEnum

from pydantic import BaseModel, Field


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
