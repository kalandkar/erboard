from __future__ import annotations

from typing import TYPE_CHECKING

from erb.llm.factory import create_llm_provider
from erb.progress import CLIProgressReporter
from erb.review.config import ReviewConfig
from erb.review.dependencies import AgentDependencyResolver
from erb.review.profile_resolver import ReviewProfileResolver

if TYPE_CHECKING:
    from erb.agents.registry import AgentRegistry
    from erb.agents.runner import AgentRunner
    from erb.llm.provider import LLMProvider
    from erb.progress import ProgressReporter
    from erb.review.state import ReviewState


class ReviewRunner:
    """Executes a full review workflow based on a canonical ReviewConfig."""

    def __init__(
        self,
        config: ReviewConfig,
        *,
        llm: LLMProvider | None = None,
        registry: AgentRegistry | None = None,
        progress: ProgressReporter | None = None,
    ) -> None:
        self.config = config
        self.llm = llm
        self.registry = registry
        self.progress = progress

    def create_agent_runner(self) -> AgentRunner:
        """Construct the underlying AgentRunner configured according to ReviewConfig."""
        from erb.agents.defaults import create_default_agent_registry
        from erb.agents.runner import AgentRunner

        llm_config = self.config.build_llm_config()
        provider_instance = self.llm or create_llm_provider(llm_config)
        agent_registry = self.registry or create_default_agent_registry(provider_instance)
        profile_resolver = ReviewProfileResolver(agent_registry)
        requested_agents = profile_resolver.resolve(self.config.profiles)
        execution_plan = AgentDependencyResolver(agent_registry.all()).resolve(requested_agents)

        progress_reporter = (
            self.progress
            if self.progress is not None
            else (CLIProgressReporter() if self.config.progress else None)
        )

        return AgentRunner(
            agents=execution_plan,
            llm=provider_instance,
            provider=str(llm_config.provider),
            model=llm_config.model,
            profile=self.config.profile_str,
            progress=progress_reporter,
        )

    def run(self) -> ReviewState:
        """Execute the review and return the resulting ReviewState."""
        runner = self.create_agent_runner()
        return runner.run_review(self.config.repository)
