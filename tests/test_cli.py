from typer.testing import CliRunner

from erb.cli import app

runner = CliRunner()


def test_hello() -> None:
    result = runner.invoke(app, ["hello"])

    assert result.exit_code == 0
    assert "Engineering Review Board is ready." in result.stdout


def test_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert "Engineering Review Board 0.1.0" in result.stdout
