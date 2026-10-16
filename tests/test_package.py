from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from importlib.metadata import entry_points, metadata, version
from pathlib import Path

import typer

import erb
from erb.cli import app


def _get_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def test_package_version_consistency() -> None:
    """Verify __version__ in erb matches pyproject.toml and package metadata."""
    root = _get_project_root()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    toml_version = pyproject["project"]["version"]

    assert erb.__version__ == toml_version
    assert version("engineering-review-board") == toml_version


def test_package_metadata_contract() -> None:
    """Verify package metadata adheres to specification."""
    meta = metadata("engineering-review-board")
    assert meta["Name"] == "engineering-review-board"
    assert meta["Version"] == erb.__version__
    assert meta["Requires-Python"] == ">=3.13"

    root = _get_project_root()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = pyproject["project"]["scripts"]
    assert "erb" in scripts
    assert scripts["erb"] == "erb.cli:app"


def test_cli_entry_point_is_typer_app() -> None:
    """Verify that the entry point script points to a valid Typer application."""
    eps = entry_points(group="console_scripts")
    erb_ep = next((ep for ep in eps if ep.name == "erb"), None)
    assert erb_ep is not None
    assert erb_ep.value == "erb.cli:app"

    # Verify the referenced object is a Typer instance
    target = erb_ep.load()
    assert isinstance(target, typer.Typer)
    assert target is app


def test_declared_dependencies_cover_all_external_imports() -> None:
    """Verify that all external imports in src/erb are declared in pyproject.toml."""
    root = _get_project_root()
    src_erb = root / "src" / "erb"

    imports: set[str] = set()
    for py_file in src_erb.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    imports.add(n.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])

    stdlib = sys.stdlib_module_names
    external = {m for m in imports if m not in stdlib and m != "erb"}

    # Map import names to known package distribution names
    import_to_pkg = {
        "dotenv": "python-dotenv",
        "google": "google-genai",
        "openai": "openai",
        "pydantic": "pydantic",
        "rich": "rich",
        "typer": "typer",
    }

    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    declared_deps = pyproject["project"]["dependencies"]
    declared_names = {
        dep.split(">=")[0].split("<")[0].split("==")[0].strip() for dep in declared_deps
    }

    for mod in external:
        expected_pkg = import_to_pkg.get(mod, mod)
        assert expected_pkg in declared_names, (
            f"External import '{mod}' ({expected_pkg}) is not declared in pyproject.toml"
        )


def test_installed_cli_help_subprocess() -> None:
    """Verify that the erb CLI executable can be invoked as a subprocess."""
    res = subprocess.run(
        [sys.executable, "-m", "erb.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert "AI-powered engineering review board" in res.stdout


def test_installed_cli_version_subprocess() -> None:
    """Verify that erb version command runs and outputs version."""
    res = subprocess.run(
        [sys.executable, "-m", "erb.cli", "version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert f"Engineering Review Board {erb.__version__}" in res.stdout


def test_installed_cli_invalid_command_fails() -> None:
    """Verify malformed command invocation returns exit code 2."""
    res = subprocess.run(
        [sys.executable, "-m", "erb.cli", "nonexistent-command"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "No such command" in res.stderr or "Error" in res.stderr


def test_installed_cli_invalid_repo_path_fails() -> None:
    """Verify nonexistent repository path returns exit code 2."""
    res = subprocess.run(
        [sys.executable, "-m", "erb.cli", "review", "/nonexistent/repo/path/12345"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "does not exist" in res.stderr or "Error" in res.stderr
