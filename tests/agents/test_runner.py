import json
from pathlib import Path

from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.agents.runner import AgentRunner
from erb.context.agent_context import build_agent_context
from erb.llm.mock import MockLLMProvider
from erb.llm.service import LLMService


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


def test_runner_runs_named_agent(
    tmp_path: Path,
) -> None:
    (tmp_path / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    registry = create_default_agent_registry(
        _create_mock_llm(),
    )

    runner = AgentRunner(
        registry,
    )

    context = build_agent_context(
        tmp_path,
    )

    result = runner.run(
        "repository-analyst",
        context,
    )

    assert result.agent_name == ("repository-analyst")


def test_runner_runs_all_agents(
    tmp_path: Path,
) -> None:
    (tmp_path / "server.ts").write_text(
        "console.log('server');",
        encoding="utf-8",
    )

    registry = create_default_agent_registry(
        _create_mock_llm(),
    )

    runner = AgentRunner(
        registry,
    )

    context = build_agent_context(
        tmp_path,
    )

    results = runner.run_all(
        context,
    )

    assert len(results) == 1
    assert results[0].agent_name == ("repository-analyst")
