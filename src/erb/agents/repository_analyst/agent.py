from pathlib import Path

from erb.agents.repository_analyst.models import (
    RepositoryAnalystResult,
)
from erb.agents.repository_analyst.prompt import (
    SYSTEM_PROMPT,
    build_user_prompt,
)
from erb.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erb.evidence.policy import EvidencePolicy
from erb.evidence.selector import EvidenceSelector
from erb.evidence.source_roles import SourceRole
from erb.llm import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
    LLMService,
)
from erb.repository.analyzer import RepositoryAnalyzer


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
        repository_path = Path(
            context.repository_path,
        )

        intelligence = RepositoryAnalyzer(
            repository_path,
        ).analyze()

        evidence_context = EvidenceSelector(
            repository_path,
            policy=self.evidence_policy,
        ).select(
            intelligence,
        )

        request = LLMRequest(
            messages=[
                LLMMessage(
                    role=LLMMessageRole.SYSTEM,
                    content=SYSTEM_PROMPT,
                ),
                LLMMessage(
                    role=LLMMessageRole.USER,
                    content=build_user_prompt(
                        evidence_context,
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
