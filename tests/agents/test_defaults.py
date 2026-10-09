from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.llm.mock import MockLLMProvider
from erb.llm.service import LLMService


def test_default_registry_contains_review_agents() -> None:
    registry = create_default_agent_registry(
        LLMService(
            MockLLMProvider(),
        )
    )

    assert registry.names() == [
        "ai-llm-engineering",
        "api-design",
        "architecture",
        "caching",
        "code-quality",
        "data-architecture",
        "dependency-security",
        "developer-experience",
        "devops",
        "distributed-systems",
        "documentation",
        "event-driven-systems",
        "frontend-engineering",
        "infrastructure-cost",
        "maintainability",
        "observability",
        "performance",
        "portfolio-hiring",
        "product-engineering",
        "production-readiness",
        "reliability",
        "repository-analyst",
        "scalability",
        "security",
        "testing",
    ]
