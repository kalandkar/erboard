from datetime import UTC, datetime

from pydantic import BaseModel, Field

from erb.core.agent import AgentResult
from erb.repository.intelligence import RepositoryIntelligence


class ReviewState(BaseModel):
    """Mutable state shared across a repository review."""

    repository: RepositoryIntelligence

    agent_results: dict[str, AgentResult] = Field(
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
