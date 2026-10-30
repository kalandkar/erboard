from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from erb.agents.defaults import create_default_agent_registry
from erb.agents.portfolio_hiring import PortfolioHiringAgent
from erb.agents.portfolio_hiring.prompt import (
    PORTFOLIO_HIRING_REVIEW_PROMPT,
)
from erb.core.agent import AgentContext, AgentResult
from erb.core.agent_group import AgentGroup
from erb.core.finding_validator import FindingValidator
from erb.core.findings import Finding, FindingCategory, FindingSeverity
from erb.core.validation import FindingValidationError
from erb.evidence.source_roles import SourceRole
from erb.llm.mock import MockLLMProvider
from erb.llm.models import LLMRequest
from erb.llm.service import LLMService
from erb.repository.analyzer import RepositoryAnalyzer
from erb.review.dependencies import AgentDependencyResolver
from erb.review.state import ReviewState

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


def test_portfolio_hiring_agent_identity():
    agent = PortfolioHiringAgent()

    assert agent.name == "portfolio-hiring"
    assert agent.dependencies == ("repository-analyst",)


def test_portfolio_hiring_agent_name():
    agent = PortfolioHiringAgent()
    assert agent.name == "portfolio-hiring"


def test_portfolio_hiring_agent_depends_on_repository_analyst():
    agent = PortfolioHiringAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_portfolio_hiring_agent_description():
    agent = PortfolioHiringAgent()
    assert len(agent.description) > 0
    assert "portfolio" in agent.description.lower() or "hiring" in agent.description.lower()
    assert agent.group == AgentGroup.PORTFOLIO_HIRING
    assert "portfolio-hiring" in agent.tags
    assert "portfolio" in agent.tags
    assert "technical-depth" in agent.tags
    assert "credibility" in agent.tags


def test_portfolio_hiring_agent_allows_only_portfolio_hiring():
    agent = PortfolioHiringAgent()

    assert agent.allowed_categories == {
        FindingCategory.PORTFOLIO_HIRING,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.PORTFOLIO_HIRING},
    )


def test_portfolio_hiring_agent_is_registered():
    agents = build_agent_registry()

    matches = [agent for agent in agents if agent.name == "portfolio-hiring"]

    assert len(matches) == 1


def test_portfolio_hiring_prompt_covers_core_portfolio_areas():
    prompt = PORTFOLIO_HIRING_REVIEW_PROMPT

    assert "engineering signal" in prompt.lower()
    assert "reproducibility" in prompt.lower()
    assert "benchmark claims" in prompt.lower()
    assert "credibility" in prompt.lower()
    assert "architecture" in prompt.lower()
    assert "technical depth" in prompt.lower()


def test_portfolio_hiring_prompt_prohibits_subjective_hiring_judgments():
    prompt = PORTFOLIO_HIRING_REVIEW_PROMPT

    assert "Do not predict whether the author will receive an interview or job offer" in prompt
    assert "Do not assign a portfolio score" in prompt
    assert "Do not rank the author against other candidates" in prompt
    assert "hireable" in prompt.lower()
    assert "unhireable" in prompt.lower()
    assert "Do not compare the project against hypothetical candidates" in prompt


def test_portfolio_hiring_prompt_enforces_technology_neutrality():
    prompt = PORTFOLIO_HIRING_REVIEW_PROMPT

    assert "Do not require GitHub Actions" in prompt
    assert "Docker" in prompt
    assert "Kubernetes" in prompt


def test_portfolio_hiring_prompt_defines_specialist_boundaries():
    prompt = PORTFOLIO_HIRING_REVIEW_PROMPT

    assert "Documentation reviews documentation correctness" in prompt
    assert "Developer Experience reviews the experience of developers" in prompt
    assert "Architecture reviews technical architecture" in prompt


def test_portfolio_hiring_agent_evidence_policy():
    agent = PortfolioHiringAgent()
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


def test_portfolio_hiring_prompt_covers_18_categories_and_4_states():
    prompt = PORTFOLIO_HIRING_REVIEW_PROMPT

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


def test_portfolio_hiring_agent_provider_agnostic():
    import erb.agents.portfolio_hiring.agent as port_module

    source = Path(port_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_portfolio_hiring_agent_run_produces_structured_findings(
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
              "category": "portfolio_hiring",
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
    agent = PortfolioHiringAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "portfolio-hiring"
    assert result.summary == ("README benchmark claims lack reproducible methodology or harness.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.PORTFOLIO_HIRING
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
def test_portfolio_hiring_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
):
    agent = PortfolioHiringAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="portfolio-hiring",
        summary="Found non-portfolio issue.",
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


def test_portfolio_hiring_agent_registry_and_dependency_resolution():
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("portfolio-hiring")
    assert isinstance(agent, PortfolioHiringAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only portfolio-hiring resolves to repo_analyst and portfolio-hiring
    plan = resolver.resolve(["portfolio-hiring"])
    assert [a.name for a in plan] == ["repository-analyst", "portfolio-hiring"]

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


def test_portfolio_hiring_agent_multi_chunk_execution_and_deduplication(tmp_path: Path):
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
                    agent_name="portfolio-hiring",
                    summary="Chunk 1 summary.",
                    findings=[
                        Finding(
                            category=FindingCategory.PORTFOLIO_HIRING,
                            severity=FindingSeverity.INFO,
                            title="[DEMONSTRATED] Modular Layering",
                            description="Clear separation in modules.",
                            impact="Helps code maintainability.",
                            recommendation="Highlight in interview.",
                            confidence=0.92,
                            evidence_ids=["module_0.py"],
                        ),
                        Finding(
                            category=FindingCategory.PORTFOLIO_HIRING,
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
                    agent_name="portfolio-hiring",
                    summary="Chunk 2 summary.",
                    findings=[
                        # Same signal as chunk 1 with new file evidence -> must be merged
                        Finding(
                            category=FindingCategory.PORTFOLIO_HIRING,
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
                            category=FindingCategory.PORTFOLIO_HIRING,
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

    agent = PortfolioHiringAgent(llm=MultiChunkMockLLM(), chunk_wait_seconds=0.0)

    # Force multi-chunk execution by setting a very small chunk token limit
    result = agent.run_chunked(context, max_chunk_tokens=40, chunk_wait_seconds=0.0)

    assert result.agent_name == "portfolio-hiring"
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


def test_portfolio_hiring_run_chunked_resumes_from_checkpoint(tmp_path: Path):
    from erb.reporting.html_dashboard import sanitize_project_name
    from erb.review.checkpoint import (
        PortfolioCheckpoint,
        PortfolioChunkEntry,
        save_portfolio_checkpoint,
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
    chk = PortfolioCheckpoint(
        project_name=proj_name,
        repository_path=str(tmp_path.resolve()),
        total_chunks=2,
        total_files=2,
        total_tokens=100,
        last_llm_call_timestamp=1000.0,
        completed_chunks={
            "1": PortfolioChunkEntry(
                chunk_index=1,
                result={
                    "agent_name": "portfolio-hiring",
                    "summary": "Chunk 1 summary",
                    "findings": [
                        {
                            "category": "portfolio-hiring",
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
    save_portfolio_checkpoint(chk)

    call_count = 0

    class OnlyChunk2LLM(MockLLMProvider):
        def generate_structured(self, system_prompt, user_prompt, response_model):
            nonlocal call_count
            call_count += 1
            return AgentResult(
                agent_name="portfolio-hiring",
                summary="Chunk 2 summary",
                findings=[
                    Finding(
                        category=FindingCategory.PORTFOLIO_HIRING,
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

    agent = PortfolioHiringAgent(llm=OnlyChunk2LLM(), chunk_wait_seconds=0.0)
    result = agent.run_chunked(context, max_chunk_tokens=30, chunk_wait_seconds=0.0, resume=True)

    # Chunk 1 was restored from checkpoint, so LLM was only called once for chunk 2!
    assert call_count == 1
    titles = [f.title for f in result.findings]
    assert "[DEMONSTRATED] Chunk 1 Signal" in titles
    assert "[DEMONSTRATED] Chunk 2 Signal" in titles


def test_portfolio_hiring_progress_events_emitted(tmp_path: Path):
    from erb.progress import (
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

    agent = PortfolioHiringAgent(llm=MockLLMProvider(), chunk_wait_seconds=0.0)
    result = agent.run_chunked(
        context,
        chunk_wait_seconds=0.0,
        progress=MockProgress(),
    )

    assert result.agent_name == "portfolio-hiring"
    event_types = [type(e) for e in events]
    assert ContextDumpGenerated in event_types
    assert ReviewPlanResolved in event_types
    assert AgentStarted in event_types
    assert AgentCompleted in event_types


def test_are_similar_signals_similarity_and_stems():
    from erb.agents.portfolio_hiring.agent import are_similar_signals, extract_signal_title_stems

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


def test_portfolio_hiring_chunked_merges_near_duplicate_signals(tmp_path: Path):
    from erb.agents.portfolio_hiring.agent import PortfolioHiringAgent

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
                    agent_name="portfolio-hiring",
                    summary="Chunk 1 summary",
                    findings=[
                        Finding(
                            category=FindingCategory.PORTFOLIO_HIRING,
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
                    agent_name="portfolio-hiring",
                    summary="Chunk 2 summary",
                    findings=[
                        Finding(
                            category=FindingCategory.PORTFOLIO_HIRING,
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

    agent = PortfolioHiringAgent(llm=ChunkMergingLLM(), chunk_wait_seconds=0.0)
    result = agent.run_chunked(context, max_chunk_tokens=25, chunk_wait_seconds=0.0)

    # 2 calls executed
    assert call_index == 2
    # The two near-duplicate findings were consolidated into 1 finding!
    assert len(result.findings) == 1
    merged = result.findings[0]
    assert "Secure Credential" in merged.title
    assert merged.confidence == 0.95
    # Evidence from both chunks was merged!
    assert len(merged.evidence_ids) == 2
