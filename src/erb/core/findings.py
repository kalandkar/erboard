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
    DEVOPS = "devops"
    PRODUCTION_READINESS = "production_readiness"
    INFRASTRUCTURE_COST = "infrastructure_cost"
    DEVELOPER_EXPERIENCE = "developer_experience"
    PRODUCT_ENGINEERING = "product_engineering"
    FRONTEND_ENGINEERING = "frontend_engineering"
    AI_LLM_ENGINEERING = "ai_llm_engineering"
    HIRING_SIGNALS = "hiring_signals"
    CI_CD = "ci-cd"
    DEPENDENCIES = "dependencies"
    DEPENDENCY_SECURITY = "dependency-security"
    DATA = "data"
    DATA_ARCHITECTURE = "data-architecture"
    CACHING = "caching"
    API = "api"
    CODE_QUALITY = "code-quality"
    DISTRIBUTED_SYSTEMS = "distributed-systems"
    EVENT_DRIVEN_SYSTEMS = "event-driven-systems"
    OPERATIONS = "operations"
    GENERAL = "general"

    @classmethod
    def _missing_(cls, value: object):
        if value == "production-readiness":
            return cls.PRODUCTION_READINESS
        if value == "infrastructure-cost":
            return cls.INFRASTRUCTURE_COST
        if value == "developer-experience":
            return cls.DEVELOPER_EXPERIENCE
        if value == "product-engineering":
            return cls.PRODUCT_ENGINEERING
        if value == "frontend-engineering":
            return cls.FRONTEND_ENGINEERING
        if value == "ai-llm-engineering":
            return cls.AI_LLM_ENGINEERING
        if value in ("hiring-signals", "hiring_signals"):
            return cls.HIRING_SIGNALS
        if value == "distributed_systems":
            return cls.DISTRIBUTED_SYSTEMS
        if value == "event_driven_systems":
            return cls.EVENT_DRIVEN_SYSTEMS
        return super()._missing_(value)


class FindingPriority(StrEnum):
    """Urgency assigned to a finding, derived from severity and confidence."""

    P0 = "p0"
    P1 = "p1"
    P2 = "p2"
    P3 = "p3"

    @classmethod
    def _missing_(cls, value: object):
        if isinstance(value, str):
            val_lower = value.strip().lower()
            for member in cls:
                if member.value == val_lower or member.name.lower() == val_lower:
                    return member
        return super()._missing_(value)


def derive_priority(
    severity: FindingSeverity | str,
    confidence: float,
) -> FindingPriority:
    """Derive finding priority from severity and confidence deterministically.

    Severity represents engineering impact; confidence represents evidence strength.
    A critical issue with weak confidence should not automatically become top priority (P0).
    Likewise, an actionable medium issue with high confidence can be prioritized appropriately.
    """
    if isinstance(severity, str) and not isinstance(severity, FindingSeverity):
        try:
            severity = FindingSeverity(severity.lower())
        except ValueError:
            severity = FindingSeverity.MEDIUM

    conf = max(0.0, min(1.0, float(confidence)))

    if severity == FindingSeverity.CRITICAL:
        if conf >= 0.8:
            return FindingPriority.P0
        if conf >= 0.5:
            return FindingPriority.P1
        return FindingPriority.P2

    if severity == FindingSeverity.HIGH:
        if conf >= 0.8:
            return FindingPriority.P1
        if conf >= 0.5:
            return FindingPriority.P2
        return FindingPriority.P3

    if severity == FindingSeverity.MEDIUM:
        if conf >= 0.8:
            return FindingPriority.P2
        return FindingPriority.P3

    # LOW or INFO
    return FindingPriority.P3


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

    evidence_ids: list[str] = Field(
        min_length=1,
    )

    @property
    def priority(self) -> FindingPriority:
        """Derived priority based on severity and confidence."""
        return derive_priority(self.severity, self.confidence)
