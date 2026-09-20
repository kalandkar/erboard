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

    def completed_agents(self) -> list[str]:
        """Return completed agent names in deterministic order."""

        return sorted(
            self.agent_results,
        )
