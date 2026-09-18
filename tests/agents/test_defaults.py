from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.llm.mock import MockLLMProvider
from erb.llm.service import LLMService


def test_default_registry_contains_repository_analyst() -> None:
    registry = create_default_agent_registry(
        LLMService(
            MockLLMProvider(),
        )
    )

    assert registry.names() == [
        "repository-analyst",
    ]
