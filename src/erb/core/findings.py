from enum import StrEnum

from pydantic import BaseModel, Field


class FindingSeverity(StrEnum):
    """Severity assigned to an engineering finding."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class FindingCategory(StrEnum):
    """Engineering dimension associated with a finding."""

    ARCHITECTURE = "architecture"
    SECURITY = "security"
    PERFORMANCE = "performance"
    RELIABILITY = "reliability"
    SCALABILITY = "scalability"
    MAINTAINABILITY = "maintainability"
    TESTING = "testing"
    DOCUMENTATION = "documentation"
    OBSERVABILITY = "observability"
    CI_CD = "ci-cd"
    DEPENDENCIES = "dependencies"
    DATA = "data"
    API = "api"
    CODE_QUALITY = "code-quality"
    OPERATIONS = "operations"
    GENERAL = "general"


class EvidenceReference(BaseModel):
    """Reference to repository evidence supporting a finding."""

    source: str
    line_start: int | None = None
    line_end: int | None = None
    excerpt: str | None = None


class Finding(BaseModel):
    """A single evidence-backed engineering finding."""

    category: FindingCategory
    severity: FindingSeverity

    title: str = Field(min_length=1)
    description: str = Field(min_length=1)

    impact: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)

    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )

    evidence: list[EvidenceReference] = Field(
        default_factory=list,
    )
