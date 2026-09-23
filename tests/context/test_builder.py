from pathlib import Path

from erb.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erb.context.builder import (
    ReviewContextBuilder,
)
from erb.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erb.evidence.policy import EvidencePolicy
from erb.evidence.source_roles import SourceRole
from erb.llm.mock import MockLLMProvider
from erb.llm.service import LLMService
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.state import ReviewState


class APIOnlyAgent(Agent):
    name = "api-only"
    description = "API-only test agent."

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            source_roles=[
                SourceRole.API,
            ],
            include_dependencies=False,
            include_infrastructure=False,
            include_ci=False,
            include_documentation=False,
            include_tests=False,
            include_configuration=False,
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
        return AgentResult(
            agent_name=self.name,
            summary="Test.",
        )


def test_review_context_builder_builds_context(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()

    (tmp_path / "src" / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    agent = RepositoryAnalystAgent(
        LLMService(
            MockLLMProvider(),
        )
    )
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    context = ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Analyze the repository.",
        intelligence=intelligence,
    )

    assert context.repository_name == tmp_path.name
    assert context.repository_path == str(tmp_path.resolve())

    assert context.instructions == ("Analyze the repository.")

    assert "server.ts" in context.evidence


def test_review_context_builder_respects_agent_policy(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()

    (tmp_path / "src" / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    (tmp_path / "src" / "routes").mkdir()

    (tmp_path / "src" / "routes" / "users.ts").write_text(
        "export const users = {};",
        encoding="utf-8",
    )

    agent = APIOnlyAgent()
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    context = ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Analyze APIs.",
        intelligence=intelligence,
    )

    assert "src/routes/users.ts" in (context.evidence)

    assert "src/server.ts" not in (context.evidence)


def test_review_context_builder_registers_selected_evidence(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )
    agent = RepositoryAnalystAgent(LLMService(MockLLMProvider()))
    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)

    ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Analyze the repository.",
        intelligence=intelligence,
        review_state=state,
    )

    assert state.evidence_ids_for(agent.name)
