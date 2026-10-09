from __future__ import annotations

from erb.agents.ai_llm_engineering import AiLlmEngineeringAgent
from erb.agents.api_design import ApiDesignAgent
from erb.agents.architecture import ArchitectureAgent
from erb.agents.caching import CachingAgent
from erb.agents.code_quality import CodeQualityAgent
from erb.agents.data_architecture import DataArchitectureAgent
from erb.agents.dependency_security import DependencySecurityAgent
from erb.agents.developer_experience import DeveloperExperienceAgent
from erb.agents.devops import DevOpsAgent
from erb.agents.distributed_systems import DistributedSystemsAgent
from erb.agents.documentation import DocumentationAgent
from erb.agents.event_driven_systems import EventDrivenSystemsAgent
from erb.agents.frontend_engineering import FrontendEngineeringAgent
from erb.agents.infrastructure_cost import InfrastructureCostAgent
from erb.agents.maintainability import MaintainabilityAgent
from erb.agents.observability import ObservabilityAgent
from erb.agents.performance import PerformanceAgent
from erb.agents.portfolio_hiring import PortfolioHiringAgent
from erb.agents.product_engineering import ProductEngineeringAgent
from erb.agents.production_readiness import ProductionReadinessAgent
from erb.agents.registry import AgentRegistry
from erb.agents.reliability import ReliabilityAgent
from erb.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erb.agents.scalability import ScalabilityAgent
from erb.agents.security import SecurityAgent
from erb.agents.testing import TestingAgent
from erb.llm.provider import LLMProvider
from erb.llm.service import LLMService


def create_default_agent_registry(
    llm: LLMProvider | LLMService | None = None,
    *,
    llm_service: LLMService | None = None,
) -> AgentRegistry:
    provider = llm if llm is not None else llm_service
    return AgentRegistry(
        [
            RepositoryAnalystAgent(
                provider,
            ),
            ArchitectureAgent(
                provider,
            ),
            ApiDesignAgent(
                provider,
            ),
            CodeQualityAgent(
                provider,
            ),
            MaintainabilityAgent(
                provider,
            ),
            PerformanceAgent(
                provider,
            ),
            ScalabilityAgent(
                provider,
            ),
            ReliabilityAgent(
                provider,
            ),
            DistributedSystemsAgent(
                provider,
            ),
            EventDrivenSystemsAgent(
                provider,
            ),
            DataArchitectureAgent(
                provider,
            ),
            CachingAgent(
                provider,
            ),
            SecurityAgent(
                provider,
            ),
            DependencySecurityAgent(
                provider,
            ),
            TestingAgent(
                provider,
            ),
            ObservabilityAgent(
                provider,
            ),
            DevOpsAgent(
                provider,
            ),
            ProductionReadinessAgent(
                provider,
            ),
            InfrastructureCostAgent(
                provider,
            ),
            DocumentationAgent(
                provider,
            ),
            DeveloperExperienceAgent(
                provider,
            ),
            ProductEngineeringAgent(
                provider,
            ),
            FrontendEngineeringAgent(
                provider,
            ),
            AiLlmEngineeringAgent(
                provider,
            ),
            PortfolioHiringAgent(
                provider,
            ),
        ]
    )
