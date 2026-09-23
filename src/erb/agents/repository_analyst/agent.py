from erb.agents.repository_analyst.models import (
    RepositoryAnalystResult,
)
from erb.agents.repository_analyst.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erb.context.builder import ReviewContextBuilder
from erb.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erb.evidence.policy import EvidencePolicy
from erb.evidence.source_roles import SourceRole
from erb.llm import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
    LLMService,
)


class RepositoryAnalystAgent(Agent):
    """Build an evidence-based understanding of a repository."""

    name = "repository-analyst"

    description = (
        "Analyzes repository structure, technology stack, "
        "components, interactions, and observable architecture."
    )

    def __init__(
        self,
        llm_service: LLMService,
    ) -> None:
        self.llm_service = llm_service

    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        return bool(context.files)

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
        )

    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        review_state = context.review_state

        if review_state is None:
            raise ValueError("Review state is required for repository analysis.")

        review_context = ReviewContextBuilder().build(
            agent=self,
            repository_path=context.repository_path,
            instructions=USER_INSTRUCTIONS,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        request = LLMRequest(
            messages=[
                LLMMessage(
                    role=LLMMessageRole.SYSTEM,
                    content=SYSTEM_PROMPT,
                ),
                LLMMessage(
                    role=LLMMessageRole.USER,
                    content=(
                        f"{review_context.instructions}\n\n"
                        f"Repository: {review_context.repository_name}\n\n"
                        f"{review_context.evidence}"
                    ),
                ),
            ],
        )

        analysis = self.llm_service.generate_structured(
            request,
            RepositoryAnalystResult,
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
