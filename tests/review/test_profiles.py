from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.architecture.agent import ArchitectureAgent
from erboard.agents.registry import AgentRegistry
from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.profile_resolver import ReviewProfileResolver
from erboard.review.profiles import ReviewProfile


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
    from erboard.agents.performance.agent import PerformanceAgent

    repo_analyst = RepositoryAnalystAgent()
    performance = PerformanceAgent()
    registry = AgentRegistry([repo_analyst, performance])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PERFORMANCE)

    assert requested == ["performance"]


def test_profile_resolver_reliability() -> None:
    from erboard.agents.reliability.agent import ReliabilityAgent

    repo_analyst = RepositoryAnalystAgent()
    reliability = ReliabilityAgent()
    registry = AgentRegistry([repo_analyst, reliability])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.RELIABILITY)

    assert requested == ["reliability"]


def test_profile_resolver_data_architecture() -> None:
    from erboard.agents.data_architecture.agent import DataArchitectureAgent

    repo_analyst = RepositoryAnalystAgent()
    data_arch = DataArchitectureAgent()
    registry = AgentRegistry([repo_analyst, data_arch])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DATA_ARCHITECTURE)

    assert requested == ["data-architecture"]


def test_profile_resolver_caching() -> None:
    from erboard.agents.caching.agent import CachingAgent

    repo_analyst = RepositoryAnalystAgent()
    caching = CachingAgent()
    registry = AgentRegistry([repo_analyst, caching])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.CACHING)

    assert requested == ["caching"]


def test_profile_resolver_security() -> None:
    from erboard.agents.security.agent import SecurityAgent

    repo_analyst = RepositoryAnalystAgent()
    security = SecurityAgent()
    registry = AgentRegistry([repo_analyst, security])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.SECURITY)

    assert requested == ["security"]


def test_profile_resolver_dependency_security() -> None:
    from erboard.agents.dependency_security.agent import DependencySecurityAgent

    repo_analyst = RepositoryAnalystAgent()
    dep_sec = DependencySecurityAgent()
    registry = AgentRegistry([repo_analyst, dep_sec])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DEPENDENCY_SECURITY)

    assert requested == ["dependency-security"]


def test_profile_resolver_testing() -> None:
    from erboard.agents.testing.agent import TestingAgent

    repo_analyst = RepositoryAnalystAgent()
    testing = TestingAgent()
    registry = AgentRegistry([repo_analyst, testing])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.TESTING)

    assert requested == ["testing"]


def test_profile_resolver_observability() -> None:
    from erboard.agents.observability.agent import ObservabilityAgent

    repo_analyst = RepositoryAnalystAgent()
    observability = ObservabilityAgent()
    registry = AgentRegistry([repo_analyst, observability])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.OBSERVABILITY)

    assert requested == ["observability"]


def test_profile_resolver_devops() -> None:
    from erboard.agents.devops.agent import DevOpsAgent

    repo_analyst = RepositoryAnalystAgent()
    devops = DevOpsAgent()
    registry = AgentRegistry([repo_analyst, devops])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DEVOPS)

    assert requested == ["devops"]


def test_profile_resolver_production_readiness() -> None:
    from erboard.agents.production_readiness.agent import ProductionReadinessAgent

    repo_analyst = RepositoryAnalystAgent()
    production_readiness = ProductionReadinessAgent()
    registry = AgentRegistry([repo_analyst, production_readiness])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PRODUCTION_READINESS)

    assert requested == ["production-readiness"]


def test_profile_resolver_infrastructure_cost() -> None:
    from erboard.agents.infrastructure_cost.agent import InfrastructureCostAgent

    repo_analyst = RepositoryAnalystAgent()
    infrastructure_cost = InfrastructureCostAgent()
    registry = AgentRegistry([repo_analyst, infrastructure_cost])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.INFRASTRUCTURE_COST)

    assert requested == ["infrastructure-cost"]


def test_profile_resolver_documentation() -> None:
    from erboard.agents.documentation.agent import DocumentationAgent

    repo_analyst = RepositoryAnalystAgent()
    documentation = DocumentationAgent()
    registry = AgentRegistry([repo_analyst, documentation])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DOCUMENTATION)

    assert requested == ["documentation"]


def test_profile_resolver_developer_experience() -> None:
    from erboard.agents.developer_experience.agent import DeveloperExperienceAgent

    repo_analyst = RepositoryAnalystAgent()
    dev_exp = DeveloperExperienceAgent()
    registry = AgentRegistry([repo_analyst, dev_exp])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.DEVELOPER_EXPERIENCE)

    assert requested == ["developer-experience"]


def test_profile_resolver_product_engineering() -> None:
    from erboard.agents.product_engineering.agent import ProductEngineeringAgent

    repo_analyst = RepositoryAnalystAgent()
    prod_eng = ProductEngineeringAgent()
    registry = AgentRegistry([repo_analyst, prod_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.PRODUCT_ENGINEERING)

    assert requested == ["product-engineering"]


def test_profile_resolver_frontend_engineering() -> None:
    from erboard.agents.frontend_engineering.agent import FrontendEngineeringAgent

    repo_analyst = RepositoryAnalystAgent()
    fe_eng = FrontendEngineeringAgent()
    registry = AgentRegistry([repo_analyst, fe_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.FRONTEND_ENGINEERING)

    assert requested == ["frontend-engineering"]


def test_profile_resolver_ai_llm_engineering() -> None:
    from erboard.agents.ai_llm_engineering.agent import AiLlmEngineeringAgent

    repo_analyst = RepositoryAnalystAgent()
    ai_eng = AiLlmEngineeringAgent()
    registry = AgentRegistry([repo_analyst, ai_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.AI_LLM_ENGINEERING)

    assert requested == ["ai-llm-engineering"]


def test_profile_resolver_hiring_signals() -> None:
    from erboard.agents.hiring_signals.agent import HiringSignalAgent

    repo_analyst = RepositoryAnalystAgent()
    port_eng = HiringSignalAgent()
    registry = AgentRegistry([repo_analyst, port_eng])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.HIRING_SIGNALS)

    assert requested == ["repository-analyst", "hiring-signals"]


def test_profile_resolver_full_excludes_hiring_signals() -> None:
    from erboard.agents.defaults import create_default_agent_registry

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.FULL)

    assert "hiring-signals" not in requested
    assert "portfolio-hiring" not in requested
    assert len(requested) == 24


def test_context_selector_unconditionally_excludes_hiring_signals(tmp_path: Path) -> None:
    from erboard.agents.defaults import create_default_agent_registry
    from erboard.repository.application_context import ApplicationContext
    from erboard.repository.intelligence import RepositoryIntelligence
    from erboard.review.agent_config import AgentConfig
    from erboard.review.context_selector import ContextAgentSelector

    registry = create_default_agent_registry()
    config = AgentConfig(always_include=["repository-analyst", "hiring-signals", "architecture"])
    selector = ContextAgentSelector(config)
    intelligence = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
    )

    selected = selector.select(intelligence, registry=registry)
    assert "hiring-signals" not in selected
    assert "portfolio-hiring" not in selected
    assert "architecture" in selected
    assert "repository-analyst" in selected


def test_profile_resolver_unsupported_profile() -> None:
    registry = AgentRegistry()
    resolver = ReviewProfileResolver(registry)

    with pytest.raises(
        ValueError,
        match="Review profile 'unsupported' is not available yet.",
    ):
        resolver.resolve("unsupported")  # type: ignore[arg-type]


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


def test_profile_resolver_quality_selection() -> None:
    from erboard.agents.api_design.agent import ApiDesignAgent
    from erboard.agents.code_quality.agent import CodeQualityAgent
    from erboard.agents.maintainability.agent import MaintainabilityAgent

    repo_analyst = RepositoryAnalystAgent()
    architecture = ArchitectureAgent()
    code_quality = CodeQualityAgent()
    maintainability = MaintainabilityAgent()
    api_design = ApiDesignAgent()

    registry = AgentRegistry(
        [
            repo_analyst,
            architecture,
            code_quality,
            maintainability,
            api_design,
        ]
    )

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.QUALITY)

    assert requested == [
        "architecture",
        "code-quality",
        "maintainability",
        "api-design",
    ]

    quality_agents = resolver.resolve_profile(ReviewProfile.QUALITY)
    assert [agent.name for agent in quality_agents] == [
        "repository-analyst",
        "architecture",
        "code-quality",
        "maintainability",
        "api-design",
    ]


def test_profile_resolver_quality_isolation_from_full_registry() -> None:
    from erboard.agents.defaults import create_default_agent_registry

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)

    quality_agents = resolver.resolve_profile(ReviewProfile.QUALITY)
    names = {agent.name for agent in quality_agents}

    # Core QUALITY agents + shared dependency
    assert names == {
        "repository-analyst",
        "architecture",
        "code-quality",
        "maintainability",
        "api-design",
    }

    # Verify specialized disciplines are isolated and NOT included
    excluded_disciplines = [
        "performance",
        "scalability",
        "reliability",
        "distributed-systems",
        "event-driven-systems",
        "security",
        "caching",
        "data-architecture",
        "testing",
        "observability",
        "devops",
        "production-readiness",
        "infrastructure-cost",
        "documentation",
        "developer-experience",
        "product-engineering",
        "frontend-engineering",
        "ai-llm-engineering",
        "hiring-signals",
    ]
    for excluded in excluded_disciplines:
        assert excluded not in names, f"{excluded} must not be in QUALITY profile"


def test_profile_resolver_quality_dependency_closure() -> None:
    from erboard.agents.defaults import create_default_agent_registry

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)

    quality_plan = resolver.resolve_profile(ReviewProfile.QUALITY)
    names = [agent.name for agent in quality_plan]

    # repository-analyst must be deduplicated: appear exactly once, and at index 0
    assert names.count("repository-analyst") == 1
    assert names.index("repository-analyst") == 0


def test_profile_resolver_quality_metadata_immutability() -> None:
    from erboard.agents.defaults import create_default_agent_registry
    from erboard.core.agent_group import AgentGroup

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)

    # Snapshot metadata before resolution
    cq_agent = registry.get("code-quality")
    m_agent = registry.get("maintainability")
    arch_agent = registry.get("architecture")
    api_agent = registry.get("api-design")

    assert cq_agent is not None
    assert m_agent is not None
    assert arch_agent is not None
    assert api_agent is not None

    cq_group_before = cq_agent.group
    m_group_before = m_agent.group
    arch_group_before = arch_agent.group
    api_group_before = api_agent.group

    cq_deps_before = cq_agent.dependencies
    m_deps_before = m_agent.dependencies

    # Execute profile resolution
    _ = resolver.resolve_profile(ReviewProfile.QUALITY)
    _ = resolver.resolve_profile(ReviewProfile.FULL)

    # Verify metadata is not mutated
    assert cq_agent.group == cq_group_before == AgentGroup.QUALITY
    assert m_agent.group == m_group_before == AgentGroup.QUALITY
    assert arch_agent.group == arch_group_before == AgentGroup.ARCHITECTURE
    assert api_agent.group == api_group_before == AgentGroup.ARCHITECTURE

    assert cq_agent.dependencies == cq_deps_before
    assert m_agent.dependencies == m_deps_before


def test_profile_resolver_quality_category_boundaries() -> None:
    from erboard.agents.defaults import create_default_agent_registry
    from erboard.core.findings import FindingCategory

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)

    quality_agents = resolver.resolve_profile(ReviewProfile.QUALITY)
    agents_by_name = {agent.name: agent for agent in quality_agents}

    # Distinct categories for each specialist
    arch_categories = agents_by_name["architecture"].allowed_finding_categories
    cq_categories = agents_by_name["code-quality"].allowed_finding_categories
    m_categories = agents_by_name["maintainability"].allowed_finding_categories
    api_categories = agents_by_name["api-design"].allowed_finding_categories

    assert FindingCategory.ARCHITECTURE in arch_categories
    assert FindingCategory.CODE_QUALITY in cq_categories
    assert FindingCategory.MAINTAINABILITY in m_categories
    assert FindingCategory.API in api_categories

    # Ensure specialists don't leak other categories
    assert FindingCategory.ARCHITECTURE not in cq_categories
    assert FindingCategory.CODE_QUALITY not in m_categories
    assert FindingCategory.MAINTAINABILITY not in api_categories


def test_profile_resolver_quality_subset_registry() -> None:
    from erboard.agents.code_quality.agent import CodeQualityAgent

    repo_analyst = RepositoryAnalystAgent()
    code_quality = CodeQualityAgent()
    registry = AgentRegistry([repo_analyst, code_quality])

    resolver = ReviewProfileResolver(registry)
    requested = resolver.resolve(ReviewProfile.QUALITY)

    # Only registered quality agents are returned
    assert requested == ["code-quality"]

    quality_agents = resolver.resolve_profile(ReviewProfile.QUALITY)
    assert [agent.name for agent in quality_agents] == [
        "repository-analyst",
        "code-quality",
    ]


def test_quality_profile_resolves_expected_agents() -> None:
    from erboard.agents.api_design.agent import ApiDesignAgent
    from erboard.agents.code_quality.agent import CodeQualityAgent
    from erboard.agents.maintainability.agent import MaintainabilityAgent

    repo_analyst = RepositoryAnalystAgent()
    architecture = ArchitectureAgent()
    code_quality = CodeQualityAgent()
    maintainability = MaintainabilityAgent()
    api_design = ApiDesignAgent()

    registry = AgentRegistry(
        [
            repo_analyst,
            architecture,
            code_quality,
            maintainability,
            api_design,
        ],
    )

    resolver = ReviewProfileResolver(registry)

    requested = resolver.resolve(
        ReviewProfile.QUALITY,
    )

    assert requested == [
        "architecture",
        "code-quality",
        "maintainability",
        "api-design",
    ]


def test_quality_profile_dependency_expansion() -> None:
    from erboard.agents.api_design.agent import ApiDesignAgent
    from erboard.agents.code_quality.agent import CodeQualityAgent
    from erboard.agents.maintainability.agent import MaintainabilityAgent

    registry = AgentRegistry(
        [
            RepositoryAnalystAgent(),
            ArchitectureAgent(),
            CodeQualityAgent(),
            MaintainabilityAgent(),
            ApiDesignAgent(),
        ],
    )

    profile_resolver = ReviewProfileResolver(registry)

    requested = profile_resolver.resolve(
        ReviewProfile.QUALITY,
    )

    execution_plan = AgentDependencyResolver(
        registry.all(),
    ).resolve(requested)

    assert [agent.name for agent in execution_plan] == [
        "repository-analyst",
        "architecture",
        "code-quality",
        "maintainability",
        "api-design",
    ]


def test_quality_profile_excludes_unrelated_specialists() -> None:
    from erboard.agents.api_design.agent import ApiDesignAgent
    from erboard.agents.code_quality.agent import CodeQualityAgent
    from erboard.agents.maintainability.agent import MaintainabilityAgent
    from erboard.agents.performance.agent import PerformanceAgent
    from erboard.agents.scalability.agent import ScalabilityAgent
    from erboard.agents.security.agent import SecurityAgent

    agents = [
        RepositoryAnalystAgent(),
        ArchitectureAgent(),
        CodeQualityAgent(),
        MaintainabilityAgent(),
        ApiDesignAgent(),
        PerformanceAgent(),
        ScalabilityAgent(),
        SecurityAgent(),
    ]

    registry = AgentRegistry(agents)

    requested = ReviewProfileResolver(registry).resolve(
        ReviewProfile.QUALITY,
    )

    execution_plan = AgentDependencyResolver(
        registry.all(),
    ).resolve(requested)

    names = [agent.name for agent in execution_plan]

    assert names == [
        "repository-analyst",
        "architecture",
        "code-quality",
        "maintainability",
        "api-design",
    ]

    assert "performance" not in names
    assert "scalability" not in names
    assert "security" not in names


def test_profile_resolution_does_not_mutate_agent_metadata() -> None:
    from erboard.agents.api_design.agent import ApiDesignAgent
    from erboard.agents.code_quality.agent import CodeQualityAgent
    from erboard.agents.maintainability.agent import MaintainabilityAgent

    architecture = ArchitectureAgent()
    code_quality = CodeQualityAgent()
    maintainability = MaintainabilityAgent()
    api_design = ApiDesignAgent()

    registry = AgentRegistry(
        [
            RepositoryAnalystAgent(),
            architecture,
            code_quality,
            maintainability,
            api_design,
        ],
    )

    before = {
        agent.name: (
            agent.group,
            agent.dependencies,
            agent.tags,
            agent.allowed_finding_categories,
        )
        for agent in registry.all()
    }

    requested = ReviewProfileResolver(registry).resolve(
        ReviewProfile.QUALITY,
    )

    AgentDependencyResolver(registry.all()).resolve(requested)

    after = {
        agent.name: (
            agent.group,
            agent.dependencies,
            agent.tags,
            agent.allowed_finding_categories,
        )
        for agent in registry.all()
    }

    assert after == before


def test_profile_resolver_auto_with_cli_intelligence(tmp_path: Path) -> None:
    from erboard.agents.defaults import create_default_agent_registry
    from erboard.repository.application_context import ApplicationContext
    from erboard.repository.intelligence import RepositoryIntelligence

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)

    intelligence = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
        ci_files=[".github/workflows/ci.yml"],
    )

    requested = resolver.resolve(ReviewProfile.AUTO, intelligence=intelligence)
    assert "repository-analyst" in requested
    assert "architecture" in requested
    assert "performance" in requested
    assert "reliability" in requested
    assert "devops" in requested  # from has_ci_or_infra
    assert "distributed-systems" not in requested
    assert "frontend-engineering" not in requested


def test_profile_resolver_auto_without_intelligence_fallback() -> None:
    from erboard.agents.defaults import create_default_agent_registry

    registry = create_default_agent_registry()
    resolver = ReviewProfileResolver(registry)

    requested = resolver.resolve(ReviewProfile.AUTO)
    assert "repository-analyst" in requested
    assert "architecture" in requested
    assert "code-quality" in requested
    assert "performance" in requested
    assert "distributed-systems" not in requested
