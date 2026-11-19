from pathlib import Path

from erboard.context.builder import ReviewContextBuilder
from erboard.context.prior_results import PriorResultsFormatter
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.state import ReviewState


def test_formatter_formats_prior_results() -> None:
    architecture_result = AgentResult(
        agent_name="architecture",
        summary="Architecture review completed.",
        findings=[
            Finding(
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.MEDIUM,
                title="Layer coupling",
                description="Application code directly depends on infrastructure.",
                impact="Makes changes harder to isolate.",
                recommendation="Introduce a boundary where appropriate.",
                confidence=0.91,
                evidence_ids=["ev-1111111111111111"],
            ),
        ],
    )

    formatted = PriorResultsFormatter().format(
        {"architecture": architecture_result},
    )

    assert "Agent: architecture" in formatted
    assert "Layer coupling" in formatted
    assert "ev-1111111111111111" in formatted


def test_formatter_handles_no_prior_results() -> None:
    assert PriorResultsFormatter().format({}) == "No prior agent findings are available."


class AgentA(Agent):
    @property
    def name(self) -> str:
        return "agent-a"

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ()

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="A completed.")


class AgentB(Agent):
    @property
    def name(self) -> str:
        return "agent-b"

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("agent-a",)

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="B completed.")


class AgentC(Agent):
    @property
    def name(self) -> str:
        return "agent-c"

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ()

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="C completed.")


class AgentCTransitive(Agent):
    @property
    def name(self) -> str:
        return "agent-c"

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("agent-b",)

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        return AgentResult(agent_name=self.name, summary="C completed.")


def test_dependency_isolation(tmp_path: Path) -> None:
    agent_a_result = AgentResult(agent_name="agent-a", summary="A completed.")
    agent_c_result = AgentResult(agent_name="agent-c", summary="C completed.")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)
    state.add_result(agent_a_result)
    state.add_result(agent_c_result)

    agent_b = AgentB()
    context = ReviewContextBuilder().build(
        agent=agent_b,
        repository_path=str(tmp_path),
        instructions="Review.",
        intelligence=intelligence,
        review_state=state,
    )

    assert set(context.prior_results) == {"agent-a"}
    assert "agent-c" not in context.prior_results


def test_transitive_isolation(tmp_path: Path) -> None:
    agent_a_result = AgentResult(agent_name="agent-a", summary="A completed.")
    agent_b_result = AgentResult(agent_name="agent-b", summary="B completed.")

    intelligence = RepositoryAnalyzer(tmp_path).analyze()
    state = ReviewState(repository=intelligence)
    state.add_result(agent_a_result)
    state.add_result(agent_b_result)

    agent_c = AgentCTransitive()
    context_for_c = ReviewContextBuilder().build(
        agent=agent_c,
        repository_path=str(tmp_path),
        instructions="Review.",
        intelligence=intelligence,
        review_state=state,
    )

    assert set(context_for_c.prior_results) == {"agent-b"}
