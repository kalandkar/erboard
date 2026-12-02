from pathlib import Path
from typing import Any

from erboard.core.agent import AgentContext
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.state import ReviewState


def build_agent_context(
    repository_path: str | Path,
    review_state: ReviewState | None = None,
    llm: Any = None,
) -> AgentContext:
    """Build the shared agent context for a repository."""

    intelligence: RepositoryIntelligence

    if review_state is not None:
        intelligence = review_state.repository
    else:
        intelligence = RepositoryAnalyzer(
            Path(repository_path),
        ).analyze()

    return AgentContext(
        repository_path=intelligence.repository_path,
        repository_name=intelligence.repository_name,
        languages=intelligence.languages,
        frameworks=intelligence.frameworks,
        files=intelligence.files,
        metadata={
            "package_managers": intelligence.package_managers,
            "dependency_manifests": intelligence.dependency_manifests,
            "infrastructure_files": intelligence.infrastructure_files,
            "ci_files": intelligence.ci_files,
            "documentation_files": intelligence.documentation_files,
            "test_files": intelligence.test_files,
            "external_docs_urls": intelligence.external_docs_urls,
            "characteristics": intelligence.characteristics,
            "application_context": intelligence.application_context.model_dump(),
        },
        review_state=review_state,
        llm=llm,
    )
