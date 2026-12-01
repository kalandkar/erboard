from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from erboard.context.models import ReviewContext
from erboard.context.prior_results import PriorResultsFormatter
from erboard.core.agent import Agent, AgentContext
from erboard.evidence.formatter import EvidenceFormatter
from erboard.evidence.models import EvidenceItem
from erboard.evidence.selector import EvidenceSelector
from erboard.repository.intelligence import RepositoryIntelligence

if TYPE_CHECKING:
    from erboard.review.state import ReviewState


class ReviewContextBuilder:
    """Build deterministic LLM context for an engineering agent."""

    def __init__(
        self,
        evidence_formatter: EvidenceFormatter | None = None,
    ) -> None:
        self.evidence_formatter = evidence_formatter or EvidenceFormatter()
        self.prior_results_formatter = PriorResultsFormatter()

    @staticmethod
    def _format_application_context_directive(application_context: Any) -> str | None:
        if not application_context:
            return None

        valid_types: list[str] = []
        if isinstance(application_context, str):
            valid_types = [
                t.strip()
                for t in application_context.split()
                if t.strip() and t.strip().lower() != "unknown"
            ]
        elif isinstance(application_context, dict):
            raw_types = application_context.get("types") or application_context.get(
                "application_types"
            )
            if isinstance(raw_types, list):
                valid_types = [
                    str(t).strip()
                    for t in raw_types
                    if str(t).strip() and str(t).strip().lower() != "unknown"
                ]
            elif isinstance(raw_types, str) and raw_types.strip():
                valid_types = [
                    t.strip()
                    for t in raw_types.split()
                    if t.strip() and t.strip().lower() != "unknown"
                ]
        elif hasattr(application_context, "types"):
            raw_types = application_context.types
            if isinstance(raw_types, list):
                valid_types = [
                    str(t).strip()
                    for t in raw_types
                    if str(t).strip() and str(t).strip().lower() != "unknown"
                ]
        elif isinstance(application_context, (list, tuple, set)):
            valid_types = [
                str(t).strip()
                for t in application_context
                if str(t).strip() and str(t).strip().lower() != "unknown"
            ]

        if not valid_types:
            return None

        classification = " ".join(t.upper() for t in valid_types)

        return (
            "REPOSITORY APPLICATION CONTEXT\n\n"
            f"ERBoard has classified this repository as: {classification}.\n\n"
            "Use this classification when evaluating the repository.\n"
            "Evaluate findings against the actual application context and available evidence.\n"
            "Do not assume capabilities, requirements, deployment models, or architectural\n"
            "patterns that are not supported by repository evidence.\n"
            "Do not substitute a different application context."
        )

    def build(
        self,
        agent: Agent,
        repository_path: str | AgentContext | None = None,
        instructions: str | None = None,
        intelligence: RepositoryIntelligence | None = None,
        review_state: ReviewState | None = None,
        application_context: Any = None,
    ) -> ReviewContext:
        if isinstance(repository_path, AgentContext):
            agent_context = repository_path
            resolved_repo_path = agent_context.repository_path
            resolved_instructions = instructions if instructions is not None else ""
            resolved_review_state = review_state or agent_context.review_state
            if intelligence is not None:
                resolved_intelligence = intelligence
            elif resolved_review_state is not None:
                resolved_intelligence = resolved_review_state.repository
            else:
                resolved_intelligence = RepositoryIntelligence(
                    repository_path=agent_context.repository_path,
                    repository_name=agent_context.repository_name,
                    files=agent_context.files,
                    languages=agent_context.languages,
                    frameworks=agent_context.frameworks,
                )
            if application_context is not None:
                resolved_app_context = application_context
            else:
                resolved_app_context = agent_context.metadata.get("application_context")
        else:
            resolved_repo_path = str(repository_path) if repository_path is not None else ""
            resolved_instructions = instructions or ""
            resolved_review_state = review_state
            if intelligence is not None:
                resolved_intelligence = intelligence
            elif resolved_review_state is not None:
                resolved_intelligence = resolved_review_state.repository
            else:
                resolved_intelligence = RepositoryIntelligence(
                    repository_path=resolved_repo_path,
                    repository_name=Path(resolved_repo_path).name if resolved_repo_path else "",
                )
            if application_context is not None:
                resolved_app_context = application_context
            elif hasattr(resolved_intelligence, "application_context"):
                resolved_app_context = resolved_intelligence.application_context
            else:
                resolved_app_context = None

        selector = EvidenceSelector(
            Path(resolved_repo_path),
            policy=agent.evidence_policy,
            agent_name=agent.name,
        )
        evidence_context = selector.select(
            resolved_intelligence,
        )

        prior_results = {}

        if resolved_review_state is not None:
            if selector.redacted_files:
                raw_redacted = resolved_review_state.metadata.get("_redacted_files")
                redacted_map: dict[str, int] = (
                    dict(raw_redacted) if isinstance(raw_redacted, dict) else {}
                )
                for file_path, count in selector.redacted_files.items():
                    if file_path not in redacted_map or count > redacted_map[file_path]:
                        redacted_map[file_path] = count
                resolved_review_state.metadata["_redacted_files"] = redacted_map

            resolved_review_state.register_evidence_items(
                evidence_context.items,
            )
            resolved_review_state.register_evidence(
                agent.name,
                {item.evidence_id for item in evidence_context.items},
            )

            for dependency in agent.dependencies:
                result = resolved_review_state.get_result(dependency)

                if result is not None:
                    prior_results[dependency] = result

        evidence = self.evidence_formatter.format(
            evidence_context,
        )

        context_directive = self._format_application_context_directive(resolved_app_context)
        if context_directive:
            if resolved_instructions:
                final_instructions = f"{resolved_instructions}\n\n{context_directive}"
            else:
                final_instructions = context_directive
        else:
            final_instructions = resolved_instructions

        return ReviewContext(
            repository_name=resolved_intelligence.repository_name,
            repository_path=resolved_intelligence.repository_path,
            instructions=final_instructions,
            evidence=evidence,
            evidence_items=list(evidence_context.items),
            prior_results=prior_results,
        )

    @staticmethod
    def _format_evidence_item_for_llm(item: EvidenceItem) -> str:
        start = item.line_start or 1
        if item.content is not None:
            raw_lines = item.content.splitlines()
            total_content_lines = len(raw_lines)
            end = (
                item.line_end
                if item.line_end is not None
                else (start + total_content_lines - 1 if total_content_lines > 0 else start)
            )
            numbered_lines = [f"{start + idx:>4} | {line}" for idx, line in enumerate(raw_lines)]
            content_str = "\n".join(numbered_lines)
        else:
            end = item.line_end or start
            content_str = "[omitted]"

        ev_type = (
            item.evidence_type.value if hasattr(item.evidence_type, "value") else item.evidence_type
        )
        lines = [
            "## Evidence",
            f"Evidence ID: {item.evidence_id}",
            f"Path: {item.path}",
            f"Lines: {start}-{end}",
            f"Type: {ev_type}",
            f"Relevance: {item.relevance:.2f}",
            f"Reason: {item.reason}",
        ]
        if item.is_excerpt:
            lines.append("Scope: representative excerpt; the complete file was not provided.")
        if item.content is not None:
            lines.extend(["", "```", content_str, "```"])
        else:
            lines.append("Content: [omitted]")
        return "\n".join(lines)

    def format_for_llm(
        self,
        context: ReviewContext,
    ) -> str:
        """Render the controlled review context supplied to an LLM."""

        prior_results = self.prior_results_formatter.format(context.prior_results)

        if getattr(context, "evidence_items", None):
            evidence_section_content = "\n\n".join(
                self._format_evidence_item_for_llm(item) for item in context.evidence_items
            )
        else:
            evidence_section_content = context.evidence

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
                        evidence_section_content,
                    ]
                ),
                "\n".join(
                    [
                        "Provenance Rule",
                        "===============",
                        'For every finding, "evidence_ids" MUST contain ONLY the exact '
                        '"ev-..." Evidence IDs supplied in the evidence blocks above '
                        '(for example, "ev-68f3b408be484263"). '
                        'NEVER place raw file paths (such as "backend/app/main.py") '
                        'inside "evidence_ids".',
                        "",
                        "LINE CITATION RULE (MANDATORY): For every finding, populate "
                        '"evidence_citations" with '
                        '{"evidence_id": "<ev-...>", "line_start": <int>, "line_end": <int>} '
                        "pinpointing the EXACT 1-based line numbers from the "
                        "numbered lines above where the issue occurs (include 2–3 lines of "
                        "immediate surrounding context). NEVER cite line 1 to EOF on a "
                        "multi-section file unless the entire file itself is defective, and "
                        "NEVER attach lockfiles or unrelated reference files unless citing "
                        "the exact defective lines inside them.",
                        "",
                        "SECRET REDACTION NOTE: ERBoard automatically replaces detected "
                        "hardcoded secret literals locally with <REDACTED_SECRET:<type>> before "
                        "sending code to the LLM. Treat <REDACTED_SECRET:...> in production "
                        "source or config files (outside obvious unit tests/examples) as "
                        "confirmed evidence of a hardcoded credential vulnerability — do NOT "
                        "dismiss it as a safe placeholder.",
                    ]
                ),
            ]
        )
