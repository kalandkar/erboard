from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from erboard.agents.registry import AgentRegistry
from erboard.core.agent import Agent
from erboard.core.agent_group import AgentGroup
from erboard.review.agent_config import AgentConfig
from erboard.review.context_selector import ContextAgentSelector
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.profiles import ReviewProfile

if TYPE_CHECKING:
    from erboard.repository.intelligence import RepositoryIntelligence

QUALITY_PROFILE_AGENTS: tuple[str, ...] = (
    "architecture",
    "code-quality",
    "maintainability",
    "api-design",
)


class ReviewProfileResolver:
    """Resolve review profile(s) into a list of requested agent names."""

    def __init__(self, registry: AgentRegistry) -> None:
        self.registry = registry

    def resolve_many(
        self,
        profiles: Sequence[ReviewProfile],
        intelligence: RepositoryIntelligence | None = None,
        agent_config: AgentConfig | None = None,
    ) -> list[str]:
        """Resolve multiple review profiles into a deterministic union of agent names."""
        if not profiles:
            return []
        if len(profiles) == 1:
            return self.resolve_single(
                profiles[0],
                intelligence=intelligence,
                agent_config=agent_config,
            )

        all_requested: set[str] = set()
        for p in profiles:
            all_requested.update(
                self.resolve_single(
                    p,
                    intelligence=intelligence,
                    agent_config=agent_config,
                )
            )

        # Preserve registry order for determinism regardless of CLI profile order
        return [agent.name for agent in self.registry.all() if agent.name in all_requested]

    def resolve(
        self,
        profile: ReviewProfile | Sequence[ReviewProfile],
        intelligence: RepositoryIntelligence | None = None,
        agent_config: AgentConfig | None = None,
    ) -> list[str]:
        """Resolve one or more review profiles into a list of requested agent names."""
        if isinstance(profile, (list, tuple, set)):
            return self.resolve_many(
                list(profile),
                intelligence=intelligence,
                agent_config=agent_config,
            )
        return self.resolve_single(
            profile,
            intelligence=intelligence,
            agent_config=agent_config,
        )

    def resolve_single(
        self,
        profile: ReviewProfile,
        intelligence: RepositoryIntelligence | None = None,
        agent_config: AgentConfig | None = None,
    ) -> list[str]:
        if profile == ReviewProfile.AUTO:
            if intelligence is not None:
                selector = ContextAgentSelector(agent_config)
                return selector.select(intelligence, registry=self.registry)
            cfg = agent_config or AgentConfig()
            combined: list[str] = []
            for a in cfg.always_include:
                if a not in combined:
                    combined.append(a)
            for a in cfg.project_types.get("unknown", []):
                if a not in combined:
                    combined.append(a)
            valid_names = {a.name for a in self.registry.all()}
            return [
                name
                for name in combined
                if name in valid_names and name not in {"hiring-signals", "portfolio-hiring"}
            ]

        if profile == ReviewProfile.FULL:
            return [
                agent.name
                for agent in self.registry.all()
                if agent.name not in {"hiring-signals", "portfolio-hiring"}
            ]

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

        if profile == ReviewProfile.HIRING_SIGNALS:
            valid_names = {a.name for a in self.registry.all()}
            return [
                name for name in ("repository-analyst", "hiring-signals") if name in valid_names
            ]

        if profile == ReviewProfile.QUALITY:
            registered_names = set(self.registry.names())
            return [name for name in QUALITY_PROFILE_AGENTS if name in registered_names]

        raise ValueError(
            f"Review profile '{profile}' is not available yet.",
        )

    def resolve_profiles(self, profiles: Sequence[ReviewProfile]) -> list[Agent]:
        """Resolve multiple review profiles into agents in dependency-first execution order."""
        requested_names = self.resolve_many(profiles)
        return AgentDependencyResolver(self.registry.all()).resolve(requested_names)

    def resolve_profile(
        self,
        profile: ReviewProfile | Sequence[ReviewProfile],
    ) -> list[Agent]:
        """Resolve review profile(s) into agents in dependency-first execution order."""
        if isinstance(profile, (list, tuple, set)):
            return self.resolve_profiles(list(profile))
        requested_names = self.resolve_single(profile)
        return AgentDependencyResolver(self.registry.all()).resolve(requested_names)
