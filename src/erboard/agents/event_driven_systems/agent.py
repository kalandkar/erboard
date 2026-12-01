from __future__ import annotations

from erboard.agents.event_driven_systems.prompt import (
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


class EventDrivenSystemsAgent(Agent):
    """Review repository event-driven system design and correctness."""

    name = "event-driven-systems"

    description = (
        "Reviews event contracts, producers, consumers, delivery semantics, "
        "ordering, retries, acknowledgements, replay, schema evolution, "
        "consumer behavior, and event-driven workflow correctness."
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
        return AgentGroup.RELIABILITY

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "event-driven-systems",
                "event-contracts",
                "producers",
                "consumers",
                "delivery-semantics",
                "acknowledgements",
                "idempotency",
                "ordering",
                "consumer-groups",
                "partitions",
                "retries",
                "dead-letter",
                "replay",
                "retention",
                "schema-evolution",
                "event-versioning",
                "outbox",
                "inbox",
            },
        )

    @property
    def allowed_finding_categories(
        self,
    ) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.EVENT_DRIVEN_SYSTEMS})

    @property
    def allowed_categories(self) -> frozenset[FindingCategory]:
        return self.allowed_finding_categories

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=False,
            include_infrastructure=True,
            include_ci=False,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            source_roles=[
                SourceRole.API,
                SourceRole.ENTRYPOINT,
                SourceRole.SERVICE,
                SourceRole.CONFIGURATION,
                SourceRole.INFRASTRUCTURE,
                SourceRole.GENERIC,
            ],
            max_files=32,
            max_source_lines=300,
            source_context_lines=16,
            profile=EvidenceProfile.CODE,
            focus_terms=(
                "event",
                "queue",
                "broker",
                "kafka",
                "pubsub",
                "consumer",
                "producer",
                "webhook",
                "stream",
                "outbox",
            ),
        )

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        review_state = context.review_state

        if review_state is None:
            raise ValueError(
                "Review state is required for event-driven systems review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for event-driven systems review.",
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
