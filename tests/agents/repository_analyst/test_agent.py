import json
from pathlib import Path

from erboard.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erboard.core.agent import AgentContext
from erboard.llm.mock import MockLLMProvider
from erboard.llm.service import LLMService
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.state import ReviewState


def test_repository_analyst_runs(
    tmp_path: Path,
) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "dependencies": {
                    "express": "^5.0.0",
                }
            }
        ),
        encoding="utf-8",
    )

    (tmp_path / "server.ts").write_text(
        "import express from 'express';",
        encoding="utf-8",
    )

    payload = {
        "summary": "An Express TypeScript service.",
        "primary_language": "TypeScript",
        "languages": ["TypeScript"],
        "frameworks": ["Express"],
        "package_managers": ["npm"],
        "components": [],
        "interactions": [],
        "architectural_patterns": [],
        "strengths": [
            "Uses TypeScript.",
        ],
        "risks_to_investigate": [],
        "unknowns": [],
        "confidence": 0.95,
    }

    agent = RepositoryAnalystAgent(
        LLMService(
            MockLLMProvider(
                json.dumps(payload),
            )
        )
    )

    context = AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=[
            "package.json",
            "server.ts",
        ],
        review_state=ReviewState(
            repository=RepositoryAnalyzer(
                tmp_path,
            ).analyze(),
        ),
    )

    result = agent.run(context)

    assert result.agent_name == "repository-analyst"
    assert result.score is None
    assert result.summary == ("An Express TypeScript service.")
    assert result.strengths == [
        "Uses TypeScript.",
    ]

    assert result.data["primary_language"] == "TypeScript"
    assert result.data["frameworks"] == ["Express"]
    assert result.data["confidence"] == 0.95


def test_repository_analyst_should_run_when_files_exist() -> None:
    agent = RepositoryAnalystAgent(
        LLMService(
            MockLLMProvider(),
        )
    )

    context = AgentContext(
        repository_path="/tmp/example",
        repository_name="example",
        files=["server.ts"],
    )

    assert agent.should_run(context)


def test_repository_analyst_should_not_run_without_files() -> None:
    agent = RepositoryAnalystAgent(
        LLMService(
            MockLLMProvider(),
        )
    )

    context = AgentContext(
        repository_path="/tmp/example",
        repository_name="example",
        files=[],
    )

    assert not agent.should_run(context)
