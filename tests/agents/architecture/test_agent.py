from pathlib import Path

from erboard.agents.architecture import ArchitectureAgent
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.findings import FindingCategory
from erboard.evidence.source_roles import SourceRole
from erboard.llm.mock import MockLLMProvider
from erboard.llm.models import LLMRequest
from erboard.llm.service import LLMService
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.state import ReviewState


def _create_context(
    tmp_path: Path,
    state: ReviewState,
) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


class RecordingMockLLMProvider(MockLLMProvider):
    last_request: LLMRequest | None = None

    def generate(self, request: LLMRequest):
        self.last_request = request
        return super().generate(request)


def test_agent_name() -> None:
    agent = ArchitectureAgent(
        LLMService(MockLLMProvider()),
    )

    assert agent.name == "architecture"


def test_agent_depends_on_repository_analyst() -> None:
    agent = ArchitectureAgent(
        LLMService(MockLLMProvider()),
    )

    assert agent.dependencies == ("repository-analyst",)


def test_agent_only_allows_architecture_findings() -> None:
    agent = ArchitectureAgent(
        LLMService(MockLLMProvider()),
    )

    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.ARCHITECTURE},
    )


def test_agent_evidence_policy() -> None:
    agent = ArchitectureAgent(
        LLMService(MockLLMProvider()),
    )
    policy = agent.evidence_policy

    assert policy.source_roles == [
        SourceRole.ENTRYPOINT,
        SourceRole.API,
        SourceRole.SERVICE,
        SourceRole.DATA,
        SourceRole.WORKER,
        SourceRole.GENERIC,
    ]
    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_dependencies is False
    assert policy.include_infrastructure is False
    assert policy.include_ci is False
    assert policy.include_tests is False
    assert policy.max_files == 12
    assert policy.max_source_lines == 160
    assert policy.source_context_lines == 10


def test_agent_should_run(tmp_path: Path) -> None:
    state = ReviewState(
        repository=RepositoryAnalyzer(tmp_path).analyze(),
    )
    agent = ArchitectureAgent(
        LLMService(MockLLMProvider()),
    )

    assert agent.should_run(_create_context(tmp_path, state)) is True


def test_run_uses_shared_review_context(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "def main() -> None:\n    pass\n",
        encoding="utf-8",
    )

    state = ReviewState(
        repository=RepositoryAnalyzer(tmp_path).analyze(),
    )
    state.add_result(
        AgentResult(
            agent_name="repository-analyst",
            summary="Repository baseline.",
        )
    )
    provider = RecordingMockLLMProvider(
        """
        {
          "summary": "Architecture is appropriately modular.",
          "findings": [
            {
              "category": "architecture",
              "severity": "low",
              "title": "Example finding",
              "description": "Example evidence-backed observation.",
              "impact": "Example impact.",
              "recommendation": "Example recommendation.",
              "confidence": 0.8,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = ArchitectureAgent(LLMService(provider))

    result = agent.run(_create_context(tmp_path, state))

    assert result.agent_name == "architecture"
    assert result.summary == "Architecture is appropriately modular."
    assert len(result.findings) == 1
    assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]
    assert provider.last_request is not None
    assert provider.last_request.response_schema is not None
    prompt = "\n".join(message.content for message in provider.last_request.messages)
    assert "src/app.py" in prompt
    assert "Evidence ID: ev-" in prompt
    assert state.evidence_ids_for("architecture")
    assert "Prior Agent Findings" in prompt
    assert "Agent: repository-analyst" in prompt
    assert "Summary: Repository baseline." in prompt
