from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from erb.context.models import ReviewContext
from erb.context.prior_results import PriorResultsFormatter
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
        self.prior_results_formatter = PriorResultsFormatter()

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

        prior_results = {}

        if review_state is not None:
            review_state.register_evidence(
                agent.name,
                {item.evidence_id for item in evidence_context.items},
            )

            for dependency in agent.dependencies:
                result = review_state.get_result(dependency)

                if result is not None:
                    prior_results[dependency] = result

        evidence = self.evidence_formatter.format(
            evidence_context,
        )

        return ReviewContext(
            repository_name=intelligence.repository_name,
            repository_path=intelligence.repository_path,
            instructions=instructions,
            evidence=evidence,
            prior_results=prior_results,
        )

    def format_for_llm(
        self,
        context: ReviewContext,
    ) -> str:
        """Render the controlled review context supplied to an LLM."""

        prior_results = self.prior_results_formatter.format(context.prior_results)

        return "\n\n".join(
            [
                "\n".join(
                    [
                        "Repository",
                        "==========",
                        f"Name: {context.repository_name}",
                        f"Path: {context.repository_path}",
                    ]
                ),
                "\n".join(
                    [
                        "Review Instructions",
                        "===================",
                        context.instructions,
                    ]
                ),
                "\n".join(
                    [
                        "Prior Agent Findings",
                        "====================",
                        "The following findings were produced by agents that this review\n"
                        "depends on.\n\n"
                        "Treat them as prior analysis, not as authoritative facts.\n\n"
                        "Use them only when relevant to your review.\n\n"
                        "Do not blindly repeat them.\n\n"
                        "Do not assume a prior finding is correct without supporting evidence.",
                        "",
                        prior_results,
                    ]
                ),
                "\n".join(
                    [
                        "Evidence",
                        "========",
                        context.evidence,
                    ]
                ),
            ]
        )
