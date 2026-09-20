import json
from pathlib import Path

import typer
from rich.console import Console
from rich.json import JSON

from erb.agents.defaults import (
    create_default_agent_registry,
)
from erb.agents.runner import AgentRunner
from erb.context.agent_context import build_agent_context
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

    llm_service = create_llm_service()

    registry = create_default_agent_registry(
        llm_service,
    )

    runner = AgentRunner(
        registry,
    )

    context = build_agent_context(
        repository,
    )

    results = runner.run_all(
        context,
    )

    console.print(
        JSON(
            json.dumps(
                [
                    result.model_dump(
                        mode="json",
                    )
                    for result in results
                ],
                indent=2,
            )
        )
    )


if __name__ == "__main__":
    app()
