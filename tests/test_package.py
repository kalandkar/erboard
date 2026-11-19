from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from importlib.metadata import entry_points, metadata, version
from pathlib import Path

import pytest
import typer

import erboard
from erboard.cli import app


def _get_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def test_package_version_consistency() -> None:
    """Verify __version__ in erboard matches pyproject.toml and package metadata."""
    root = _get_project_root()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    toml_version = pyproject["project"]["version"]

    assert erboard.__version__ == toml_version
    assert version("erboard") == toml_version


def test_package_metadata_contract() -> None:
    """Verify package metadata adheres to specification."""
    meta = metadata("erboard")
    assert meta["Name"] == "erboard"
    assert meta["Version"] == erboard.__version__
    assert set(meta["Requires-Python"].split(",")) == {">=3.13", "<3.14"}

    root = _get_project_root()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["requires-python"] == ">=3.13,<3.14"
    scripts = pyproject["project"]["scripts"]
    assert "erboard" in scripts
    assert scripts["erboard"] == "erboard.cli:app"


def test_cli_entry_point_is_typer_app() -> None:
    """Verify that the entry point script points to a valid Typer application."""
    eps = entry_points(group="console_scripts")
    erb_ep = next((ep for ep in eps if ep.name == "erboard"), None)
    assert erb_ep is not None
    assert erb_ep.value == "erboard.cli:app"

    # Verify the referenced object is a Typer instance
    target = erb_ep.load()
    assert isinstance(target, typer.Typer)
    assert target is app


def test_declared_dependencies_cover_all_external_imports() -> None:
    """Verify that all external imports in src/erboard are declared in pyproject.toml."""
    root = _get_project_root()
    src_erboard = root / "src" / "erboard"

    imports: set[str] = set()
    for py_file in src_erboard.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    imports.add(n.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])

    stdlib = sys.stdlib_module_names
    external = {m for m in imports if m not in stdlib and m != "erboard"}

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
    """Verify that the erboard CLI executable can be invoked as a subprocess."""
    res = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert "ERBoard (Engineering Review Board)" in res.stdout
    assert "Multi-agent AI engineering review" in res.stdout


def test_installed_cli_version_subprocess() -> None:
    """Verify that erboard version command runs and outputs version."""
    res = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert f"Engineering Review Board {erboard.__version__}" in res.stdout


def test_installed_cli_invalid_command_fails() -> None:
    """Verify malformed command invocation returns exit code 2."""
    res = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "nonexistent-command"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "No such command" in res.stderr or "Error" in res.stderr


def test_installed_cli_invalid_repo_path_fails() -> None:
    """Verify nonexistent repository path returns exit code 2."""
    res = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "review", "/nonexistent/repo/path/12345"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "does not exist" in res.stderr or "Error" in res.stderr


def test_dashboard_templates_packaged() -> None:
    """Verify reporting templates package and assets exist and are packaged."""
    root = _get_project_root()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))

    setuptools_cfg = pyproject.get("tool", {}).get("setuptools", {})
    assert setuptools_cfg.get("include-package-data") is True
    pkg_data = setuptools_cfg.get("package-data", {})
    assert "erboard.reporting.templates" in pkg_data
    assert set(pkg_data["erboard.reporting.templates"]) == {"*.html", "*.js", "*.css", "*.json"}

    templates_dir = root / "src" / "erboard" / "reporting" / "templates"
    assert (templates_dir / "__init__.py").is_file()
    assert (templates_dir / "report.html").is_file()
    assert (templates_dir / "main.js").is_file()
    assert (templates_dir / "style.css").is_file()
    assert (templates_dir / "docs.json").is_file()

    import json

    docs_data = json.loads((templates_dir / "docs.json").read_text(encoding="utf-8"))
    assert "sections" in docs_data
    assert isinstance(docs_data["sections"], dict)
    assert len(docs_data["sections"]) >= 14


def test_install_and_uninstall_scripts_executable_and_valid_syntax() -> None:
    """Verify that install.sh and uninstall.sh exist, are executable, and pass bash -n."""
    import os

    root = _get_project_root()
    for script_name in ("install.sh", "uninstall.sh"):
        script_path = root / script_name
        assert script_path.is_file(), f"{script_name} must exist"
        assert os.access(script_path, os.X_OK), f"{script_name} must have executable permissions"

        res = subprocess.run(
            ["bash", "-n", str(script_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"bash -n {script_name} failed: {res.stderr}"


def test_uninstall_script_purge_cleans_mock_installation(tmp_path: Path) -> None:
    """Verify uninstall.sh --purge cleanly removes standalone venv, binary, and ~/.erboard."""
    import os

    root = _get_project_root()
    uninstall_script = root / "uninstall.sh"

    mock_home = tmp_path / "home"
    mock_home.mkdir(parents=True, exist_ok=True)

    mock_venv = mock_home / ".local" / "share" / "erboard"
    mock_venv.mkdir(parents=True, exist_ok=True)
    (mock_venv / "dummy_venv_file").write_text("venv", encoding="utf-8")

    mock_bin_dir = mock_home / ".local" / "bin"
    mock_bin_dir.mkdir(parents=True, exist_ok=True)
    mock_binary = mock_bin_dir / "erboard"
    mock_binary.write_text("#!/bin/sh\necho erboard", encoding="utf-8")

    mock_erb = mock_home / ".erboard"
    mock_reports = mock_erb / "reports" / "my_project"
    mock_reports.mkdir(parents=True, exist_ok=True)
    (mock_erb / ".env").write_text("ERB_GEMINI_API_KEY=test\n", encoding="utf-8")
    (mock_erb / "agent_config.json").write_text("{}", encoding="utf-8")
    (mock_reports / "manifest.json").write_text("{}", encoding="utf-8")

    env = {**os.environ, "HOME": str(mock_home)}

    res = subprocess.run(
        [str(uninstall_script), "--purge"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"uninstall.sh failed: {res.stderr}\n{res.stdout}"
    assert (
        "Purging all ERBoard configuration" in res.stdout
        or "uninstallation complete" in res.stdout
    )

    assert not mock_venv.exists()
    assert not mock_binary.exists()
    assert not mock_erb.exists()


def test_uninstall_script_keep_data_preserves_erb_directory(tmp_path: Path) -> None:
    """Verify uninstall.sh --keep-data removes binary but keeps ~/.erboard intact."""
    import os

    root = _get_project_root()
    uninstall_script = root / "uninstall.sh"

    mock_home = tmp_path / "home"
    mock_home.mkdir(parents=True, exist_ok=True)

    mock_bin_dir = mock_home / ".local" / "bin"
    mock_bin_dir.mkdir(parents=True, exist_ok=True)
    mock_binary = mock_bin_dir / "erboard"
    mock_binary.write_text("#!/bin/sh\necho erboard", encoding="utf-8")

    mock_erb = mock_home / ".erboard"
    mock_erb.mkdir(parents=True, exist_ok=True)
    (mock_erb / ".env").write_text("ERB_GEMINI_API_KEY=test\n", encoding="utf-8")

    env = {**os.environ, "HOME": str(mock_home)}

    res = subprocess.run(
        [str(uninstall_script), "--keep-data"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert not mock_binary.exists()
    assert mock_erb.is_dir()
    assert (mock_erb / ".env").is_file()


def test_vertex_locations_packaged_and_valid() -> None:
    """Verify vertex_locations.json exists, is valid JSON, and has global default."""
    import json

    from erboard.llm.settings import get_packaged_vertex_locations_path

    root = _get_project_root()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    pkg_data = pyproject.get("tool", {}).get("setuptools", {}).get("package-data", {})
    assert "erboard.llm" in pkg_data
    assert "*.json" in pkg_data["erboard.llm"]

    packaged_path = get_packaged_vertex_locations_path()
    assert packaged_path.is_file()
    data = json.loads(packaged_path.read_text(encoding="utf-8"))
    assert data["default_location"] == "global"
    assert "locations" in data
    assert len(data["locations"]) == 23
    assert data["locations"][0]["slug"] == "global"
    assert data["locations"][1]["slug"] == "us-central1"


def test_ensure_vertex_locations_file_copies_to_erb_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify ensure_vertex_locations_file() installs ~/.erboard/vertex_locations.json cleanly."""
    import json

    from erboard.llm.settings import ensure_vertex_locations_file

    mock_erb_home = tmp_path / "custom_home"
    monkeypatch.setenv("ERB_HOME", str(mock_erb_home))

    target = ensure_vertex_locations_file()
    assert target is not None
    assert target.is_file()
    assert target == mock_erb_home / ".erboard" / "vertex_locations.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["default_location"] == "global"
