from __future__ import annotations

import pytest

from erb.agents.architecture.agent import ArchitectureAgent
from erb.agents.registry import AgentRegistry
from erb.agents.repository_analyst.agent import RepositoryAnalystAgent
from erb.review.dependencies import AgentDependencyResolver
from erb.review.profile_resolver import ReviewProfileResolver
from erb.review.profiles import ReviewProfile


def test_profile_resolver_full() -> None:
    repo_analyst = RepositoryAnalystAgent()
    architecture = ArchitectureAgent()
    registry = AgentRegistry([repo_analyst, architecture])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.FULL)

    assert requested == ["repository-analyst", "architecture"]


def test_profile_resolver_architecture() -> None:
    repo_analyst = RepositoryAnalystAgent()
    architecture = ArchitectureAgent()
    registry = AgentRegistry([repo_analyst, architecture])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.ARCHITECTURE)

    assert requested == ["architecture"]


def test_profile_resolver_performance() -> None:
    from erb.agents.performance.agent import PerformanceAgent

    repo_analyst = RepositoryAnalystAgent()
    performance = PerformanceAgent()
    registry = AgentRegistry([repo_analyst, performance])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PERFORMANCE)

    assert requested == ["performance"]


def test_profile_resolver_reliability() -> None:
    from erb.agents.reliability.agent import ReliabilityAgent

    repo_analyst = RepositoryAnalystAgent()
    reliability = ReliabilityAgent()
    registry = AgentRegistry([repo_analyst, reliability])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.RELIABILITY)

    assert requested == ["reliability"]


def test_profile_resolver_data_architecture() -> None:
    from erb.agents.data_architecture.agent import DataArchitectureAgent

    repo_analyst = RepositoryAnalystAgent()
    data_arch = DataArchitectureAgent()
    registry = AgentRegistry([repo_analyst, data_arch])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DATA_ARCHITECTURE)

    assert requested == ["data-architecture"]


def test_profile_resolver_caching() -> None:
    from erb.agents.caching.agent import CachingAgent

    repo_analyst = RepositoryAnalystAgent()
    caching = CachingAgent()
    registry = AgentRegistry([repo_analyst, caching])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.CACHING)

    assert requested == ["caching"]


def test_profile_resolver_security() -> None:
    from erb.agents.security.agent import SecurityAgent

    repo_analyst = RepositoryAnalystAgent()
    security = SecurityAgent()
    registry = AgentRegistry([repo_analyst, security])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.SECURITY)

    assert requested == ["security"]


def test_profile_resolver_dependency_security() -> None:
    from erb.agents.dependency_security.agent import DependencySecurityAgent

    repo_analyst = RepositoryAnalystAgent()
    dep_sec = DependencySecurityAgent()
    registry = AgentRegistry([repo_analyst, dep_sec])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DEPENDENCY_SECURITY)

    assert requested == ["dependency-security"]


def test_profile_resolver_testing() -> None:
    from erb.agents.testing.agent import TestingAgent

    repo_analyst = RepositoryAnalystAgent()
    testing = TestingAgent()
    registry = AgentRegistry([repo_analyst, testing])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.TESTING)

    assert requested == ["testing"]


def test_profile_resolver_observability() -> None:
    from erb.agents.observability.agent import ObservabilityAgent

    repo_analyst = RepositoryAnalystAgent()
    observability = ObservabilityAgent()
    registry = AgentRegistry([repo_analyst, observability])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.OBSERVABILITY)

    assert requested == ["observability"]


def test_profile_resolver_devops() -> None:
    from erb.agents.devops.agent import DevOpsAgent

    repo_analyst = RepositoryAnalystAgent()
    devops = DevOpsAgent()
    registry = AgentRegistry([repo_analyst, devops])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DEVOPS)

    assert requested == ["devops"]


def test_profile_resolver_production_readiness() -> None:
    from erb.agents.production_readiness.agent import ProductionReadinessAgent

    repo_analyst = RepositoryAnalystAgent()
    production_readiness = ProductionReadinessAgent()
    registry = AgentRegistry([repo_analyst, production_readiness])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PRODUCTION_READINESS)

    assert requested == ["production-readiness"]


def test_profile_resolver_infrastructure_cost() -> None:
    from erb.agents.infrastructure_cost.agent import InfrastructureCostAgent

    repo_analyst = RepositoryAnalystAgent()
    infrastructure_cost = InfrastructureCostAgent()
    registry = AgentRegistry([repo_analyst, infrastructure_cost])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.INFRASTRUCTURE_COST)

    assert requested == ["infrastructure-cost"]


def test_profile_resolver_documentation() -> None:
    from erb.agents.documentation.agent import DocumentationAgent

    repo_analyst = RepositoryAnalystAgent()
    documentation = DocumentationAgent()
    registry = AgentRegistry([repo_analyst, documentation])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DOCUMENTATION)

    assert requested == ["documentation"]


def test_profile_resolver_developer_experience() -> None:
    from erb.agents.developer_experience.agent import DeveloperExperienceAgent

    repo_analyst = RepositoryAnalystAgent()
    dev_exp = DeveloperExperienceAgent()
    registry = AgentRegistry([repo_analyst, dev_exp])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DEVELOPER_EXPERIENCE)

    assert requested == ["developer-experience"]


def test_profile_resolver_product_engineering() -> None:
    from erb.agents.product_engineering.agent import ProductEngineeringAgent

    repo_analyst = RepositoryAnalystAgent()
    prod_eng = ProductEngineeringAgent()
    registry = AgentRegistry([repo_analyst, prod_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PRODUCT_ENGINEERING)

    assert requested == ["product-engineering"]


def test_profile_resolver_frontend_engineering() -> None:
    from erb.agents.frontend_engineering.agent import FrontendEngineeringAgent

    repo_analyst = RepositoryAnalystAgent()
    fe_eng = FrontendEngineeringAgent()
    registry = AgentRegistry([repo_analyst, fe_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.FRONTEND_ENGINEERING)

    assert requested == ["frontend-engineering"]


def test_profile_resolver_ai_llm_engineering() -> None:
    from erb.agents.ai_llm_engineering.agent import AiLlmEngineeringAgent

    repo_analyst = RepositoryAnalystAgent()
    ai_eng = AiLlmEngineeringAgent()
    registry = AgentRegistry([repo_analyst, ai_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.AI_LLM_ENGINEERING)

    assert requested == ["ai-llm-engineering"]


def test_profile_resolver_portfolio_hiring() -> None:
    from erb.agents.portfolio_hiring.agent import PortfolioHiringAgent

    repo_analyst = RepositoryAnalystAgent()
    port_eng = PortfolioHiringAgent()
    registry = AgentRegistry([repo_analyst, port_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PORTFOLIO_HIRING)

    assert requested == ["portfolio-hiring"]


def test_profile_resolver_unsupported_profile() -> None:
    registry = AgentRegistry()
    resolver = ReviewProfileResolver(registry)

    with pytest.raises(
        ValueError,
        match="Review profile 'quality' is not available yet.",
    ):
        resolver.resolve(ReviewProfile.QUALITY)


def test_profile_resolver_integrates_with_dependency_resolver() -> None:
    repo_analyst = RepositoryAnalystAgent()
    architecture = ArchitectureAgent()
    registry = AgentRegistry([repo_analyst, architecture])

    profile_resolver = ReviewProfileResolver(registry)
    requested_names = profile_resolver.resolve(ReviewProfile.ARCHITECTURE)

    assert requested_names == ["architecture"]

    dependency_resolver = AgentDependencyResolver(registry.all())
    execution_plan = dependency_resolver.resolve(requested_names)

    # Dependency resolver must expand dependencies and order repository-analyst before architecture
    assert [agent.name for agent in execution_plan] == [
        "repository-analyst",
        "architecture",
    ]
