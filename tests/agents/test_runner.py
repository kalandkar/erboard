import json
from pathlib import Path

import pytest

from erboard.agents.defaults import (
    create_default_agent_registry,
)
from erboard.agents.registry import AgentRegistry
from erboard.agents.runner import AgentRunner
from erboard.context.agent_context import build_agent_context
from erboard.core.agent import (
    Agent,
    AgentContext,
    AgentResult,
)
from erboard.core.findings import (
    Finding,
    FindingCategory,
    FindingSeverity,
)
from erboard.core.validation import FindingValidationError
from erboard.evidence.models import EvidenceItem, EvidenceType
from erboard.llm.mock import MockLLMProvider
from erboard.llm.service import LLMService
from erboard.progress import (
    AgentCompleted,
    AgentStarted,
    CLIProgressReporter,
    RepositoryAnalysisCompleted,
    RepositoryAnalysisStarted,
    ReviewCancelled,
    ReviewCompleted,
    ReviewPlanResolved,
    ReviewStarted,
    SynthesisCompleted,
    SynthesisStarted,
)
from erboard.review.checkpoint import get_checkpoint_path
from erboard.review.execution import AgentExecutionStatus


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
    assert "application_context" in context.metadata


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
        "hiring-signals",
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


class InterruptAgent(Agent):
    name = "interrupt-agent"
    description = "Raises KeyboardInterrupt on run."

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        raise KeyboardInterrupt()


class DummyAgent(Agent):
    def __init__(self, name: str, should_interrupt: bool = False) -> None:
        self.name = name
        self.description = f"Dummy agent {name}"
        self.should_interrupt = should_interrupt

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        if self.should_interrupt:
            raise KeyboardInterrupt()
        return AgentResult(
            agent_name=self.name,
            summary=f"Result from {self.name}",
            findings=[],
        )


def test_runner_cancellation_emits_cancelled_event(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    reporter = CLIProgressReporter()

    runner = AgentRunner(
        agents=[InterruptAgent()],
        progress=reporter,
    )

    with pytest.raises(KeyboardInterrupt):
        runner.run_review(tmp_path)

    event_types = [type(e) for e in reporter.events]
    assert event_types == [
        ReviewStarted,
        RepositoryAnalysisStarted,
        RepositoryAnalysisCompleted,
        ReviewPlanResolved,
        AgentStarted,
        ReviewCancelled,
    ]
    assert AgentCompleted not in event_types
    assert SynthesisStarted not in event_types
    assert SynthesisCompleted not in event_types
    assert ReviewCompleted not in event_types


def test_runner_cancellation_completed_agents_accurate(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    reporter = CLIProgressReporter()

    agents = [
        DummyAgent(name="agent-1"),
        DummyAgent(name="agent-2"),
        DummyAgent(name="agent-3", should_interrupt=True),
        DummyAgent(name="agent-4"),
        DummyAgent(name="agent-5"),
    ]

    runner = AgentRunner(
        agents=agents,
        progress=reporter,
    )

    with pytest.raises(KeyboardInterrupt):
        runner.run_review(tmp_path)

    cancelled_event = next(e for e in reporter.events if isinstance(e, ReviewCancelled))
    assert cancelled_event.completed_agents == 2
    assert cancelled_event.total_agents == 5


def test_runner_cancellation_preserves_completed_work(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")

    agents = [
        DummyAgent(name="agent-1"),
        DummyAgent(name="agent-2"),
        DummyAgent(name="agent-3", should_interrupt=True),
    ]

    runner = AgentRunner(
        agents=agents,
    )

    with pytest.raises(KeyboardInterrupt):
        runner.run_review(tmp_path)

    assert runner.state is not None
    assert len(runner.state.agent_results) == 2
    assert runner.state.get_result("agent-1") is not None
    assert runner.state.get_result("agent-2") is not None
    assert runner.state.get_result("agent-3") is None


class PathEvidenceAgent(Agent):
    name = "path-evidence-agent"
    description = "Returns findings with raw file paths instead of ev-... hashes."

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.ARCHITECTURE})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        if context.review_state is not None:
            item = EvidenceItem(
                evidence_id="ev-0123456789abcdef",
                evidence_type=EvidenceType.SOURCE,
                path="app.py",
                content="print('test')",
                relevance=1.0,
                reason="Main script",
            )
            context.review_state.register_evidence_items([item])
            context.review_state.register_evidence(self.name, {item.evidence_id})

        return AgentResult(
            agent_name=self.name,
            summary="Findings with raw file paths",
            findings=[
                Finding(
                    category=FindingCategory.ARCHITECTURE,
                    severity=FindingSeverity.HIGH,
                    title="Path finding",
                    description="Desc",
                    impact="Impact",
                    recommendation="Rec",
                    confidence=0.9,
                    evidence_ids=["app.py", "./app.py:10-20"],
                )
            ],
        )


class MixedFindingsAgent(Agent):
    name = "mixed-findings-agent"
    description = "Returns one valid finding and one invalid finding."

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.ARCHITECTURE})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        valid_eid = "ev-1111222233334444"
        if context.review_state is not None:
            item = EvidenceItem(
                evidence_id=valid_eid,
                evidence_type=EvidenceType.SOURCE,
                path="app.py",
                content="print('test')",
                relevance=1.0,
                reason="Main script",
            )
            context.review_state.register_evidence_items([item])
            context.review_state.register_evidence(self.name, {valid_eid})

        return AgentResult(
            agent_name=self.name,
            summary="Mixed findings",
            findings=[
                Finding(
                    category=FindingCategory.ARCHITECTURE,
                    severity=FindingSeverity.HIGH,
                    title="Valid finding",
                    description="Desc",
                    impact="Impact",
                    recommendation="Rec",
                    confidence=0.9,
                    evidence_ids=[valid_eid],
                ),
                Finding(
                    category=FindingCategory.SECURITY,  # disallowed category!
                    severity=FindingSeverity.CRITICAL,
                    title="Invalid finding",
                    description="Desc",
                    impact="Impact",
                    recommendation="Rec",
                    confidence=0.9,
                    evidence_ids=[valid_eid],
                ),
            ],
        )


class FailingSpecialistAgent(Agent):
    name = "failing-specialist"
    description = "Specialist that fails with an exception."

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        raise RuntimeError("Specialist execution failed unexpectedly")


class CountedAgent(Agent):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"Agent {name}"
        self.call_count = 0

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        self.call_count += 1
        return AgentResult(
            agent_name=self.name,
            summary=f"Result from {self.name}",
            findings=[],
        )


def test_runner_coerces_path_evidence_ids_before_validation(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    runner = AgentRunner(agents=[PathEvidenceAgent()])
    state = runner.run_review(tmp_path)
    res = state.get_result("path-evidence-agent")
    assert res is not None
    assert len(res.findings) == 1
    finding = res.findings[0]
    assert len(finding.evidence_ids) == 1
    assert finding.evidence_ids[0].startswith("ev-")


def test_runner_rescues_valid_findings_when_subset_fails(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    runner = AgentRunner(agents=[MixedFindingsAgent()])
    state = runner.run_review(tmp_path)
    res = state.get_result("mixed-findings-agent")
    assert res is not None
    assert len(res.findings) == 1
    assert res.findings[0].title == "Valid finding"


def test_runner_non_foundation_error_isolation(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    a1 = DummyAgent(name="agent-1")
    a2 = FailingSpecialistAgent()
    a3 = DummyAgent(name="agent-3")

    runner = AgentRunner(
        agents=[a1, a2, a3],
        fail_fast=False,
    )
    state = runner.run_review(tmp_path)
    assert state.execution.status == AgentExecutionStatus.COMPLETED
    assert len(state.execution.agents) == 3
    assert state.execution.agents[0].status == AgentExecutionStatus.COMPLETED
    assert state.execution.agents[1].status == AgentExecutionStatus.FAILED
    assert state.execution.agents[1].error == "Specialist execution failed unexpectedly"
    assert state.execution.agents[2].status == AgentExecutionStatus.COMPLETED


def test_runner_incremental_checkpoint_and_resume(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    a1 = CountedAgent(name="counted-1")
    a2 = DummyAgent(name="agent-2", should_interrupt=True)
    chk_dir = tmp_path / "chk_reports"

    runner1 = AgentRunner(agents=[a1, a2])
    with pytest.raises(KeyboardInterrupt):
        runner1.run_review(tmp_path, checkpoint_dir=chk_dir, resume=True)

    assert a1.call_count == 1
    chk_file = get_checkpoint_path(tmp_path.name, base_dir=chk_dir)
    assert chk_file.is_file()

    # Second run with resume=True and non-interrupting a2
    a2_ok = DummyAgent(name="agent-2", should_interrupt=False)
    runner2 = AgentRunner(agents=[a1, a2_ok])
    state = runner2.run_review(tmp_path, checkpoint_dir=chk_dir, resume=True)

    assert a1.call_count == 1  # Was restored from checkpoint, not run again!
    assert state.execution.status == AgentExecutionStatus.COMPLETED
    assert state.get_result("counted-1") is not None
    assert state.get_result("agent-2") is not None

    # Checkpoint should be deleted upon successful completion
    assert not chk_file.is_file()


def test_runner_checkpoint_preservation_when_cleanup_false(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    a1 = CountedAgent(name="counted-1")
    chk_dir = tmp_path / "chk_reports"

    runner = AgentRunner(agents=[a1])
    state = runner.run_review(
        tmp_path,
        checkpoint_dir=chk_dir,
        resume=True,
        cleanup_checkpoint=False,
    )
    assert state.execution.status == AgentExecutionStatus.COMPLETED
    chk_file = get_checkpoint_path(tmp_path.name, base_dir=chk_dir)
    # Checkpoint is preserved on disk until explicitly deleted
    assert chk_file.is_file()


def test_runner_checkpoint_preserved_on_synthesis_failure(tmp_path: Path) -> None:
    from unittest.mock import patch

    (tmp_path / "app.py").write_text("print('test')", encoding="utf-8")
    a1 = CountedAgent(name="counted-1")
    chk_dir = tmp_path / "chk_reports"

    runner = AgentRunner(agents=[a1])
    with (
        patch(
            "erboard.synthesis.agent.ReviewSynthesisAgent.synthesize",
            side_effect=RuntimeError("Synthesis unexpected crash"),
        ),
        pytest.raises(RuntimeError, match="Synthesis unexpected crash"),
    ):
        runner.run_review(tmp_path, checkpoint_dir=chk_dir, resume=True)

    chk_file = get_checkpoint_path(tmp_path.name, base_dir=chk_dir)
    assert chk_file.is_file()


def test_runner_recovery_pass_heals_transient_503_specialist_before_synthesis(
    tmp_path: Path,
) -> None:
    """Transient LLMProviderError on a specialist triggers end-of-loop recovery before synthesis."""
    from unittest.mock import patch

    from erboard.core.agent_group import AgentGroup
    from erboard.llm.errors import LLMProviderError
    from erboard.llm.models import LLMUsage
    from erboard.progress import AgentRecoveryStarted, ReviewCompleted
    from erboard.synthesis.models import ReviewSynthesis

    class Transient503Agent(Agent):
        def __init__(self) -> None:
            self.name = "scalability"
            self.description = "Scalability reviewer"
            self.call_count = 0

        @property
        def group(self) -> AgentGroup:
            return AgentGroup.PERFORMANCE

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            self.call_count += 1
            if self.call_count == 1:
                raise LLMProviderError("Gemini request failed: 503 UNAVAILABLE. High demand.")
            return AgentResult(
                agent_name=self.name,
                summary="Recovered cleanly",
                findings=[],
                usage=LLMUsage(input_tokens=40, output_tokens=20, total_tokens=60),
            )

    (tmp_path / "app.py").write_text("print('ok')", encoding="utf-8")
    chk_dir = tmp_path / "chk_reports"
    events: list[object] = []

    class CaptureProgress:
        def on_event(self, event: object) -> None:
            events.append(event)

    c1 = CountedAgent(name="repository-analyst")
    transient = Transient503Agent()
    c2 = CountedAgent(name="security")

    runner = AgentRunner(
        agents=[c1, transient, c2],
        progress=CaptureProgress(),
        fail_fast=False,
    )
    with patch(
        "erboard.synthesis.agent.ReviewSynthesisAgent.synthesize",
        return_value=ReviewSynthesis(executive_summary="Clean synthesis"),
    ):
        state = runner.run_review(tmp_path, checkpoint_dir=chk_dir, cleanup_checkpoint=True)

    assert transient.call_count == 2
    assert any(
        isinstance(ev, AgentRecoveryStarted) and ev.agent_names == ("scalability",) for ev in events
    )
    completed_ev = next(ev for ev in events if isinstance(ev, ReviewCompleted))
    assert completed_ev.successful_agents == 3
    assert completed_ev.failed_agents == 0

    scal_exec = next(ex for ex in state.execution.agents if ex.agent_name == "scalability")
    assert scal_exec.status == AgentExecutionStatus.COMPLETED
    assert scal_exec.error is None
    assert scal_exec.usage is not None
    assert scal_exec.usage.total_tokens == 60
    assert state.metadata.get("incomplete_review") is False
    # Clean recovery deletes checkpoint
    assert not get_checkpoint_path(tmp_path.name, base_dir=chk_dir).exists()


def test_runner_partial_completion_retains_checkpoint_and_resumes_only_failed_agent(
    tmp_path: Path,
) -> None:
    """When a specialist fails, retain checkpoint.json and resume only the missing agent."""
    from unittest.mock import patch

    from erboard.core.agent_group import AgentGroup
    from erboard.llm.errors import LLMProviderError
    from erboard.synthesis.models import ReviewSynthesis

    class ToggleFailingAgent(Agent):
        def __init__(self, should_fail: bool = True) -> None:
            self.name = "scalability"
            self.description = "Scalability reviewer"
            self.should_fail = should_fail
            self.call_count = 0

        @property
        def group(self) -> AgentGroup:
            return AgentGroup.PERFORMANCE

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            self.call_count += 1
            if self.should_fail:
                raise LLMProviderError("503 UNAVAILABLE persistent outage")
            return AgentResult(agent_name=self.name, summary="Succeeded on resume", findings=[])

    (tmp_path / "app.py").write_text("print('ok')", encoding="utf-8")
    chk_dir = tmp_path / "chk_reports"

    a1 = CountedAgent(name="repository-analyst")
    a2 = CountedAgent(name="security")
    toggle = ToggleFailingAgent(should_fail=True)

    runner = AgentRunner(agents=[a1, a2, toggle], fail_fast=False)
    with patch(
        "erboard.synthesis.agent.ReviewSynthesisAgent.synthesize",
        return_value=ReviewSynthesis(executive_summary="Partial synthesis"),
    ):
        partial_state = runner.run_review(
            tmp_path, checkpoint_dir=chk_dir, resume=True, cleanup_checkpoint=True
        )

    chk_file = get_checkpoint_path(tmp_path.name, base_dir=chk_dir)
    assert chk_file.is_file()
    assert partial_state.metadata["incomplete_review"] is True
    assert partial_state.metadata["failed_agent_names"] == ["scalability"]
    assert partial_state.metadata["checkpoint_retained"] is True
    assert a1.call_count == 1
    assert a2.call_count == 1

    # Re-run with scalability now healed: completed agents are skipped, checkpoint deleted
    toggle.should_fail = False
    toggle.call_count = 0
    with patch(
        "erboard.synthesis.agent.ReviewSynthesisAgent.synthesize",
        return_value=ReviewSynthesis(executive_summary="Full synthesis"),
    ):
        clean_state = runner.run_review(
            tmp_path, checkpoint_dir=chk_dir, resume=True, cleanup_checkpoint=True
        )

    assert a1.call_count == 1  # Not re-run
    assert a2.call_count == 1  # Not re-run
    assert toggle.call_count == 1  # Only missing/failed agent ran
    assert clean_state.metadata["incomplete_review"] is False
    assert not chk_file.exists()


def test_runner_synthesis_fallback_retains_checkpoint_and_retries_only_synthesis(
    tmp_path: Path,
) -> None:
    """When synthesis falls back on LLM error, retain checkpoint.json and retry synthesis."""
    from erboard.llm.errors import LLMProviderError
    from erboard.synthesis.models import ReviewSynthesis, SynthesizedFinding

    (tmp_path / "app.py").write_text("print('ok')", encoding="utf-8")
    chk_dir = tmp_path / "chk_reports"

    class ArchitectureWithFindingAgent(CountedAgent):
        def run(self, context: AgentContext) -> AgentResult:
            self.call_count += 1
            ev = EvidenceItem(
                evidence_id="ev-0000000000000001",
                path="app.py",
                evidence_type=EvidenceType.SOURCE,
                content="print('ok')",
                line_start=1,
                line_end=1,
                relevance=0.9,
                reason="entry",
            )
            assert context.review_state is not None
            context.review_state.register_evidence(self.name, [ev])
            finding = Finding(
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                title="Sample architectural issue",
                description="Coupling observed",
                impact="Harder to evolve",
                recommendation="Decouple module",
                confidence=0.9,
                evidence_ids=[ev.evidence_id],
            )
            return AgentResult(agent_name=self.name, summary="1 finding", findings=[finding])

    a1 = CountedAgent(name="repository-analyst")
    a2 = ArchitectureWithFindingAgent(name="architecture")

    class FailingSynthesisLLM:
        debug = False
        last_usage = None

        def generate_structured(self, *args: object, **kwargs: object) -> object:
            raise LLMProviderError("503 UNAVAILABLE during synthesis")

    runner1 = AgentRunner(agents=[a1, a2], llm=FailingSynthesisLLM(), fail_fast=False)
    state1 = runner1.run_review(
        tmp_path, checkpoint_dir=chk_dir, resume=True, cleanup_checkpoint=True
    )

    chk_file = get_checkpoint_path(tmp_path.name, base_dir=chk_dir)
    assert chk_file.is_file()
    assert state1.synthesis is not None
    assert state1.synthesis.used_deterministic_fallback is True
    assert state1.metadata["synthesis_fallback"] is True
    assert state1.metadata["incomplete_review"] is True
    assert state1.metadata["checkpoint_retained"] is True
    assert a1.call_count == 1
    assert a2.call_count == 1

    # Re-run: specialists restore from checkpoint (0 calls); primary synthesis heals & cleans up
    class WorkingSynthesisLLM:
        debug = False
        last_usage = None

        def reset_usage(self) -> None:
            pass

        def generate_structured(self, *args: object, **kwargs: object) -> ReviewSynthesis:
            return ReviewSynthesis(
                executive_summary="Healed LLM synthesis",
                findings=[
                    SynthesizedFinding(
                        title="Sample architectural issue",
                        summary="Coupling observed",
                        impact="Harder to evolve",
                        recommendation="Decouple module",
                        category=FindingCategory.ARCHITECTURE,
                        severity=FindingSeverity.MEDIUM,
                        confidence=0.9,
                        finding_ids=["architecture:0"],
                        evidence_ids=["ev-0000000000000001"],
                    )
                ],
            )

    runner2 = AgentRunner(agents=[a1, a2], llm=WorkingSynthesisLLM(), fail_fast=False)
    state2 = runner2.run_review(
        tmp_path, checkpoint_dir=chk_dir, resume=True, cleanup_checkpoint=True
    )

    assert a1.call_count == 1
    assert a2.call_count == 1
    assert state2.synthesis is not None
    assert state2.synthesis.used_deterministic_fallback is False
    assert state2.metadata["incomplete_review"] is False
    assert not chk_file.exists()


def test_runner_ollama_404_renders_ollama_panel_never_vertex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.llm.errors import AuthCircuitBreakerError

    monkeypatch.setenv("ERB_VERTEX_API_KEY", "AQ.test1234abcd")

    class FailingOllamaAgent(Agent):
        name = "test-agent"
        description = "Test agent failing with Ollama 404"

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            raise Exception("Ollama request failed: 404 model 'gpt-oss:120b' not found")

    runner = AgentRunner(
        agents=[FailingOllamaAgent()],
        llm=None,
        provider="ollama",
        model="gpt-oss:120b",
    )

    with pytest.raises(AuthCircuitBreakerError):
        runner.run_review(tmp_path)

    captured = capsys.readouterr()
    err = captured.err
    assert "Ollama Request Error" in err
    assert "✗ Ollama model not found: 'gpt-oss:120b' (HTTP 404)." in err
    assert "ollama pull gpt-oss:120b" in err
    assert "ollama list" in err
    assert "Vertex AI Request Error" not in err
    assert "--vertex-location" not in err
    assert "ERB_VERTEX_API_KEY" not in err
    assert "AQ." not in err


def test_runner_ollama_cloud_model_404_renders_signin_guidance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.llm.errors import AuthCircuitBreakerError

    monkeypatch.setenv("ERB_VERTEX_API_KEY", "AQ.test1234abcd")

    class FailingOllamaCloudAgent(Agent):
        name = "test-cloud-agent"
        description = "Test agent failing with Ollama cloud 404"

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            raise Exception("Ollama request failed: 404 model 'nemotron-3-super:cloud' not found")

    runner = AgentRunner(
        agents=[FailingOllamaCloudAgent()],
        llm=None,
        provider="ollama",
        model="nemotron-3-super:cloud",
    )

    with pytest.raises(AuthCircuitBreakerError):
        runner.run_review(tmp_path)

    captured = capsys.readouterr()
    err = captured.err
    assert "Ollama Request Error" in err
    assert "✗ Ollama model not found: 'nemotron-3-super:cloud' (HTTP 404)." in err
    assert "ollama pull nemotron-3-super:cloud" in err
    assert "ollama signin" in err
    assert "Vertex AI" not in err


def test_runner_vertex_404_still_triggers_vertex_panel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from erboard.core.agent import Agent, AgentContext, AgentResult
    from erboard.llm.errors import AuthCircuitBreakerError

    monkeypatch.setenv("ERB_VERTEX_API_KEY", "AQ.test1234abcd")

    class FailingVertexAgent(Agent):
        name = "vertex-agent"
        description = "Test agent failing with Vertex 404"

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            raise Exception("404 Model gemini-2.5-pro not found in location global")

    runner = AgentRunner(
        agents=[FailingVertexAgent()],
        llm=None,
        provider="vertex-ai",
        model="gemini-2.5-pro",
    )

    with pytest.raises(AuthCircuitBreakerError):
        runner.run_review(tmp_path)

    captured = capsys.readouterr()
    err = captured.err
    assert "Vertex AI Request Error" in err
    assert "--vertex-location" in err


def test_runner_mixed_model_resume_preserves_provenance_and_cumulative_duration(
    tmp_path: Path,
) -> None:
    """Resuming from checkpoint with another provider/model preserves original provenance
    and computes cumulative duration (restored agents + current session + synthesis)."""
    from unittest.mock import patch

    from erboard.core.agent_group import AgentGroup
    from erboard.llm.errors import LLMProviderError
    from erboard.llm.models import LLMUsage
    from erboard.review.timing import ReviewClock
    from erboard.synthesis.models import ReviewSynthesis

    (tmp_path / "app.py").write_text("print('ok')", encoding="utf-8")
    chk_dir = tmp_path / "chk_reports"

    class TimedAgent(Agent):
        def __init__(
            self,
            name: str,
            *,
            duration: float,
            should_fail: bool = False,
            ticks: list[float] | None = None,
        ) -> None:
            self.name = name
            self.description = f"Timed agent {name}"
            self.duration = duration
            self.should_fail = should_fail
            self.ticks = ticks if ticks is not None else [0.0]

        @property
        def group(self) -> AgentGroup:
            return AgentGroup.QUALITY

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            self.ticks[0] += self.duration
            if self.should_fail:
                raise LLMProviderError("Timeout under gemini-4-hydrogen")
            return AgentResult(
                agent_name=self.name,
                summary=f"{self.name} done",
                findings=[],
                usage=LLMUsage(input_tokens=500, output_tokens=100, total_tokens=600),
            )

    class FakeClock(ReviewClock):
        def __init__(self, ticks: list[float]) -> None:
            self._ticks = ticks

        def monotonic(self) -> float:
            return self._ticks[0]

    t1 = [0.0]
    clock1 = FakeClock(t1)
    a1 = TimedAgent("repository-analyst", duration=10.0, ticks=t1)
    a2 = TimedAgent("security", duration=20.0, ticks=t1)
    a3 = TimedAgent("developer-experience", duration=5.0, should_fail=True, ticks=t1)

    runner1 = AgentRunner(
        agents=[a1, a2, a3],
        provider="gemini",
        model="gemini-4-hydrogen",
        clock=clock1,
        fail_fast=False,
    )
    with patch(
        "erboard.synthesis.agent.ReviewSynthesisAgent.synthesize",
        return_value=ReviewSynthesis(executive_summary="Partial"),
    ):
        runner1.run_review(tmp_path, checkpoint_dir=chk_dir, resume=True, cleanup_checkpoint=True)

    # Resume with openrouter / gemini-3.5-flash-lite and healed developer-experience
    t2 = [0.0]
    clock2 = FakeClock(t2)
    a1_resumed = TimedAgent("repository-analyst", duration=10.0, ticks=t2)
    a2_resumed = TimedAgent("security", duration=20.0, ticks=t2)
    a3_healed = TimedAgent("developer-experience", duration=4.5, should_fail=False, ticks=t2)

    def fake_synth(source_findings: object) -> ReviewSynthesis:
        t2[0] += 3.0
        return ReviewSynthesis(executive_summary="Complete")

    runner2 = AgentRunner(
        agents=[a1_resumed, a2_resumed, a3_healed],
        llm=_create_mock_llm(),
        provider="openrouter",
        model="gemini-3.5-flash-lite",
        clock=clock2,
        fail_fast=False,
    )
    with patch("erboard.synthesis.agent.ReviewSynthesisAgent.synthesize", side_effect=fake_synth):
        state2 = runner2.run_review(
            tmp_path, checkpoint_dir=chk_dir, resume=True, cleanup_checkpoint=True
        )

    assert state2.execution is not None
    by_name = {ex.agent_name: ex for ex in state2.execution.agents}
    # Restored agents retain original gemini / gemini-4-hydrogen
    assert by_name["repository-analyst"].provider == "gemini"
    assert by_name["repository-analyst"].model == "gemini-4-hydrogen"
    assert by_name["security"].provider == "gemini"
    assert by_name["security"].model == "gemini-4-hydrogen"
    # Resumed agent + synthesis record new provider/model
    assert by_name["developer-experience"].provider == "openrouter"
    assert by_name["developer-experience"].model == "gemini-3.5-flash-lite"
    assert state2.execution.synthesis_provider == "openrouter"
    assert state2.execution.synthesis_model == "gemini-3.5-flash-lite"

    # Cumulative duration: 10s + 20s (restored) + 4.5s + 3.0s (session) = 37.5s = 37500ms
    assert state2.execution.duration_ms == pytest.approx(37500.0, abs=1.0)
