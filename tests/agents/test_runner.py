import json
from pathlib import Path

from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.agents.registry import AgentRegistry
from erb.agents.runner import AgentRunner
from erb.context.agent_context import build_agent_context
from erb.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erb.llm.mock import MockLLMProvider
from erb.llm.service import LLMService


class FirstAgent(Agent):
    name = "first-agent"
    description = "Produces a result."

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
            summary="First agent completed.",
        )


class SecondAgent(Agent):
    name = "second-agent"
    description = "Consumes a previous result."

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("first-agent",)

    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        return True

    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        assert context.review_state is not None

        previous = context.review_state.get_result(
            "first-agent",
        )

        return AgentResult(
            agent_name=self.name,
            summary=(previous.summary if previous is not None else "missing"),
        )


def _create_mock_llm() -> LLMService:
    payload = {
        "summary": "Test repository.",
        "primary_language": "TypeScript",
        "languages": ["TypeScript"],
        "frameworks": ["Express"],
        "package_managers": ["npm"],
        "components": [],
        "interactions": [],
        "architectural_patterns": [],
        "strengths": [],
        "risks_to_investigate": [],
        "unknowns": [],
        "confidence": 0.9,
    }

    return LLMService(
        MockLLMProvider(
            json.dumps(payload),
        )
    )


def test_build_agent_context(
    tmp_path: Path,
) -> None:
    (tmp_path / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    context = build_agent_context(
        tmp_path,
    )

    assert context.repository_name == tmp_path.name
    assert "server.ts" in context.files
    assert "TypeScript" in context.languages
    assert context.review_state is None


def test_runner_runs_registered_agents(
    tmp_path: Path,
) -> None:
    (tmp_path / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    registry = create_default_agent_registry(
        _create_mock_llm(),
    )

    results = AgentRunner(
        registry,
    ).run(
        tmp_path,
    )

    assert [result.agent_name for result in results] == [
        "repository-analyst",
        "architecture",
    ]


def test_runner_propagates_prior_agent_results(
    tmp_path: Path,
) -> None:
    registry = AgentRegistry(
        [
            SecondAgent(),
            FirstAgent(),
        ]
    )

    results = AgentRunner(
        registry,
    ).run(
        tmp_path,
    )

    assert results[1].summary == "First agent completed."
