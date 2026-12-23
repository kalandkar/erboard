from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.hiring_signals import HiringSignalAgent
from erboard.agents.hiring_signals.prompt import (
    HIRING_SIGNALS_REVIEW_PROMPT,
)
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.evidence.source_roles import SourceRole
from erboard.llm.mock import MockLLMProvider
from erboard.llm.models import LLMRequest
from erboard.llm.service import LLMService
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.state import ReviewState

# Alias for compatibility with prompt specification
build_agent_registry = create_default_agent_registry


class RecordingMockLLMProvider(MockLLMProvider):
    last_request: LLMRequest | None = None

    def generate(self, request: LLMRequest):
        self.last_request = request
        return super().generate(request)


def _create_context(tmp_path: Path, state: ReviewState) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


def test_hiring_signals_agent_identity():
    agent = HiringSignalAgent()

    assert agent.name == "hiring-signals"
    assert agent.dependencies == ("repository-analyst",)


def test_hiring_signals_agent_name():
    agent = HiringSignalAgent()
    assert agent.name == "hiring-signals"


def test_hiring_signals_agent_depends_on_repository_analyst():
    agent = HiringSignalAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_hiring_signals_agent_description():
    agent = HiringSignalAgent()
    assert len(agent.description) > 0
    assert "portfolio" in agent.description.lower() or "hiring" in agent.description.lower()
    assert agent.group == AgentGroup.HIRING_SIGNALS
    assert "hiring-signals" in agent.tags
    assert "hiring" in agent.tags
    assert "technical-depth" in agent.tags
    assert "credibility" in agent.tags


def test_hiring_signals_agent_allows_only_hiring_signals():
    agent = HiringSignalAgent()

    assert agent.allowed_categories == {
        FindingCategory.HIRING_SIGNALS,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.HIRING_SIGNALS},
    )


def test_hiring_signals_agent_is_registered():
    agents = build_agent_registry()

    matches = [agent for agent in agents if agent.name == "hiring-signals"]

    assert len(matches) == 1


def test_hiring_signals_prompt_covers_core_hiring_areas():
    prompt = HIRING_SIGNALS_REVIEW_PROMPT

    assert "engineering signal" in prompt.lower()
    assert "reproducibility" in prompt.lower()
    assert "benchmark claims" in prompt.lower()
    assert "credibility" in prompt.lower()
    assert "architecture" in prompt.lower()
    assert "technical depth" in prompt.lower()


def test_hiring_signals_prompt_prohibits_subjective_hiring_judgments():
    prompt = HIRING_SIGNALS_REVIEW_PROMPT

    assert "Do not predict whether the author will receive an interview or job offer" in prompt
    assert "Do not assign a portfolio score" in prompt
    assert "Do not rank the author against other candidates" in prompt
    assert "hireable" in prompt.lower()
    assert "unhireable" in prompt.lower()
    assert "Do not compare the project against hypothetical candidates" in prompt


def test_hiring_signals_prompt_enforces_technology_neutrality():
    prompt = HIRING_SIGNALS_REVIEW_PROMPT

    assert "Do not require GitHub Actions" in prompt
    assert "Docker" in prompt
    assert "Kubernetes" in prompt


def test_hiring_signals_prompt_defines_specialist_boundaries():
    prompt = HIRING_SIGNALS_REVIEW_PROMPT

    assert "Documentation reviews documentation correctness" in prompt
    assert "Developer Experience reviews the experience of developers" in prompt
    assert "Architecture reviews technical architecture" in prompt


def test_hiring_signals_agent_evidence_policy():
    agent = HiringSignalAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is True
    assert policy.include_ci is True
    assert policy.include_dependencies is True
    assert policy.max_files == 32
    assert policy.max_source_lines == 250
    assert policy.source_context_lines == 15
    assert SourceRole.API in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.WORKER in policy.source_roles
    assert SourceRole.DATA in policy.source_roles
    assert SourceRole.CONFIGURATION in policy.source_roles
    assert SourceRole.INFRASTRUCTURE in policy.source_roles
    assert SourceRole.GENERIC in policy.source_roles


def test_hiring_signals_prompt_covers_18_categories_and_4_states():
    prompt = HIRING_SIGNALS_REVIEW_PROMPT

    # 4 Evidence States
    assert "[DEMONSTRATED]" in prompt
    assert "[POTENTIAL]" in prompt
    assert "[GAP]" in prompt
    assert "[UNKNOWN]" in prompt

    # Perspectives & Evaluation Question
    assert "technical recruiter" in prompt.lower()
    assert "hiring manager" in prompt.lower()
    assert "senior engineer" in prompt.lower()
    assert "Executive Summary" in prompt
    assert "Technical Reviewer Perspective" in prompt
    assert "Non-Technical Hiring Perspective" in prompt
    assert "Assessment Limitations" in prompt

    # 18 Taxonomy Areas
    assert "Engineering professionalism & code craft" in prompt
    assert "Repository organization & maintainability" in prompt
    assert "Architecture & technical decision-making" in prompt
    assert "Testing & verification discipline" in prompt
    assert "Tooling, automation & developer experience" in prompt
    assert "CI/CD, delivery & release maturity" in prompt
    assert "Reliability, resilience & operational readiness" in prompt
    assert "Security & privacy maturity" in prompt
    assert "Documentation & technical communication" in prompt
    assert "API, integration & interoperability quality" in prompt
    assert "Data engineering, persistence & messaging" in prompt
    assert "Performance & resource efficiency" in prompt
    assert "Product thinking & completeness" in prompt
    assert "Collaboration & team-readiness signals" in prompt
    assert "Ownership, initiative & engineering judgment" in prompt
    assert "Project completeness & portfolio presentation" in prompt
    assert "Evidence quality & credibility" in prompt
    assert "Project-specific engineering signals" in prompt


def test_hiring_signals_agent_provider_agnostic():
    import erboard.agents.hiring_signals.agent as port_module

    source = Path(port_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_hiring_signals_agent_run_produces_structured_findings(
    tmp_path: Path,
):
    (tmp_path / "README.md").write_text(
        "# High Throughput Engine\n"
        "Processes 1,000,000 requests per second with zero allocations.\n",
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
          "summary": "README benchmark claims lack reproducible methodology or harness.",
          "findings": [
            {
              "category": "hiring_signals",
              "severity": "medium",
              "title": "Unsubstantiated throughput claim in README",
              "description": "README claims 1M rps throughput but has no benchmark harness.",
              "impact": "Reduces engineering credibility for external technical reviewers.",
              "recommendation": "Provide reproducible benchmark scripts and environment specs.",
              "confidence": 0.93,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = HiringSignalAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "hiring-signals"
    assert result.summary == ("README benchmark claims lack reproducible methodology or harness.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.HIRING_SIGNALS
    assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]

    validator = FindingValidator()
    validator.validate(
        result,
        allowed_categories=agent.allowed_finding_categories,
        allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
    )


@pytest.mark.parametrize(
    "disallowed_category",
    [
        FindingCategory.ARCHITECTURE,
        FindingCategory.RELIABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
        FindingCategory.DEVOPS,
        FindingCategory.PRODUCTION_READINESS,
        FindingCategory.INFRASTRUCTURE_COST,
        FindingCategory.CACHING,
        FindingCategory.DOCUMENTATION,
        FindingCategory.DEVELOPER_EXPERIENCE,
        FindingCategory.PRODUCT_ENGINEERING,
        FindingCategory.FRONTEND_ENGINEERING,
        FindingCategory.AI_LLM_ENGINEERING,
    ],
)
def test_hiring_signals_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
):
    agent = HiringSignalAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="hiring-signals",
        summary="Found non-hiring issue.",
        findings=[
            Finding(
                category=disallowed_category,
                severity=FindingSeverity.MEDIUM,
                title="Generic issue",
                description="Issue description.",
                impact="Impact description.",
                recommendation="Fix recommendation.",
                confidence=0.8,
                evidence_ids=["ev-7c9d2f4a8b31e612"],
            ),
        ],
    )

    with pytest.raises(
        FindingValidationError,
        match="not allowed for this agent",
    ):
        validator.validate(
            invalid_result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )


def test_hiring_signals_agent_registry_and_dependency_resolution():
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("hiring-signals")
    assert isinstance(agent, HiringSignalAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only hiring-signals resolves to repo_analyst and hiring-signals
    plan = resolver.resolve(["hiring-signals"])
    assert [a.name for a in plan] == ["repository-analyst", "hiring-signals"]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "security" not in agent.dependencies
    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "caching" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
    assert "dependency-security" not in agent.dependencies
    assert "testing" not in agent.dependencies
    assert "observability" not in agent.dependencies
    assert "devops" not in agent.dependencies
    assert "production-readiness" not in agent.dependencies
    assert "infrastructure-cost" not in agent.dependencies
    assert "documentation" not in agent.dependencies
    assert "developer-experience" not in agent.dependencies
    assert "product-engineering" not in agent.dependencies
    assert "frontend-engineering" not in agent.dependencies
    assert "ai-llm-engineering" not in agent.dependencies


def test_hiring_signals_agent_multi_chunk_execution_and_deduplication(tmp_path: Path):
    """Verify run_chunked parses repository into multiple chunks and deduplicates signals."""
    for i in range(3):
        (tmp_path / f"module_{i}.py").write_text(
            f"# Module {i}\ndef process_{i}():\n    pass\n",
            encoding="utf-8",
        )

    state = ReviewState(
        repository=RepositoryAnalyzer(tmp_path).analyze(),
    )
    context = _create_context(tmp_path, state)

    call_count = 0

    class MultiChunkMockLLM:
        def generate_structured(self, system_prompt, user_prompt, response_model):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return AgentResult(
                    agent_name="hiring-signals",
                    summary="Chunk 1 summary.",
                    findings=[
                        Finding(
                            category=FindingCategory.HIRING_SIGNALS,
                            severity=FindingSeverity.INFO,
                            title="[DEMONSTRATED] Modular Layering",
                            description="Clear separation in modules.",
                            impact="Helps code maintainability.",
                            recommendation="Highlight in interview.",
                            confidence=0.92,
                            evidence_ids=["module_0.py"],
                        ),
                        Finding(
                            category=FindingCategory.HIRING_SIGNALS,
                            severity=FindingSeverity.MEDIUM,
                            title="[GAP] Missing CI Workflow",
                            description="No automated GitHub actions.",
                            impact="Reduces release maturity.",
                            recommendation="Add .github/workflows/ci.yml.",
                            confidence=0.88,
                            evidence_ids=["module_0.py"],
                        ),
                    ],
                )
            else:
                return AgentResult(
                    agent_name="hiring-signals",
                    summary="Chunk 2 summary.",
                    findings=[
                        # Same signal as chunk 1 with new file evidence -> must be merged
                        Finding(
                            category=FindingCategory.HIRING_SIGNALS,
                            severity=FindingSeverity.INFO,
                            title="[DEMONSTRATED] Modular Layering",
                            description="Clear separation in modules.",
                            impact="Helps code maintainability.",
                            recommendation="Highlight in interview.",
                            confidence=0.95,
                            evidence_ids=["module_1.py"],
                        ),
                        # New signal
                        Finding(
                            category=FindingCategory.HIRING_SIGNALS,
                            severity=FindingSeverity.LOW,
                            title="[POTENTIAL] Fast Processing Pipeline",
                            description="High throughput potential.",
                            impact="Candidate for live benchmark demo.",
                            recommendation="Run live benchmarks in demo.",
                            confidence=0.85,
                            evidence_ids=["module_1.py"],
                        ),
                    ],
                )

    agent = HiringSignalAgent(llm=MultiChunkMockLLM())

    # Force multi-chunk execution by setting a very small chunk token limit
    result = agent.run_chunked(context, max_chunk_tokens=40)

    assert result.agent_name == "hiring-signals"
    assert call_count >= 2
    assert result.data["chunks_analyzed"] >= 2
    assert result.data["total_files_analyzed"] == 3

    # Deduplicated signals count: 3 unique signals (Modular Layering, Missing CI, Fast Pipeline)
    clean_titles = [
        f.title.replace("[DEMONSTRATED] ", "").replace("[GAP] ", "").replace("[POTENTIAL] ", "")
        for f in result.findings
    ]
    assert len(clean_titles) == 3
    assert "Modular Layering" in clean_titles
    assert "Missing CI Workflow" in clean_titles
    assert "Fast Processing Pipeline" in clean_titles

    # Verify Modular Layering merged evidence from both chunks
    modular_finding = next(f for f in result.findings if "Modular Layering" in f.title)
    # Both module_0 and module_1 evidence IDs should be present
    assert len(modular_finding.evidence_ids) >= 2


def test_hiring_signals_run_chunked_resumes_from_checkpoint(tmp_path: Path):
    from erboard.reporting.html_dashboard import sanitize_project_name
    from erboard.review.checkpoint import (
        HiringSignalsCheckpoint,
        HiringSignalsChunkEntry,
        save_hiring_signals_checkpoint,
    )

    for i in range(2):
        (tmp_path / f"part_{i}.py").write_text(f"x_{i} = 1\n", encoding="utf-8")

    state = ReviewState()
    context = AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=["part_0.py", "part_1.py"],
        review_state=state,
    )

    proj_name = sanitize_project_name(tmp_path.name)
    # Pre-save checkpoint where chunk 1 is already completed
    chk = HiringSignalsCheckpoint(
        project_name=proj_name,
        repository_path=str(tmp_path.resolve()),
        total_chunks=2,
        total_files=2,
        total_tokens=100,
        last_llm_call_timestamp=1000.0,
        completed_chunks={
            "1": HiringSignalsChunkEntry(
                chunk_index=1,
                result={
                    "agent_name": "hiring-signals",
                    "summary": "Chunk 1 summary",
                    "findings": [
                        {
                            "category": "hiring_signals",
                            "severity": "info",
                            "title": "[DEMONSTRATED] Chunk 1 Signal",
                            "description": "Signal in chunk 1.",
                            "impact": "Good.",
                            "recommendation": "Mention.",
                            "confidence": 0.9,
                            "evidence_ids": ["part_0.py"],
                        }
                    ],
                },
                duration_seconds=1.5,
                timestamp=1000.0,
            )
        },
    )
    save_hiring_signals_checkpoint(chk)

    call_count = 0

    class OnlyChunk2LLM(MockLLMProvider):
        def generate_structured(self, system_prompt, user_prompt, response_model):
            nonlocal call_count
            call_count += 1
            return AgentResult(
                agent_name="hiring-signals",
                summary="Chunk 2 summary",
                findings=[
                    Finding(
                        category=FindingCategory.HIRING_SIGNALS,
                        severity=FindingSeverity.INFO,
                        title="[DEMONSTRATED] Chunk 2 Signal",
                        description="Signal in chunk 2.",
                        impact="Good.",
                        recommendation="Mention.",
                        confidence=0.9,
                        evidence_ids=["part_1.py"],
                    )
                ],
            )

    agent = HiringSignalAgent(llm=OnlyChunk2LLM())
    result = agent.run_chunked(context, max_chunk_tokens=30, resume=True)

    # Chunk 1 was restored from checkpoint, so LLM was only called once for chunk 2!
    assert call_count == 1
    titles = [f.title for f in result.findings]
    assert "[DEMONSTRATED] Chunk 1 Signal" in titles
    assert "[DEMONSTRATED] Chunk 2 Signal" in titles


def test_hiring_signals_progress_events_emitted(tmp_path: Path):
    from erboard.progress import (
        AgentCompleted,
        AgentStarted,
        ContextDumpGenerated,
        ReviewPlanResolved,
    )

    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")
    state = ReviewState()
    context = AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=["app.py"],
        review_state=state,
    )

    events: list[Any] = []

    class MockProgress:
        def on_event(self, event: Any) -> None:
            events.append(event)

    agent = HiringSignalAgent(llm=MockLLMProvider())
    result = agent.run_chunked(
        context,
        progress=MockProgress(),
    )

    assert result.agent_name == "hiring-signals"
    event_types = [type(e) for e in events]
    assert ContextDumpGenerated in event_types
    assert ReviewPlanResolved in event_types
    assert AgentStarted in event_types
    assert AgentCompleted in event_types


def test_are_similar_signals_similarity_and_stems():
    from erboard.agents.hiring_signals.agent import are_similar_signals, extract_signal_title_stems

    stems = extract_signal_title_stems(
        "[DEMONSTRATED] Secure Credential Handling and Encryption at Rest"
    )
    assert "credenti" in stems
    assert "encryp" in stems
    assert "rest" in stems
    # Stop/filler words are removed
    assert "handling" not in stems
    assert "and" not in stems

    assert are_similar_signals(
        "Secure Credential Handling and Encryption at Rest",
        "Secure Credential Encryption at Rest",
    )
    assert are_similar_signals(
        "Multi-Layer Anti-Hallucination Factual Validation Engine",
        "Advanced Anti-Hallucination and Grounding Validation Engine",
    )
    assert not are_similar_signals(
        "Rigorous Layered Architecture & Abstraction Boundaries",
        "Strict Database Connection Pooling and Migration Discipline",
    )


def test_hiring_signals_chunked_merges_near_duplicate_signals(tmp_path: Path):
    from erboard.agents.hiring_signals.agent import HiringSignalAgent

    (tmp_path / "mod_a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "mod_b.py").write_text("y = 2\n", encoding="utf-8")

    state = ReviewState()
    context = AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=["mod_a.py", "mod_b.py"],
        review_state=state,
    )

    call_index = 0

    class ChunkMergingLLM(MockLLMProvider):
        def generate_structured(self, system_prompt, user_prompt, response_model):
            nonlocal call_index
            call_index += 1
            if call_index == 1:
                return AgentResult(
                    agent_name="hiring-signals",
                    summary="Chunk 1 summary",
                    findings=[
                        Finding(
                            category=FindingCategory.HIRING_SIGNALS,
                            severity=FindingSeverity.INFO,
                            title=(
                                "[DEMONSTRATED] Secure Credential Handling and Encryption at Rest"
                            ),
                            description="AES-256-GCM encryption in mod_a.",
                            impact="Prevents secret leakage.",
                            recommendation="Highlight in security review.",
                            confidence=0.85,
                            evidence_ids=["mod_a.py"],
                        )
                    ],
                )
            else:
                return AgentResult(
                    agent_name="hiring-signals",
                    summary="Chunk 2 summary",
                    findings=[
                        Finding(
                            category=FindingCategory.HIRING_SIGNALS,
                            severity=FindingSeverity.INFO,
                            title="[DEMONSTRATED] Secure Credential Encryption at Rest",
                            description="Key rotation and masked logging in mod_b.",
                            impact="Prevents secret leakage across boundaries.",
                            recommendation="Highlight in security review.",
                            confidence=0.95,
                            evidence_ids=["mod_b.py"],
                        )
                    ],
                )

    agent = HiringSignalAgent(llm=ChunkMergingLLM())
    result = agent.run_chunked(context, max_chunk_tokens=25)

    # 2 calls executed
    assert call_index == 2
    # The two near-duplicate findings were consolidated into 1 finding!
    assert len(result.findings) == 1
    merged = result.findings[0]
    assert "Secure Credential" in merged.title
    assert merged.confidence == 0.95
    # Evidence from both chunks was merged!
    assert len(merged.evidence_ids) == 2


def test_hiring_signals_chunk_checkpoint_preserves_per_chunk_provider_and_model(
    tmp_path: Path,
) -> None:
    """Resumed chunked hiring-signals run preserves per-chunk provider/model provenance."""
    from erboard.reporting.html_dashboard import sanitize_project_name
    from erboard.review.checkpoint import (
        HiringSignalsCheckpoint,
        HiringSignalsChunkEntry,
        save_hiring_signals_checkpoint,
    )

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    chk_dir = tmp_path / "chk"

    for i in range(2):
        (repo_dir / f"mod_{i}.py").write_text(f"val_{i} = 1\n", encoding="utf-8")

    state = ReviewState()
    context = AgentContext(
        repository_path=str(repo_dir),
        repository_name=repo_dir.name,
        files=["mod_0.py", "mod_1.py"],
        review_state=state,
    )
    proj_name = sanitize_project_name(repo_dir.name)

    chk = HiringSignalsCheckpoint(
        project_name=proj_name,
        repository_path=str(repo_dir.resolve()),
        provider="gemini",
        model="gemini-4-hydrogen",
        total_chunks=2,
        total_files=2,
        total_tokens=100,
        completed_chunks={
            "1": HiringSignalsChunkEntry(
                chunk_index=1,
                provider="gemini",
                model="gemini-4-hydrogen",
                duration_seconds=11.2,
                result={
                    "agent_name": "hiring-signals",
                    "summary": "Chunk 1 summary",
                    "findings": [
                        {
                            "category": "hiring_signals",
                            "severity": "info",
                            "title": "[DEMONSTRATED] Modular Design",
                            "description": "Clean modules in mod_0.",
                            "impact": "High.",
                            "recommendation": "Discuss.",
                            "confidence": 0.9,
                            "evidence_ids": ["mod_0.py"],
                        }
                    ],
                },
            )
        },
    )
    save_hiring_signals_checkpoint(chk, base_dir=chk_dir)

    class SecondProviderLLM(MockLLMProvider):
        def generate_structured(self, system_prompt, user_prompt, response_model):
            return AgentResult(
                agent_name="hiring-signals",
                summary="Chunk 2 summary",
                findings=[
                    Finding(
                        category=FindingCategory.HIRING_SIGNALS,
                        severity=FindingSeverity.INFO,
                        title="[DEMONSTRATED] Modular Design",
                        description="Clean modules across mod_1 as well.",
                        impact="High.",
                        recommendation="Discuss.",
                        confidence=0.95,
                        evidence_ids=["mod_1.py"],
                    ),
                    Finding(
                        category=FindingCategory.HIRING_SIGNALS,
                        severity=FindingSeverity.LOW,
                        title="[POTENTIAL] Benchmark Harness",
                        description="Benchmark hooks in mod_1.",
                        impact="Good.",
                        recommendation="Verify.",
                        confidence=0.8,
                        evidence_ids=["mod_1.py"],
                    ),
                ],
            )

    agent = HiringSignalAgent(
        llm=SecondProviderLLM(),
        provider="openrouter",
        model="anthropic/claude-3.5-sonnet",
    )
    result = agent.run_chunked(
        context,
        max_chunk_tokens=30,
        resume=True,
        checkpoint_dir=chk_dir,
    )

    assert result.data["providers"] == ["gemini", "openrouter"]
    assert result.data["models"] == ["gemini-4-hydrogen", "anthropic/claude-3.5-sonnet"]
    assert result.data["restored_duration_seconds"] == pytest.approx(11.2)

    merged_sig = next(f for f in result.findings if "Modular Design" in f.title)
    assert merged_sig.providers == ["gemini", "openrouter"]
    assert merged_sig.models == ["gemini-4-hydrogen", "anthropic/claude-3.5-sonnet"]

    chunk2_only = next(f for f in result.findings if "Benchmark Harness" in f.title)
    assert chunk2_only.providers == ["openrouter"]
    assert chunk2_only.models == ["anthropic/claude-3.5-sonnet"]


def test_hiring_signals_run_chunked_records_chunk_executions_live_and_resumed(
    tmp_path: Path,
) -> None:
    """run_chunked() records structured per-chunk telemetry for resumed and live chunks."""
    from erboard.llm.models import LLMUsage
    from erboard.reporting.html_dashboard import sanitize_project_name
    from erboard.review.checkpoint import (
        HiringSignalsCheckpoint,
        HiringSignalsChunkEntry,
        save_hiring_signals_checkpoint,
    )

    repo_dir = tmp_path / "repo_exec"
    repo_dir.mkdir()
    chk_dir = tmp_path / "chk_exec"

    for i in range(2):
        (repo_dir / f"mod_{i}.py").write_text(f"value_{i} = {i}\n", encoding="utf-8")

    state = ReviewState()
    context = AgentContext(
        repository_path=str(repo_dir),
        repository_name=repo_dir.name,
        files=["mod_0.py", "mod_1.py"],
        review_state=state,
    )
    proj_name = sanitize_project_name(repo_dir.name)

    chk = HiringSignalsCheckpoint(
        project_name=proj_name,
        repository_path=str(repo_dir.resolve()),
        provider="gemini",
        model="gemini-3.5-flash-lite",
        total_chunks=2,
        total_files=2,
        total_tokens=120,
        completed_chunks={
            "1": HiringSignalsChunkEntry(
                chunk_index=1,
                provider="gemini",
                model="gemini-3.5-flash-lite",
                duration_seconds=3.456,
                usage={"input_tokens": 500, "output_tokens": 120, "total_tokens": 620},
                result={
                    "agent_name": "hiring-signals",
                    "summary": "Chunk 1 summary",
                    "findings": [
                        {
                            "category": "hiring_signals",
                            "severity": "info",
                            "title": "[DEMONSTRATED] Clean Modular Architecture",
                            "description": "Clean modules in mod_0.",
                            "impact": "Maintainable.",
                            "recommendation": "Highlight.",
                            "confidence": 0.9,
                            "evidence_ids": ["mod_0.py"],
                        }
                    ],
                },
            )
        },
    )
    save_hiring_signals_checkpoint(chk, base_dir=chk_dir)

    class LiveChunk2LLM(MockLLMProvider):
        def generate_structured(self, system_prompt, user_prompt, response_model):
            return AgentResult(
                agent_name="hiring-signals",
                summary="Chunk 2 summary",
                usage=LLMUsage(input_tokens=700, output_tokens=200, total_tokens=900),
                findings=[
                    Finding(
                        category=FindingCategory.HIRING_SIGNALS,
                        severity=FindingSeverity.INFO,
                        title="[DEMONSTRATED] Clean Modular Architecture",
                        description="Clean modules in mod_1 too.",
                        impact="Maintainable.",
                        recommendation="Highlight.",
                        confidence=0.95,
                        evidence_ids=["mod_1.py"],
                    ),
                    Finding(
                        category=FindingCategory.HIRING_SIGNALS,
                        severity=FindingSeverity.LOW,
                        title="[POTENTIAL] Benchmark Harness",
                        description="Benchmark hooks in mod_1.",
                        impact="Good.",
                        recommendation="Verify.",
                        confidence=0.8,
                        evidence_ids=["mod_1.py"],
                    ),
                ],
            )

    agent = HiringSignalAgent(
        llm=LiveChunk2LLM(),
        provider="openrouter",
        model="anthropic/claude-3.5-sonnet",
    )
    result = agent.run_chunked(
        context,
        max_chunk_tokens=30,
        resume=True,
        checkpoint_dir=chk_dir,
    )

    chunk_execs = result.data["chunk_executions"]
    assert len(chunk_execs) == 2

    c1, c2 = chunk_execs
    assert c1["chunk_index"] == 1
    assert c1["total_chunks"] == 2
    assert c1["files_count"] >= 1
    assert c1["estimated_tokens"] > 0
    assert c1["duration_seconds"] == pytest.approx(3.456)
    assert c1["input_tokens"] == 500
    assert c1["output_tokens"] == 120
    assert c1["total_tokens"] == 620
    assert c1["raw_signals_count"] == 1
    assert c1["added_signals_count"] == 1
    assert c1["deduplicated_signals_count"] == 0
    assert c1["resumed"] is True
    assert c1["provider"] == "gemini"
    assert c1["model"] == "gemini-3.5-flash-lite"

    assert c2["chunk_index"] == 2
    assert c2["total_chunks"] == 2
    assert c2["files_count"] >= 1
    assert c2["estimated_tokens"] > 0
    assert isinstance(c2["duration_seconds"], float)
    assert c2["duration_seconds"] >= 0.0
    assert c2["input_tokens"] == 700
    assert c2["output_tokens"] == 200
    assert c2["total_tokens"] == 900
    assert c2["raw_signals_count"] == 2
    assert c2["added_signals_count"] == 1
    assert c2["deduplicated_signals_count"] == 1
    assert c2["resumed"] is False
    assert c2["provider"] == "openrouter"
    assert c2["model"] == "anthropic/claude-3.5-sonnet"

    assert result.usage is not None
    assert result.usage.input_tokens == 1200
    assert result.usage.output_tokens == 320
    assert result.usage.total_tokens == 1520


def test_hiring_signals_run_chunked_captures_llm_last_usage_when_result_usage_is_none(
    tmp_path: Path,
) -> None:
    """Regression: live chunk usage exposed via llm.last_usage must not be dropped."""
    from erboard.llm.models import LLMUsage

    (tmp_path / "app_a.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "app_b.py").write_text("b = 2\n", encoding="utf-8")

    state = ReviewState()
    context = AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=["app_a.py", "app_b.py"],
        review_state=state,
    )

    class LastUsageOnlyLLM:
        def __init__(self) -> None:
            self.last_usage: LLMUsage | None = None
            self.calls = 0

        def generate_structured(self, system_prompt, user_prompt, response_model):
            self.calls += 1
            self.last_usage = LLMUsage(input_tokens=1200, output_tokens=300, total_tokens=1500)
            return AgentResult(
                agent_name="hiring-signals",
                summary=f"Chunk {self.calls} summary.",
                usage=None,
                findings=[
                    Finding(
                        category=FindingCategory.HIRING_SIGNALS,
                        severity=FindingSeverity.INFO,
                        title=f"[DEMONSTRATED] Distinct Signal {self.calls}",
                        description=f"Verified detail {self.calls}.",
                        impact="Strong craft.",
                        recommendation="Discuss.",
                        confidence=0.9,
                        evidence_ids=[f"app_{'a' if self.calls == 1 else 'b'}.py"],
                    )
                ],
            )

    llm = LastUsageOnlyLLM()
    agent = HiringSignalAgent(llm=llm, provider="gemini", model="gemini-test")
    result = agent.run_chunked(
        context,
        max_chunk_tokens=30,
        resume=False,
        checkpoint_dir=tmp_path / "chk",
    )

    assert llm.calls == 2
    chunk_execs = result.data["chunk_executions"]
    assert len(chunk_execs) == 2
    for ce in chunk_execs:
        assert ce["input_tokens"] == 1200
        assert ce["output_tokens"] == 300
        assert ce["total_tokens"] == 1500
        assert ce["resumed"] is False

    assert result.usage is not None
    assert result.usage.input_tokens == 2400
    assert result.usage.output_tokens == 600
    assert result.usage.total_tokens == 3000
