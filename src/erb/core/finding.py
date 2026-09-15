from enum import StrEnum

from pydantic import BaseModel, Field


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class Priority(StrEnum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class Evidence(BaseModel):
    file: str
    line_start: int | None = None
    line_end: int | None = None
    observation: str


class Finding(BaseModel):
    id: str
    category: str

    severity: Severity
    priority: Priority

    confidence: float = Field(ge=0.0, le=1.0)

    title: str
    problem: str

    evidence: list[Evidence] = Field(default_factory=list)

    impact: str
    why_industry_cares: str
    recommendation: str

    tradeoffs: list[str] = Field(default_factory=list)

    effort: str | None = None

    false_positive_conditions: list[str] = Field(default_factory=list)
