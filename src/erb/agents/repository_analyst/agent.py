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
from erb.evidence.selector import EvidenceSelector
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
            model="repository-analyst",
            temperature=0.0,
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
        )
