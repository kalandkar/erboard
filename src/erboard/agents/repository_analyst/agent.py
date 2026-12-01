from __future__ import annotations

from erboard.agents.repository_analyst.models import (
    RepositoryAnalystResult,
)
from erboard.agents.repository_analyst.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erboard.context.builder import ReviewContextBuilder
from erboard.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erboard.core.agent_group import AgentGroup
from erboard.evidence.budget import EvidenceProfile
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.source_roles import SourceRole
from erboard.llm.provider import LLMProvider
from erboard.llm.service import LLMService


class RepositoryAnalystAgent(Agent):
    """Build an evidence-based understanding of a repository."""

    name = "repository-analyst"

    description = (
        "Analyzes repository structure, technology stack, "
        "components, interactions, and observable architecture."
    )

    def __init__(
        self,
        llm: LLMProvider | LLMService | None = None,
        *,
        llm_service: LLMService | None = None,
    ) -> None:
        provider = llm if llm is not None else llm_service
        self.llm = provider
        self.llm_service = provider

    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        return bool(context.files)

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.FOUNDATION

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "repository",
                "discovery",
                "inventory",
            },
        )

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            source_roles=[
                SourceRole.ENTRYPOINT,
                SourceRole.API,
                SourceRole.SERVICE,
                SourceRole.DATA,
                SourceRole.WORKER,
                SourceRole.GENERIC,
            ],
            include_dependencies=True,
            include_infrastructure=True,
            include_ci=True,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            max_files=40,
            max_file_size=100_000,
            max_source_lines=120,
            source_context_lines=8,
            profile=EvidenceProfile.BASELINE,
            focus_terms=("main", "cli", "app", "server", "config", "settings", "router"),
        )

    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        review_state = context.review_state

        if review_state is None:
            raise ValueError("Review state is required for repository analysis.")

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError("LLM provider must be configured for repository analysis.")

        context_builder = ReviewContextBuilder()
        review_context = context_builder.build(
            agent=self,
            repository_path=context.repository_path,
            instructions=USER_INSTRUCTIONS,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        prompt = context_builder.format_for_llm(review_context)

        analysis = self.llm.generate_structured(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            response_model=RepositoryAnalystResult,
        )

        return AgentResult(
            agent_name=self.name,
            summary=analysis.summary,
            score=None,
            strengths=analysis.strengths,
            findings=[],
            limitations=analysis.unknowns,
            data=analysis.model_dump(),
        )
