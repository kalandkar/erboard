from pathlib import Path

from erboard.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erboard.context.builder import (
    ReviewContextBuilder,
)
from erboard.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.source_roles import SourceRole
from erboard.llm.mock import MockLLMProvider
from erboard.llm.service import LLMService
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.state import ReviewState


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


class DependencyAgent(Agent):
    description = "Dependency-scoped test agent."

    def __init__(
        self,
        name: str,
        dependencies: tuple[str, ...] = (),
    ) -> None:
        self.name = name
        self._dependencies = dependencies

    @property
    def dependencies(self) -> tuple[str, ...]:
        return self._dependencies

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="Test.")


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


def test_review_context_builder_includes_only_dependency_results(tmp_path: Path) -> None:
    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)
    state.add_result(AgentResult(agent_name="agent-a", summary="A completed."))
    state.add_result(AgentResult(agent_name="agent-c", summary="C completed."))
    agent = DependencyAgent("agent-b", dependencies=("agent-a",))

    context = ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Review.",
        intelligence=intelligence,
        review_state=state,
    )

    assert set(context.prior_results) == {"agent-a"}
    assert "agent-c" not in context.prior_results


def test_review_context_builder_does_not_include_transitive_results(tmp_path: Path) -> None:
    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)
    state.add_result(AgentResult(agent_name="agent-a", summary="A completed."))
    state.add_result(AgentResult(agent_name="agent-b", summary="B completed."))
    agent = DependencyAgent("agent-c", dependencies=("agent-b",))

    context = ReviewContextBuilder().build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Review.",
        intelligence=intelligence,
        review_state=state,
    )

    assert set(context.prior_results) == {"agent-b"}


def test_builder_injects_application_context() -> None:
    agent_context = AgentContext(
        repository_name="test-cli",
        repository_path="/tmp/test-cli",
        metadata={
            "application_context": "cli tooling",
        },
    )
    builder = ReviewContextBuilder()
    agent = APIOnlyAgent()
    review_context = builder.build(agent, agent_context)

    assert "REPOSITORY APPLICATION CONTEXT" in review_context.instructions
    assert "CLI TOOLING" in review_context.instructions


def test_builder_preserves_base_instructions() -> None:
    agent_context = AgentContext(
        repository_name="test-cli",
        repository_path="/tmp/test-cli",
        metadata={
            "application_context": "cli tooling",
        },
    )
    builder = ReviewContextBuilder()
    agent = APIOnlyAgent()
    original_instructions = "Custom base instruction."
    review_context = builder.build(
        agent=agent,
        repository_path=agent_context,
        instructions=original_instructions,
    )

    assert original_instructions in review_context.instructions
    assert "REPOSITORY APPLICATION CONTEXT" in review_context.instructions


def test_builder_handles_missing_application_context() -> None:
    agent_context = AgentContext(
        repository_name="test-repo",
        repository_path="/tmp/test-repo",
        metadata={},
    )
    builder = ReviewContextBuilder()
    agent = APIOnlyAgent()
    review_context = builder.build(agent, agent_context)

    assert "REPOSITORY APPLICATION CONTEXT" not in review_context.instructions


def test_builder_handles_empty_application_context() -> None:
    agent_context = AgentContext(
        repository_name="test-repo",
        repository_path="/tmp/test-repo",
        metadata={
            "application_context": "",
        },
    )
    builder = ReviewContextBuilder()
    agent = APIOnlyAgent()
    review_context = builder.build(agent, agent_context)

    assert "REPOSITORY APPLICATION CONTEXT" not in review_context.instructions


def test_builder_injects_application_context_from_intelligence(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "cli-app"\n\n[project.scripts]\napp = "app.cli:main"\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "cli.py").write_text("import typer\n", encoding="utf-8")
    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    builder = ReviewContextBuilder()
    agent = APIOnlyAgent()
    review_context = builder.build(
        agent=agent,
        repository_path=str(tmp_path),
        instructions="Analyze APIs.",
        intelligence=intelligence,
    )
    assert "REPOSITORY APPLICATION CONTEXT" in review_context.instructions
    assert "CLI" in review_context.instructions


def test_format_for_llm_includes_application_context() -> None:
    agent_context = AgentContext(
        repository_name="test-cli",
        repository_path="/tmp/test-cli",
        metadata={
            "application_context": "cli tooling",
        },
    )
    builder = ReviewContextBuilder()
    agent = APIOnlyAgent()
    review_context = builder.build(agent, agent_context)
    formatted = builder.format_for_llm(review_context)

    assert "REPOSITORY APPLICATION CONTEXT" in formatted
    assert "CLI TOOLING" in formatted


def test_format_for_llm_prefixes_line_numbers_and_line_citation_rule() -> None:
    from erboard.context.models import ReviewContext
    from erboard.evidence.models import EvidenceItem, EvidenceType

    item = EvidenceItem(
        evidence_id="ev-68f3b408be484263",
        path=".github/workflows/tests.yml",
        evidence_type=EvidenceType.CI,
        content="name: Test\non:\n  push:\n    branches: [main]",
        line_start=1,
        line_end=4,
        is_excerpt=False,
        relevance=1.0,
        reason="CI workflow",
    )
    context = ReviewContext(
        repository_name="test-repo",
        repository_path="/tmp/test-repo",
        instructions="Review CI configuration.",
        evidence="",
        evidence_items=[item],
    )
    builder = ReviewContextBuilder()
    formatted = builder.format_for_llm(context)

    # 1-based numbered lines
    assert "   1 | name: Test" in formatted
    assert "   2 | on:" in formatted
    assert "   3 |   push:" in formatted
    assert "   4 |     branches: [main]" in formatted

    # Header with line bounds
    assert "Evidence ID: ev-68f3b408be484263" in formatted
    assert "Path: .github/workflows/tests.yml" in formatted
    assert "Lines: 1-4" in formatted

    # Line citation rule
    assert "LINE CITATION RULE (MANDATORY)" in formatted
    rule_snippet = (
        'populate "evidence_citations" with '
        '{"evidence_id": "<ev-...>", "line_start": <int>, "line_end": <int>}'
    )
    assert rule_snippet in formatted


def test_builder_caches_manifest_and_preserves_identical_prefix_across_agents(
    tmp_path: Path,
) -> None:
    from erboard.agents.architecture import ArchitectureAgent
    from erboard.agents.security import SecurityAgent
    from erboard.review.checkpoint import ReviewCheckpoint

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "sample-proj"\n\n[project.urls]\n'
        'Documentation = "https://sample-proj.pages.dev/docs/"\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def run():\n    pass\n", encoding="utf-8")
    (tmp_path / "src" / "auth.py").write_text("def login():\n    pass\n", encoding="utf-8")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)
    assert state.repository_manifest is None

    builder = ReviewContextBuilder()
    arch_agent = ArchitectureAgent(LLMService(MockLLMProvider()))
    sec_agent = SecurityAgent(LLMService(MockLLMProvider()))

    arch_ctx = builder.build(
        agent=arch_agent,
        repository_path=str(tmp_path),
        instructions="Review architecture.",
        intelligence=intelligence,
        review_state=state,
    )
    cached_manifest = state.repository_manifest
    assert cached_manifest is not None

    sec_ctx = builder.build(
        agent=sec_agent,
        repository_path=str(tmp_path),
        instructions="Review security.",
        intelligence=intelligence,
        review_state=state,
    )

    assert arch_ctx.repository_manifest is cached_manifest
    assert sec_ctx.repository_manifest is cached_manifest
    assert state.repository_manifest is cached_manifest

    arch_prompt = builder.format_for_llm(arch_ctx)
    sec_prompt = builder.format_for_llm(sec_ctx)

    marker = "Prior Agent Findings\n===================="
    arch_prefix = arch_prompt.split(marker, maxsplit=1)[0]
    sec_prefix = sec_prompt.split(marker, maxsplit=1)[0]
    assert arch_prefix == sec_prefix
    assert "Repository Visibility Contract" in arch_prefix
    assert "Repository Manifest" in arch_prefix
    assert "4. End-user documentation for this repository is hosted externally at:" in arch_prefix
    assert "https://sample-proj.pages.dev/docs/" in arch_prefix

    # Checkpoint serialization must not include repository_manifest
    checkpoint = ReviewCheckpoint(
        project_name="sample-proj",
        repository_path=str(tmp_path),
    )
    assert "repository_manifest" not in checkpoint.model_dump()
    assert "repository_manifest" not in state.model_dump()


def test_format_for_llm_omits_rule_4_when_no_external_docs() -> None:
    from erboard.context.models import ReviewContext

    context = ReviewContext(
        repository_name="local-only",
        repository_path="/tmp/local-only",
        instructions="Review code.",
        evidence="",
        repository_manifest="Total repository files: 1\nRoot files: app.py",
        external_docs_urls=[],
        total_repository_files=1,
    )
    formatted = ReviewContextBuilder().format_for_llm(context)

    assert "Repository Visibility Contract" in formatted
    assert "1. Any file or directory listed in the Repository Manifest EXISTS" in formatted
    assert "4. End-user documentation for this repository is hosted externally at:" not in formatted
    assert "Showing 0 selected files out of 1 total repository files" in formatted
