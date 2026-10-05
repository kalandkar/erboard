from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from erb.core.agent import AgentResult
from erb.repository.intelligence import RepositoryIntelligence
from erb.review.execution import ReviewExecution
from erb.synthesis.models import ReviewSynthesis, SourceFinding


class ReviewState(BaseModel):
    """Mutable state shared across a repository review."""

    repository: RepositoryIntelligence

    agent_results: dict[str, AgentResult] = Field(
        default_factory=dict,
    )

    agent_evidence_ids: dict[str, set[str]] = Field(
        default_factory=dict,
    )

    skipped_agents: set[str] = Field(
        default_factory=set,
    )

    started_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
    )

    metadata: dict[str, object] = Field(
        default_factory=dict,
    )

    execution: ReviewExecution | None = None

    synthesis: ReviewSynthesis | None = None

    source_findings: list[SourceFinding] = Field(
        default_factory=list,
    )

    def add_result(
        self,
        result: AgentResult,
    ) -> None:
        """Store or replace an agent result."""

        self.agent_results[result.agent_name] = result

    def get_result(
        self,
        agent_name: str,
    ) -> AgentResult | None:
        """Return a previously produced agent result."""

        return self.agent_results.get(agent_name)

    def has_result(
        self,
        agent_name: str,
    ) -> bool:
        """Return whether an agent has already produced a result."""

        return agent_name in self.agent_results

    def register_evidence(
        self,
        agent_name: str,
        evidence_ids: set[str],
    ) -> None:
        """Record the evidence IDs supplied to an agent."""

        self.agent_evidence_ids[agent_name] = set(evidence_ids)

    def evidence_ids_for(
        self,
        agent_name: str,
    ) -> set[str]:
        """Return a copy of the evidence IDs supplied to an agent."""

        return set(self.agent_evidence_ids.get(agent_name, set()))

    def mark_skipped(
        self,
        agent_name: str,
    ) -> None:
        """Record that an agent did not run."""

        self.skipped_agents.add(agent_name)

    def was_skipped(
        self,
        agent_name: str,
    ) -> bool:
        """Return whether an agent was skipped."""

        return agent_name in self.skipped_agents

    def completed_agents(self) -> list[str]:
        """Return completed agent names in deterministic order."""

        return sorted(
            self.agent_results,
        )

    def collect_source_findings(self) -> list[SourceFinding]:
        """Collect all specialist findings as deterministic SourceFinding instances."""

        collected: list[SourceFinding] = []

        if self.execution is not None:
            for execution_agent in self.execution.agents:
                if execution_agent.result is not None:
                    agent_name = execution_agent.agent_name or execution_agent.result.agent_name
                    for index, finding in enumerate(execution_agent.result.findings):
                        collected.append(
                            SourceFinding.from_finding(
                                finding,
                                agent_name=agent_name,
                                index=index,
                            ),
                        )
            return collected

        for agent_name in self.completed_agents():
            result = self.agent_results.get(agent_name)
            if result is not None:
                for index, finding in enumerate(result.findings):
                    collected.append(
                        SourceFinding.from_finding(
                            finding,
                            agent_name=agent_name,
                            index=index,
                        ),
                    )

        return collected
