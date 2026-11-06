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
from erb.evidence.models import EvidenceItem, EvidenceType
from erb.llm.mock import MockLLMProvider
from erb.llm.service import LLMService
from erb.progress import (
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
from erb.review.checkpoint import get_checkpoint_path
from erb.review.execution import AgentExecutionStatus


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
            "erb.synthesis.agent.ReviewSynthesisAgent.synthesize",
            side_effect=RuntimeError("Synthesis unexpected crash"),
        ),
        pytest.raises(RuntimeError, match="Synthesis unexpected crash"),
    ):
        runner.run_review(tmp_path, checkpoint_dir=chk_dir, resume=True)

    chk_file = get_checkpoint_path(tmp_path.name, base_dir=chk_dir)
    assert chk_file.is_file()

