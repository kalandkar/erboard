from __future__ import annotations

from erb.agents.portfolio_hiring.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erb.context.builder import ReviewContextBuilder
from erb.core.agent import Agent, AgentContext, AgentResult
from erb.core.agent_group import AgentGroup
from erb.core.findings import FindingCategory
from erb.evidence.policy import EvidencePolicy
from erb.evidence.source_roles import SourceRole
from erb.llm.provider import LLMProvider
from erb.llm.service import LLMService


class PortfolioHiringAgent(Agent):
    """Review repository portfolio and hiring signals for engineering ability and credibility."""

    name = "portfolio-hiring"
    description = (
        "Evaluates portfolio presentation, hiring signals, engineering ability, "
        "technical depth, architecture decisions, reproducibility, and credibility "
        "to an external technical reviewer."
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
        return AgentGroup.PORTFOLIO_HIRING

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "portfolio-hiring",
                "portfolio",
                "hiring-signals",
                "technical-depth",
                "reproducibility",
                "credibility",
                "presentation",
            },
        )

    @property
    def allowed_finding_categories(
        self,
    ) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.PORTFOLIO_HIRING})

    @property
    def allowed_categories(self) -> frozenset[FindingCategory]:
        return self.allowed_finding_categories

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=True,
            include_infrastructure=True,
            include_ci=True,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            source_roles=[
                SourceRole.API,
                SourceRole.ENTRYPOINT,
                SourceRole.SERVICE,
                SourceRole.WORKER,
                SourceRole.DATA,
                SourceRole.CONFIGURATION,
                SourceRole.INFRASTRUCTURE,
                SourceRole.GENERIC,
            ],
            max_files=32,
            max_source_lines=250,
            source_context_lines=15,
        )

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        review_state = context.review_state
        if review_state is None:
            raise ValueError(
                "Review state is required for portfolio and hiring signals review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for portfolio and hiring signals review.",
            )

        instructions = USER_INSTRUCTIONS
        if review_state.agent_results:
            prior_specialists = [
                (name, res)
                for name, res in review_state.agent_results.items()
                if name not in ("repository-analyst", self.name) and res.findings
            ]
            if prior_specialists:
                summary_lines = [
                    "\n\nPRIOR SPECIALIST OBSERVATIONS "
                    "(Reference for context; do not duplicate defect reports):"
                ]
                for name, res in prior_specialists:
                    summary_lines.append(f"\n- Specialist [{name}]:")
                    for f in res.findings[:5]:
                        summary_lines.append(f"  * [{f.severity}] {f.title}: {f.description}")
                instructions = f"{instructions}\n{''.join(summary_lines)}"

        context_builder = ReviewContextBuilder()
        review_context = context_builder.build(
            agent=self,
            repository_path=context.repository_path,
            instructions=instructions,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        prompt = context_builder.format_for_llm(review_context)

        result = self.llm.generate_structured(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            response_model=AgentResult,
        )

        findings = [
            (
                finding.model_copy(
                    update={"category": FindingCategory.PORTFOLIO_HIRING},
                )
                if finding.category not in self.allowed_finding_categories
                else finding
            )
            for finding in result.findings
        ]

        return result.model_copy(
            update={
                "agent_name": self.name,
                "findings": findings,
            },
        )
