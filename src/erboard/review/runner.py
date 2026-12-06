from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from erboard.llm.factory import create_llm_provider
from erboard.logging import get_logger, log_event
from erboard.progress import CLIProgressReporter
from erboard.review.config import ReviewConfig
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.profile_resolver import ReviewProfileResolver

_logger = get_logger(__name__)

if TYPE_CHECKING:
    from erboard.agents.registry import AgentRegistry
    from erboard.agents.runner import AgentRunner
    from erboard.llm.provider import LLMProvider
    from erboard.progress import ProgressReporter
    from erboard.repository.intelligence import RepositoryIntelligence
    from erboard.review.state import ReviewState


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

    def create_agent_runner(
        self,
        intelligence: RepositoryIntelligence | None = None,
    ) -> AgentRunner:
        """Construct the underlying AgentRunner configured according to ReviewConfig."""
        from erboard.agents.defaults import create_default_agent_registry
        from erboard.agents.runner import AgentRunner
        from erboard.repository.analyzer import RepositoryAnalyzer
        from erboard.review.agent_config import AgentConfigLoader
        from erboard.review.skip import validate_skip_agents

        if intelligence is None:
            analysis_start = time.monotonic()
            intelligence = RepositoryAnalyzer(self.config.repository).analyze()
            analysis_duration = time.monotonic() - analysis_start
            app_ctx = getattr(intelligence, "application_context", None)
            project_types = list(
                getattr(app_ctx, "types", None) or getattr(app_ctx, "application_types", None) or []
            )
            log_event(
                _logger,
                logging.INFO,
                "repository_analysis_complete",
                f"Static repository analysis completed in {analysis_duration:.2f}s",
                data={
                    "project_types": project_types,
                    "file_count": len(getattr(intelligence, "files", []) or []),
                    "languages": list(getattr(intelligence, "languages", {}) or {}),
                    "duration_seconds": round(analysis_duration, 3),
                },
            )

        llm_config = self.config.build_llm_config()
        provider_instance = self.llm or create_llm_provider(llm_config)
        agent_registry = self.registry or create_default_agent_registry(provider_instance)

        agent_config = AgentConfigLoader().load(
            target_repo=self.config.repository,
            config_path=self.config.agent_config,
            trust_repo_config=self.config.trust_repo_config,
        )

        validate_skip_agents(self.config.skip, agent_registry)

        profile_resolver = ReviewProfileResolver(agent_registry)
        requested_agents = profile_resolver.resolve(
            self.config.profiles,
            intelligence=intelligence,
            agent_config=agent_config,
        )

        if self.config.skip:
            skip_set = set(self.config.skip)
            requested_agents = [name for name in requested_agents if name not in skip_set]

        execution_plan = AgentDependencyResolver(agent_registry.all()).resolve(requested_agents)
        log_event(
            _logger,
            logging.INFO,
            "execution_plan_resolved",
            f"Resolved execution plan ({len(execution_plan)} agents)",
            data={
                "profile": self.config.profile_str,
                "agents": [a.name for a in execution_plan],
                "skipped_agents": list(self.config.skip),
            },
            provider=str(llm_config.provider),
            model=llm_config.model,
        )

        progress_reporter = (
            self.progress
            if self.progress is not None
            else (CLIProgressReporter(debug=self.config.debug) if self.config.progress else None)
        )

        return AgentRunner(
            agents=execution_plan,
            llm=provider_instance,
            provider=str(llm_config.provider),
            model=llm_config.model,
            profile=self.config.profile_str,
            progress=progress_reporter,
            zdr=llm_config.openrouter_zdr,
        )

    def run(self) -> ReviewState:
        """Execute the review and return the resulting ReviewState."""
        from erboard.repository.analyzer import RepositoryAnalyzer

        analysis_start = time.monotonic()
        intelligence = RepositoryAnalyzer(self.config.repository).analyze()
        analysis_duration = time.monotonic() - analysis_start
        app_ctx = getattr(intelligence, "application_context", None)
        project_types = list(
            getattr(app_ctx, "types", None) or getattr(app_ctx, "application_types", None) or []
        )
        log_event(
            _logger,
            logging.INFO,
            "repository_analysis_complete",
            f"Static repository analysis completed in {analysis_duration:.2f}s",
            data={
                "project_types": project_types,
                "file_count": len(getattr(intelligence, "files", []) or []),
                "languages": list(getattr(intelligence, "languages", {}) or {}),
                "duration_seconds": round(analysis_duration, 3),
            },
        )
        runner = self.create_agent_runner(intelligence=intelligence)
        return runner.run_review(self.config.repository, intelligence=intelligence)
