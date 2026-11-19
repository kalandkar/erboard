from erboard.agents.defaults import (
    create_default_agent_registry,
)
from erboard.llm.mock import MockLLMProvider
from erboard.llm.service import LLMService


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
        "hiring-signals",
        "infrastructure-cost",
        "maintainability",
        "observability",
        "performance",
        "product-engineering",
        "production-readiness",
        "reliability",
        "repository-analyst",
        "scalability",
        "security",
        "testing",
    ]
