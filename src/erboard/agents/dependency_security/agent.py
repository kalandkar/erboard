from __future__ import annotations

from erboard.agents.dependency_security.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erboard.context.builder import ReviewContextBuilder
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.findings import FindingCategory
from erboard.evidence.budget import EvidenceProfile
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.source_roles import SourceRole
from erboard.llm.provider import LLMProvider
from erboard.llm.service import LLMService


class DependencySecurityAgent(Agent):
    """Review dependency and software supply-chain security using repository evidence."""

    name = "dependency-security"
    description = (
        "Reviews dependency and software supply-chain security, "
        "including dependency integrity, lockfiles, package sources, "
        "build scripts, and reproducibility."
    )

    def __init__(
        self,
        llm: LLMProvider | LLMService | None = None,
        *,
        llm_service: LLMService | None = None,
    ) -> None:
        provider = llm if llm is not None else llm_service
        self.llm = provider
        self.llm_service = provider

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.DEPENDENCY_SECURITY

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "dependencies",
                "supply-chain",
                "packages",
                "lockfiles",
                "pinning",
                "build",
                "provenance",
            },
        )

    @property
    def allowed_finding_categories(
        self,
    ) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.DEPENDENCY_SECURITY})

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=True,
            include_infrastructure=True,
            include_ci=True,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            source_roles=[
                SourceRole.CONFIGURATION,
                SourceRole.ENTRYPOINT,
                SourceRole.GENERIC,
            ],
            max_files=24,
            max_source_lines=200,
            source_context_lines=10,
            profile=EvidenceProfile.OPS,
            focus_terms=(
                "pyproject",
                "package",
                "lock",
                "requirements",
                "workflow",
                "docker",
                "install",
                "cargo",
                "go",
            ),
        )

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        review_state = context.review_state
        if review_state is None:
            raise ValueError(
                "Review state is required for dependency security review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for dependency security review.",
            )

        context_builder = ReviewContextBuilder()
        review_context = context_builder.build(
            agent=self,
            repository_path=context.repository_path,
            instructions=USER_INSTRUCTIONS,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        prompt = context_builder.format_for_llm(review_context)

        result = self.llm.generate_structured(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            response_model=AgentResult,
        )

        findings = [
            (
                finding.model_copy(
                    update={"category": FindingCategory.DEPENDENCY_SECURITY},
                )
                if finding.category == FindingCategory.DEPENDENCIES
                else finding
            )
            for finding in result.findings
        ]

        return result.model_copy(
            update={
                "agent_name": self.name,
                "findings": findings,
            },
        )
