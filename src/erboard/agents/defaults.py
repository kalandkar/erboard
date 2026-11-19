from __future__ import annotations

from erboard.agents.ai_llm_engineering import AiLlmEngineeringAgent
from erboard.agents.api_design import ApiDesignAgent
from erboard.agents.architecture import ArchitectureAgent
from erboard.agents.caching import CachingAgent
from erboard.agents.code_quality import CodeQualityAgent
from erboard.agents.data_architecture import DataArchitectureAgent
from erboard.agents.dependency_security import DependencySecurityAgent
from erboard.agents.developer_experience import DeveloperExperienceAgent
from erboard.agents.devops import DevOpsAgent
from erboard.agents.distributed_systems import DistributedSystemsAgent
from erboard.agents.documentation import DocumentationAgent
from erboard.agents.event_driven_systems import EventDrivenSystemsAgent
from erboard.agents.frontend_engineering import FrontendEngineeringAgent
from erboard.agents.hiring_signals import HiringSignalAgent
from erboard.agents.infrastructure_cost import InfrastructureCostAgent
from erboard.agents.maintainability import MaintainabilityAgent
from erboard.agents.observability import ObservabilityAgent
from erboard.agents.performance import PerformanceAgent
from erboard.agents.product_engineering import ProductEngineeringAgent
from erboard.agents.production_readiness import ProductionReadinessAgent
from erboard.agents.registry import AgentRegistry
from erboard.agents.reliability import ReliabilityAgent
from erboard.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erboard.agents.scalability import ScalabilityAgent
from erboard.agents.security import SecurityAgent
from erboard.agents.testing import TestingAgent
from erboard.llm.provider import LLMProvider
from erboard.llm.service import LLMService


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
            HiringSignalAgent(
                provider,
            ),
        ]
    )
