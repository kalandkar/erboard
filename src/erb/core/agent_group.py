from enum import StrEnum


class AgentGroup(StrEnum):
    FOUNDATION = "foundation"
    ARCHITECTURE = "architecture"
    PERFORMANCE = "performance"
    SECURITY = "security"
    RELIABILITY = "reliability"
    QUALITY = "quality"
    OPERATIONS = "operations"
    DOCUMENTATION = "documentation"
    DATA_ARCHITECTURE = "data-architecture"
    CACHING = "caching"
    DEPENDENCY_SECURITY = "dependency-security"
    TESTING = "testing"
    OBSERVABILITY = "observability"
    DEVOPS = "devops"
    PRODUCTION_READINESS = "production-readiness"
    INFRASTRUCTURE_COST = "infrastructure-cost"
    DEVELOPER_EXPERIENCE = "developer-experience"
    PRODUCT_ENGINEERING = "product-engineering"
    FRONTEND_ENGINEERING = "frontend-engineering"
    AI_LLM_ENGINEERING = "ai-llm-engineering"
