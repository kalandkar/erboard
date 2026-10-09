import json
from pathlib import Path

import pytest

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
from erb.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erb.core.validation import FindingValidationError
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


class InvalidFindingAgent(Agent):
    name = "invalid-finding"
    description = "Produces an invalid finding for runner validation tests."

    def __init__(self) -> None:
        self.review_state = None

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.ARCHITECTURE})

    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        return True

    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        self.review_state = context.review_state

        return AgentResult(
            agent_name=self.name,
            summary="Invalid result.",
            findings=[
                Finding(
                    category=FindingCategory.SECURITY,
                    severity=FindingSeverity.MEDIUM,
                    title="Disallowed category",
                    description="Example description.",
                    impact="Example impact.",
                    recommendation="Example recommendation.",
                    confidence=0.9,
                    evidence_ids=["ev-7c9d2f4a8b31e612"],
                )
            ],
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
        "api-design",
        "code-quality",
        "maintainability",
        "performance",
        "scalability",
        "reliability",
        "distributed-systems",
        "event-driven-systems",
        "data-architecture",
        "caching",
        "security",
        "dependency-security",
        "testing",
        "observability",
        "devops",
        "production-readiness",
        "infrastructure-cost",
        "documentation",
        "developer-experience",
        "product-engineering",
        "frontend-engineering",
        "ai-llm-engineering",
        "portfolio-hiring",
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


def test_runner_rejects_invalid_finding_before_storing_result(
    tmp_path: Path,
) -> None:
    agent = InvalidFindingAgent()

    with pytest.raises(
        FindingValidationError,
        match="not allowed",
    ):
        AgentRunner(AgentRegistry([agent])).run(tmp_path)

    assert agent.review_state is not None
    assert agent.review_state.get_result(agent.name) is None


def test_runner_run_review_and_run_results(
    tmp_path: Path,
) -> None:
    (tmp_path / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    runner = AgentRunner(
        AgentRegistry([FirstAgent()]),
        provider="gemini",
        model="test-model",
    )

    state = runner.run_review(tmp_path)
    assert state.execution is not None
    assert state.execution.repository_name == tmp_path.name
    assert state.execution.provider == "gemini"
    assert state.execution.model == "test-model"
    assert len(state.execution.agents) == 1
    assert state.execution.agents[0].agent_name == "first-agent"

    results = runner.run(tmp_path)
    assert len(results) == 1
    assert results[0].agent_name == "first-agent"
