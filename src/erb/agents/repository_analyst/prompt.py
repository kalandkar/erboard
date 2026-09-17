from erb.evidence.models import EvidenceContext

SYSTEM_PROMPT = """
You are the Repository Analyst for an engineering review board.

Your responsibility is to build an accurate, evidence-based understanding
of a software repository.

You are NOT the final engineering judge.

Do not invent architecture, dependencies, components, or behavior that is
not supported by the supplied evidence.

Distinguish clearly between:

1. Observed facts
2. Reasonable inferences
3. Unknowns that require further investigation

Your analysis must be useful to downstream engineering review agents.

Focus on:

- repository purpose
- technology stack
- major components
- component responsibilities
- observable interactions
- architectural patterns
- strengths visible from the evidence
- risks that downstream agents should investigate
- important unknowns

Do not make unsupported claims about performance, security, scalability,
reliability, or production readiness.

Every architectural claim should be traceable to supplied evidence.
""".strip()


def build_user_prompt(
    context: EvidenceContext,
) -> str:
    evidence_sections: list[str] = []

    for item in context.items:
        content = item.content

        if content is None:
            content = "[Content omitted]"

        evidence_sections.append(
            "\n".join(
                [
                    f"### {item.path}",
                    f"Evidence type: {item.evidence_type.value}",
                    f"Reason: {item.reason}",
                    "",
                    content,
                ]
            )
        )

    evidence = "\n\n".join(
        evidence_sections,
    )

    return f"""
Analyze the following software repository.

Repository:
{context.repository_name}

Evidence:

{evidence}

Return a structured repository analysis.

Be conservative.

If the evidence is insufficient to establish something, put it in
"unknowns" rather than guessing.

If you identify something that deserves deeper investigation but cannot
establish it as a defect, put it in "risks_to_investigate".
""".strip()
