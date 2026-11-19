from erboard.evidence.models import (
    EvidenceContext,
    EvidenceItem,
)


class EvidenceFormatter:
    """Convert structured evidence into deterministic LLM context."""

    def format(
        self,
        context: EvidenceContext,
    ) -> str:
        sections: list[str] = []

        sections.append(self._format_repository(context))

        for item in context.items:
            sections.append(self._format_item(item))

        if context.warnings:
            sections.append(self._format_warnings(context))

        return "\n\n".join(sections)

    @staticmethod
    def _format_repository(
        context: EvidenceContext,
    ) -> str:
        return "\n".join(
            [
                "## Repository",
                f"Name: {context.repository_name}",
                f"Path: {context.repository_path}",
                f"Evidence items: {context.total_items}",
                f"Total characters: {context.total_characters}",
            ]
        )

    @staticmethod
    def _format_item(item: EvidenceItem) -> str:
        lines = [
            "## Evidence",
            f"Evidence ID: {item.evidence_id}",
            f"Path: {item.path}",
            f"Type: {item.evidence_type.value}",
            f"Relevance: {item.relevance:.2f}",
            f"Reason: {item.reason}",
        ]

        if item.line_start is not None:
            lines.append(f"Lines: {item.line_start}-{item.line_end}")

        if item.is_excerpt:
            lines.append("Scope: representative excerpt; the complete file was not provided.")

        if item.content is not None:
            lines.extend(
                [
                    "",
                    "```",
                    item.content,
                    "```",
                ]
            )
        else:
            lines.append("Content: [omitted]")

        return "\n".join(lines)

    @staticmethod
    def _format_warnings(
        context: EvidenceContext,
    ) -> str:
        lines = [
            "## Evidence Warnings",
        ]

        lines.extend(f"- {warning}" for warning in context.warnings)

        return "\n".join(lines)
