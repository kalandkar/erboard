from pathlib import Path

from erb.core.agent import AgentContext
from erb.repository.analyzer import RepositoryAnalyzer


def build_agent_context(
    repository_path: str | Path,
) -> AgentContext:
    """Build the shared agent context for a repository."""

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
            "characteristics": intelligence.characteristics,
        },
    )
