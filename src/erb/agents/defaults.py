from erb.agents.architecture import ArchitectureAgent
from erb.agents.registry import AgentRegistry
from erb.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erb.llm.service import LLMService


def create_default_agent_registry(
    llm_service: LLMService,
) -> AgentRegistry:
    return AgentRegistry(
        [
            RepositoryAnalystAgent(
                llm_service,
            ),
            ArchitectureAgent(
                llm_service,
            ),
        ]
    )
