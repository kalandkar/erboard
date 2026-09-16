from pathlib import Path

import typer
from rich.console import Console
from rich.json import JSON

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


if __name__ == "__main__":
    app()
