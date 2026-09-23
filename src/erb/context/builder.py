from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from erb.context.models import ReviewContext
from erb.core.agent import Agent
from erb.evidence.formatter import EvidenceFormatter
from erb.evidence.selector import EvidenceSelector
from erb.repository.intelligence import RepositoryIntelligence

if TYPE_CHECKING:
    from erb.review.state import ReviewState


class ReviewContextBuilder:
    """Build deterministic LLM context for an engineering agent."""

    def __init__(
        self,
        evidence_formatter: EvidenceFormatter | None = None,
    ) -> None:
        self.evidence_formatter = evidence_formatter or EvidenceFormatter()

    def build(
        self,
        agent: Agent,
        repository_path: str,
        instructions: str,
        intelligence: RepositoryIntelligence,
        review_state: ReviewState | None = None,
    ) -> ReviewContext:
        evidence_context = EvidenceSelector(
            Path(repository_path),
            policy=agent.evidence_policy,
        ).select(
            intelligence,
        )

        if review_state is not None:
            review_state.register_evidence(
                agent.name,
                {item.evidence_id for item in evidence_context.items},
            )

        evidence = self.evidence_formatter.format(
            evidence_context,
        )

        return ReviewContext(
            repository_name=intelligence.repository_name,
            repository_path=intelligence.repository_path,
            instructions=instructions,
            evidence=evidence,
        )
