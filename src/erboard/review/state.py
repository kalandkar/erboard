from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from erboard.core.agent import AgentResult
from erboard.evidence.models import EvidenceItem
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.execution import ReviewExecution
from erboard.synthesis.models import ReviewSynthesis, SourceFinding


class ReviewState(BaseModel):
    """Mutable state shared across a repository review."""

    repository: RepositoryIntelligence | None = None

    agent_results: dict[str, AgentResult] = Field(
        default_factory=dict,
    )

    agent_evidence_ids: dict[str, set[str]] = Field(
        default_factory=dict,
    )

    evidence_catalog: dict[str, EvidenceItem] = Field(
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

    repository_manifest: str | None = Field(
        default=None,
        exclude=True,
    )

    def get_repository_manifest(self) -> str:
        """Build and cache the agent-invariant repository manifest in memory."""
        if self.repository_manifest is None:
            if self.repository is None:
                return ""
            from erboard.context.manifest import build_repository_manifest

            self.repository_manifest = build_repository_manifest(self.repository)
        return self.repository_manifest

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

    @property
    def _evidence_catalog(self) -> dict[str, EvidenceItem]:
        """Lookup dictionary for evidence items."""
        return self.evidence_catalog

    def register_evidence_items(
        self,
        items: Iterable[EvidenceItem],
    ) -> None:
        """Register full EvidenceItem objects into the central catalog."""
        for item in items:
            self.evidence_catalog[item.evidence_id] = item

    def get_evidence_item(
        self,
        evidence_id: str,
    ) -> EvidenceItem | None:
        """Return an EvidenceItem from the catalog if registered."""
        return self.evidence_catalog.get(evidence_id)

    def register_evidence(
        self,
        agent_name: str,
        evidence_ids: set[str] | Iterable[str] | Iterable[EvidenceItem],
    ) -> None:
        """Record the evidence IDs supplied to an agent."""
        ids: set[str] = set()
        for item in evidence_ids:
            if isinstance(item, EvidenceItem):
                self.evidence_catalog[item.evidence_id] = item
                ids.add(item.evidence_id)
            else:
                ids.add(str(item))
        self.agent_evidence_ids[agent_name] = ids

    def register_agent_evidence(
        self,
        agent_name: str,
        evidence_ids: set[str] | Iterable[str] | Iterable[EvidenceItem],
    ) -> None:
        """Record evidence supplied to an agent (backward-compatible alias)."""
        self.register_evidence(agent_name, evidence_ids)

    def evidence_ids_for(
        self,
        agent_name: str,
    ) -> set[str]:
        """Return a copy of the evidence IDs supplied to an agent."""

        return set(self.agent_evidence_ids.get(agent_name, set()))

    def get_agent_evidence(
        self,
        agent_name: str,
    ) -> set[str]:
        """Return a copy of the evidence IDs supplied to an agent (backward-compatible alias)."""
        return self.evidence_ids_for(agent_name)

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
