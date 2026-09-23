from erb.agents.architecture.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erb.context.builder import ReviewContextBuilder
from erb.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erb.core.findings import FindingCategory
from erb.evidence.policy import EvidencePolicy
from erb.llm import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
    LLMService,
)


class ArchitectureAgent(Agent):
    """Review repository architecture using repository evidence."""

    name = "architecture"

    description = (
        "Reviews module boundaries, dependencies, layering, coupling, "
        "cohesion, and architectural responsibilities."
    )

    def __init__(
        self,
        llm_service: LLMService,
    ) -> None:
        self.llm_service = llm_service

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.ARCHITECTURE})

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=False,
            include_infrastructure=False,
            include_ci=False,
            include_documentation=True,
            include_tests=False,
            include_configuration=True,
            max_files=12,
            max_source_lines=160,
            source_context_lines=10,
        )

    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        return True

    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        review_state = context.review_state

        if review_state is None:
            raise ValueError("Review state is required for architecture review.")

        context_builder = ReviewContextBuilder()
        review_context = context_builder.build(
            agent=self,
            repository_path=context.repository_path,
            instructions=USER_INSTRUCTIONS,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        messages = [
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content=SYSTEM_PROMPT,
            ),
            LLMMessage(
                role=LLMMessageRole.USER,
                content=context_builder.format_for_llm(review_context),
            ),
        ]

        result = self.llm_service.generate_structured(
            LLMRequest(messages=messages),
            AgentResult,
        )

        return result.model_copy(
            update={
                "agent_name": self.name,
            },
        )
