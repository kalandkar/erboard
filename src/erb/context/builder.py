from pathlib import Path

from erb.context.models import ReviewContext
from erb.core.agent import Agent
from erb.evidence.formatter import EvidenceFormatter
from erb.evidence.selector import EvidenceSelector
from erb.repository.analyzer import RepositoryAnalyzer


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
    ) -> ReviewContext:
        path = Path(repository_path)

        intelligence = RepositoryAnalyzer(
            path,
        ).analyze()

        evidence_context = EvidenceSelector(
            path,
            policy=agent.evidence_policy,
        ).select(
            intelligence,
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
