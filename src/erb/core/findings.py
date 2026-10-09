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
    PORTFOLIO_HIRING = "portfolio_hiring"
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
        if value == "portfolio-hiring":
            return cls.PORTFOLIO_HIRING
        if value == "distributed_systems":
            return cls.DISTRIBUTED_SYSTEMS
        if value == "event_driven_systems":
            return cls.EVENT_DRIVEN_SYSTEMS
        return super()._missing_(value)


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
