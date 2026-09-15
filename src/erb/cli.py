import typer
from rich.console import Console

app = typer.Typer(
    name="erb",
    help="AI-powered engineering review board.",
)

console = Console()


@app.command()
def version() -> None:
    """Display the ERB version."""
    from erb import __version__

    console.print(f"Engineering Review Board {__version__}")


@app.command()
def hello() -> None:
    """Verify that the CLI is working."""
    console.print("Engineering Review Board is ready.")


if __name__ == "__main__":
    app()
