from enum import StrEnum


class ReviewProfile(StrEnum):
    FULL = "full"
    ARCHITECTURE = "architecture"
    SECURITY = "security"
    PERFORMANCE = "performance"
    RELIABILITY = "reliability"
    DATA_ARCHITECTURE = "data-architecture"
    CACHING = "caching"
    DEPENDENCY_SECURITY = "dependency-security"
    TESTING = "testing"
    OBSERVABILITY = "observability"
    DEVOPS = "devops"
    PRODUCTION_READINESS = "production-readiness"
    INFRASTRUCTURE_COST = "infrastructure-cost"
    DOCUMENTATION = "documentation"
    DEVELOPER_EXPERIENCE = "developer-experience"
    PRODUCT_ENGINEERING = "product-engineering"
    FRONTEND_ENGINEERING = "frontend-engineering"
    AI_LLM_ENGINEERING = "ai-llm-engineering"
    PORTFOLIO_HIRING = "portfolio-hiring"
    QUALITY = "quality"
