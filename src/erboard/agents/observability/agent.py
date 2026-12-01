from __future__ import annotations

from erboard.agents.observability.prompt import (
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


class ObservabilityAgent(Agent):
    """Review repository observability, telemetry, and diagnostics using repository evidence."""

    name = "observability"
    description = (
        "Reviews observability, logging, metrics, tracing, health visibility, "
        "correlation context, alertability, and production diagnostics."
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
        return AgentGroup.OBSERVABILITY

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "observability",
                "logging",
                "metrics",
                "tracing",
                "telemetry",
                "health",
                "alerts",
                "diagnostics",
            },
        )

    @property
    def allowed_finding_categories(
        self,
    ) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.OBSERVABILITY})

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=False,
            include_infrastructure=True,
            include_ci=True,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            source_roles=[
                SourceRole.API,
                SourceRole.SERVICE,
                SourceRole.ENTRYPOINT,
                SourceRole.WORKER,
                SourceRole.CONFIGURATION,
                SourceRole.GENERIC,
            ],
            max_files=24,
            max_source_lines=200,
            source_context_lines=12,
            profile=EvidenceProfile.CODE,
            focus_terms=(
                "log",
                "logging",
                "metric",
                "trace",
                "telemetry",
                "monitor",
                "health",
                "progress",
                "audit",
            ),
        )

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        review_state = context.review_state
        if review_state is None:
            raise ValueError(
                "Review state is required for observability review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for observability review.",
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

        normalized_findings = [
            finding.model_copy(update={"category": FindingCategory.OBSERVABILITY})
            if finding.category != FindingCategory.OBSERVABILITY
            else finding
            for finding in result.findings
        ]

        return result.model_copy(
            update={
                "agent_name": self.name,
                "findings": normalized_findings,
            },
        )
