from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from erboard.agents.architecture import ArchitectureAgent
from erboard.agents.repository_analyst.agent import RepositoryAnalystAgent
from erboard.context.agent_context import build_agent_context
from erboard.core.agent import AgentResult
from erboard.llm.provider import LLMProvider
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.state import ReviewState

T = TypeVar("T", bound=BaseModel)


class FakeLLMProvider(LLMProvider):
    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        return "fake response"

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        if response_model is AgentResult:
            return response_model(
                agent_name="architecture",
                summary="fake architecture summary",
                findings=[],
            )
        return response_model.model_validate(
            {
                "summary": "fake repo summary",
                "primary_language": "Python",
                "languages": ["Python"],
                "frameworks": [],
                "package_managers": [],
                "components": [],
                "interactions": [],
                "architectural_patterns": [],
                "strengths": [],
                "risks_to_investigate": [],
                "unknowns": [],
                "confidence": 0.9,
            }
        )


def test_agent_provider_isolation(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")
    provider = FakeLLMProvider()

    state = ReviewState(repository=RepositoryAnalyzer(tmp_path).analyze())
    context = build_agent_context(tmp_path, review_state=state, llm=provider)

    repo_agent = RepositoryAnalystAgent(llm=provider)
    result_repo = repo_agent.run(context)
    assert result_repo.summary == "fake repo summary"

    arch_agent = ArchitectureAgent(llm=provider)
    result_arch = arch_agent.run(context)
    assert result_arch.summary == "fake architecture summary"
