from __future__ import annotations

from erboard.agents.api_design.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erboard.context.builder import ReviewContextBuilder
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.findings import FindingCategory
from erboard.evidence.budget import EvidenceProfile
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.source_roles import SourceRole
from erboard.llm.provider import LLMProvider
from erboard.llm.service import LLMService


class ApiDesignAgent(Agent):
    """Review repository API design using repository evidence."""

    name = "api-design"

    description = (
        "Reviews API contracts, endpoint design, HTTP semantics, validation, "
        "error handling, pagination, idempotency, versioning, compatibility, "
        "and API consistency."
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

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.ARCHITECTURE

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "api",
                "api-design",
                "rest",
                "graphql",
                "http",
                "contracts",
                "versioning",
                "pagination",
                "idempotency",
            },
        )

    @property
    def allowed_finding_categories(
        self,
    ) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.API})

    @property
    def allowed_categories(self) -> frozenset[FindingCategory]:
        return self.allowed_finding_categories

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=False,
            include_infrastructure=False,
            include_ci=False,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            source_roles=[
                SourceRole.API,
                SourceRole.ENTRYPOINT,
                SourceRole.SERVICE,
                SourceRole.CONFIGURATION,
                SourceRole.GENERIC,
            ],
            max_files=24,
            max_source_lines=220,
            source_context_lines=14,
            profile=EvidenceProfile.CODE,
            focus_terms=(
                "api",
                "route",
                "router",
                "endpoint",
                "controller",
                "handler",
                "schema",
                "graphql",
                "rpc",
            ),
        )

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        review_state = context.review_state

        if review_state is None:
            raise ValueError(
                "Review state is required for API design review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for API design review.",
            )

        context_builder = ReviewContextBuilder()

        review_context = context_builder.build(
            agent=self,
            repository_path=context.repository_path,
            instructions=USER_INSTRUCTIONS,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        prompt = context_builder.format_for_llm(review_context)

        result = self.llm.generate_structured(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            response_model=AgentResult,
        )

        return result.model_copy(
            update={
                "agent_name": self.name,
            },
        )
