from __future__ import annotations

from erb.agents.registry import AgentRegistry
from erb.core.agent import Agent
from erb.core.agent_group import AgentGroup
from erb.review.dependencies import AgentDependencyResolver
from erb.review.profiles import ReviewProfile

QUALITY_PROFILE_AGENTS: tuple[str, ...] = (
    "architecture",
    "code-quality",
    "maintainability",
    "api-design",
)


class ReviewProfileResolver:
    """Resolve a review profile into a list of requested agent names."""

    def __init__(self, registry: AgentRegistry) -> None:
        self.registry = registry

    def resolve(self, profile: ReviewProfile) -> list[str]:
        if profile == ReviewProfile.FULL:
            return [agent.name for agent in self.registry.all()]

        if profile == ReviewProfile.ARCHITECTURE:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.ARCHITECTURE,
                )
            ]

        if profile == ReviewProfile.PERFORMANCE:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.PERFORMANCE,
                )
            ]

        if profile == ReviewProfile.RELIABILITY:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.RELIABILITY,
                )
            ]

        if profile == ReviewProfile.DATA_ARCHITECTURE:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.DATA_ARCHITECTURE,
                )
            ]

        if profile == ReviewProfile.CACHING:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.CACHING,
                )
            ]

        if profile == ReviewProfile.SECURITY:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.SECURITY,
                )
            ]

        if profile == ReviewProfile.DEPENDENCY_SECURITY:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.DEPENDENCY_SECURITY,
                )
            ]

        if profile == ReviewProfile.TESTING:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.TESTING,
                )
            ]

        if profile == ReviewProfile.OBSERVABILITY:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.OBSERVABILITY,
                )
            ]

        if profile == ReviewProfile.DEVOPS:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.DEVOPS,
                )
            ]

        if profile == ReviewProfile.PRODUCTION_READINESS:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.PRODUCTION_READINESS,
                )
            ]

        if profile == ReviewProfile.INFRASTRUCTURE_COST:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.INFRASTRUCTURE_COST,
                )
            ]

        if profile == ReviewProfile.DOCUMENTATION:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.DOCUMENTATION,
                )
            ]

        if profile == ReviewProfile.DEVELOPER_EXPERIENCE:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.DEVELOPER_EXPERIENCE,
                )
            ]

        if profile == ReviewProfile.PRODUCT_ENGINEERING:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.PRODUCT_ENGINEERING,
                )
            ]

        if profile == ReviewProfile.FRONTEND_ENGINEERING:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.FRONTEND_ENGINEERING,
                )
            ]

        if profile == ReviewProfile.AI_LLM_ENGINEERING:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.AI_LLM_ENGINEERING,
                )
            ]

        if profile == ReviewProfile.PORTFOLIO_HIRING:
            return [
                agent.name
                for agent in self.registry.by_group(
                    AgentGroup.PORTFOLIO_HIRING,
                )
            ]

        if profile == ReviewProfile.QUALITY:
            registered_names = set(self.registry.names())
            return [name for name in QUALITY_PROFILE_AGENTS if name in registered_names]

        raise ValueError(
            f"Review profile '{profile}' is not available yet.",
        )

    def resolve_profile(self, profile: ReviewProfile) -> list[Agent]:
        """Resolve a review profile into agents in dependency-first execution order."""
        requested_names = self.resolve(profile)
        return AgentDependencyResolver(self.registry.all()).resolve(requested_names)
