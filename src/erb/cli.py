from pathlib import Path

import typer
from rich.console import Console
from rich.json import JSON

from erb.agents.repository_analyst.agent import (
    RepositoryAnalystAgent,
)
from erb.core.agent import AgentContext
from erb.evidence.selector import EvidenceSelector
from erb.llm.runtime import create_llm_service
from erb.repository.analyzer import RepositoryAnalyzer

app = typer.Typer(
    name="erb",
    help="AI-powered engineering review board.",
)

console = Console()

REPOSITORY_ARGUMENT = typer.Argument(
    ...,
    exists=True,
    file_okay=False,
    dir_okay=True,
    readable=True,
)


@app.command()
def version() -> None:
    """Display the ERB version."""
    from erb import __version__

    console.print(
        f"Engineering Review Board {__version__}",
    )


@app.command()
def hello() -> None:
    """Verify that the CLI is working."""
    console.print(
        "Engineering Review Board is ready.",
    )


@app.command()
def analyze(
    repository: Path = REPOSITORY_ARGUMENT,
) -> None:
    """Analyze repository structure."""

    intelligence = RepositoryAnalyzer(
        repository,
    ).analyze()

    console.print(
        JSON(
            intelligence.model_dump_json(
                indent=2,
            )
        )
    )


@app.command()
def evidence(
    repository: Path = REPOSITORY_ARGUMENT,
) -> None:
    """Display selected repository evidence."""

    intelligence = RepositoryAnalyzer(
        repository,
    ).analyze()

    context = EvidenceSelector(
        repository,
    ).select(
        intelligence,
    )

    console.print(
        JSON(
            context.model_dump_json(
                indent=2,
            )
        )
    )


@app.command()
def review(
    repository: Path = REPOSITORY_ARGUMENT,
) -> None:
    """Run an AI engineering review."""

    intelligence = RepositoryAnalyzer(
        repository,
    ).analyze()

    context = AgentContext(
        repository_path=str(repository.resolve()),
        repository_name=intelligence.repository_name,
        languages=intelligence.languages,
        frameworks=intelligence.frameworks,
        files=intelligence.files,
        metadata={
            "package_managers": intelligence.package_managers,
            "dependency_manifests": (intelligence.dependency_manifests),
            "infrastructure_files": (intelligence.infrastructure_files),
            "ci_files": intelligence.ci_files,
            "documentation_files": (intelligence.documentation_files),
            "test_files": intelligence.test_files,
            "characteristics": intelligence.characteristics,
        },
    )

    agent = RepositoryAnalystAgent(
        create_llm_service(),
    )

    if not agent.should_run(context):
        raise typer.BadParameter("Repository contains no reviewable files.")

    result = agent.run(
        context,
    )

    console.print(
        JSON(
            result.model_dump_json(
                indent=2,
            )
        )
    )


if __name__ == "__main__":
    app()
