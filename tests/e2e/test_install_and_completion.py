from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

import erboard
from erboard.completion import (
    generate_bash_completion,
    generate_fish_completion,
    generate_powershell_completion,
    generate_zsh_completion,
    install_completion,
    load_openrouter_zdr_models,
    resolve_cli_completions,
    uninstall_completion,
)
from tests.support.cli import run_erb_cli


def test_wheel_build_and_package_data_integrity(tmp_path: Path) -> None:
    """Build production wheel and assert all HTML, JS, CSS, and JSON templates are packaged."""
    out_dir = tmp_path / "wheel_dist"
    out_dir.mkdir()

    # Build wheel using uv build
    proc = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"uv build failed: {proc.stderr}"

    wheel_files = list(out_dir.glob("*.whl"))
    assert len(wheel_files) == 1, f"Expected 1 wheel, found: {wheel_files}"
    wheel_path = wheel_files[0]

    # Verify wheel archive contents
    with zipfile.ZipFile(wheel_path, "r") as archive:
        names = archive.namelist()

        # Core templates & static assets
        expected_assets = [
            "erboard/reporting/templates/report.html",
            "erboard/reporting/templates/main.js",
            "erboard/reporting/templates/style.css",
            "erboard/reporting/templates/docs.json",
            "erboard/llm/vertex_locations.json",
            "erboard/reporting/templates/hiring-signals-report.html",
            "erboard/reporting/templates/portfolio.js",
            "erboard/reporting/templates/portfolio.css",
        ]
        for asset in expected_assets:
            assert asset in names, f"Asset '{asset}' missing from packaged wheel: {names}"

        # Entry points
        entry_points = [n for n in names if n.endswith("entry_points.txt")]
        assert len(entry_points) == 1, "entry_points.txt missing from wheel"
        entry_text = archive.read(entry_points[0]).decode("utf-8")
        assert "erboard = erboard.cli:app" in entry_text

    # Install into clean virtualenv to verify runtime execution
    clean_venv = tmp_path / "clean_env"
    subprocess.run(["uv", "venv", str(clean_venv)], check=True, capture_output=True)
    python_bin = clean_venv / "bin" / "python"
    subprocess.run(
        ["uv", "pip", "install", str(wheel_path), "--python", str(python_bin)],
        check=True,
        capture_output=True,
    )

    installed_erboard = clean_venv / "bin" / "erboard"
    assert installed_erboard.is_file(), "erboard executable not installed"

    # Verify erboard --help and --version in clean environment
    res_help = subprocess.run([str(installed_erboard), "--help"], capture_output=True, text=True)
    assert res_help.returncode == 0
    assert "review" in res_help.stdout

    res_version = subprocess.run(
        [str(installed_erboard), "version"], capture_output=True, text=True
    )
    assert res_version.returncode == 0
    assert (
        "Engineering Review Board" in res_version.stdout
        or f"Engineering Review Board {erboard.__version__}" in res_version.stdout
    )


def test_installer_and_uninstaller_scripts_help() -> None:
    """Verify install.sh and uninstall.sh respond to --help with exit code 0."""
    res_install = subprocess.run(
        ["bash", "install.sh", "--help"],
        capture_output=True,
        text=True,
    )
    assert res_install.returncode == 0
    assert "Usage: ./install.sh" in res_install.stdout

    res_uninstall = subprocess.run(
        ["bash", "uninstall.sh", "--help"],
        capture_output=True,
        text=True,
    )
    assert res_uninstall.returncode == 0
    assert "Usage: ./uninstall.sh" in res_uninstall.stdout


def test_uninstall_script_keep_data_vs_purge_lifecycle(tmp_path: Path) -> None:
    """Verify uninstall.sh preserves ~/.erboard with --keep-data and wipes it with --purge."""
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()

    bin_dir = fake_home / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    erboard_bin = bin_dir / "erboard"
    erboard_bin.write_text("#!/bin/sh\necho erboard\n")
    erboard_bin.chmod(0o755)

    erb_dir = fake_home / ".erboard"
    erb_reports_dir = erb_dir / "reports" / "my_project"
    erb_reports_dir.mkdir(parents=True)
    report_file = erb_reports_dir / "report.json"
    report_file.write_text('{"status": "ok"}\n')

    env = os.environ.copy()
    env["HOME"] = str(fake_home)

    # 1. Non-destructive uninstall with --keep-data
    res_keep = subprocess.run(
        ["bash", "uninstall.sh", "--keep-data"],
        cwd=Path.cwd(),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_keep.returncode == 0, f"uninstall --keep-data failed: {res_keep.stderr}"
    assert not erboard_bin.exists(), "Binary was not removed by uninstall"
    assert report_file.is_file(), "Report file was purged despite --keep-data!"

    # 2. Destructive uninstall with --purge
    res_purge = subprocess.run(
        ["bash", "uninstall.sh", "--purge"],
        cwd=Path.cwd(),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_purge.returncode == 0, f"uninstall --purge failed: {res_purge.stderr}"
    assert not erb_dir.exists(), "~/.erboard directory was not purged by uninstall --purge"


def test_completion_generation_scripts() -> None:
    """Verify generated autocomplete scripts contain expected markers across all shells."""
    bash_code = generate_bash_completion()
    assert "_erboard" in bash_code
    assert "COMPREPLY" in bash_code

    zsh_code = generate_zsh_completion()
    assert "#compdef erboard" in zsh_code

    fish_code = generate_fish_completion()
    assert "complete -c erboard" in fish_code

    ps_code = generate_powershell_completion()
    assert ps_code.isascii()
    assert "Register-ArgumentCompleter -Native" in ps_code


@pytest.mark.parametrize(
    ("shell", "cmd", "generator"),
    [
        pytest.param(
            "bash",
            ["bash", "-n"],
            generate_bash_completion,
            marks=pytest.mark.skipif(
                shutil.which("bash") is None,
                reason="bash is not installed on PATH",
            ),
            id="bash",
        ),
        pytest.param(
            "zsh",
            ["zsh", "-n"],
            generate_zsh_completion,
            marks=pytest.mark.skipif(
                shutil.which("zsh") is None,
                reason="zsh is not installed on PATH",
            ),
            id="zsh",
        ),
        pytest.param(
            "fish",
            ["fish", "--no-execute"],
            generate_fish_completion,
            marks=pytest.mark.skipif(
                shutil.which("fish") is None,
                reason="fish is not installed on PATH",
            ),
            id="fish",
        ),
        pytest.param(
            "pwsh",
            [
                "pwsh",
                "-NoProfile",
                "-Command",
                (
                    "$code = [Console]::In.ReadToEnd(); "
                    "$tokens = $null; $errors = $null; "
                    "[System.Management.Automation.Language.Parser]::ParseInput("
                    "$code, [ref]$tokens, [ref]$errors) | Out-Null; "
                    "if ($errors.Count -gt 0) { "
                    "  $errors | ForEach-Object { Write-Error $_.ToString() }; "
                    "  exit 1 "
                    "}"
                ),
            ],
            generate_powershell_completion,
            marks=pytest.mark.skipif(
                shutil.which("pwsh") is None,
                reason="pwsh is not installed on PATH",
            ),
            id="pwsh",
        ),
    ],
)
def test_completion_shell_syntax(
    shell: str,
    cmd: list[str],
    generator: Callable[[], str],
) -> None:
    """Verify generated autocomplete scripts pass native shell syntax validation."""
    script = generator()
    proc = subprocess.run(
        cmd,
        input=script,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, f"{shell} script syntax error: {proc.stderr}"


def test_completion_install_and_uninstall_lifecycle(tmp_path: Path) -> None:
    """Verify install_completion and uninstall_completion file and rc management."""
    fake_home = tmp_path / "completion_home"
    fake_home.mkdir()
    bashrc = fake_home / ".bashrc"
    bashrc.write_text("# initial bashrc\n")

    # Install bash completion into fake home
    installed = install_completion(shell="bash", home=fake_home)
    assert len(installed) >= 1
    completion_file = fake_home / ".erboard" / "completions" / "erboard.bash"
    assert completion_file.is_file()
    assert "source" in bashrc.read_text()

    # Uninstall completion
    removed = uninstall_completion(home=fake_home)
    assert len(removed) >= 1
    assert not completion_file.exists()
    assert "source" not in bashrc.read_text()


def test_fast_complete_subcommand_and_options_routing(tmp_path: Path) -> None:
    """Verify _complete routing: subcommands, options, profiles, and ZDR free-model exclusion."""
    # 1. Subcommands fast completion
    res_sub = run_erb_cli(["_complete", "--cword", "1", "erboard", "re"], base_dir=tmp_path)
    assert res_sub.returncode == 0
    lines_sub = res_sub.stdout.splitlines()
    assert any(line.startswith("review\t") for line in lines_sub)
    assert any(line.startswith("reports\t") for line in lines_sub)

    # 2. Review options completion
    res_opt = run_erb_cli(
        ["_complete", "--cword", "2", "erboard", "review", "--f"], base_dir=tmp_path
    )
    assert res_opt.returncode == 0
    lines_opt = res_opt.stdout.splitlines()
    assert any(line.startswith("--fail-on") for line in lines_opt)
    assert any(line.startswith("--format") for line in lines_opt)
    assert any(line.startswith("--fresh") for line in lines_opt)

    # 3. Profile argument completion
    profile_specs = resolve_cli_completions(["erboard", "review", ".", "--profile", ""], 4, "")
    profile_names = [val for val, _ in profile_specs]
    assert "auto" in profile_names
    assert "security" in profile_names
    assert "quality" in profile_names

    # 4. Fail-on threshold values completion
    fail_on_specs = resolve_cli_completions(["erboard", "review", ".", "--fail-on", ""], 4, "")
    fail_on_values = [val for val, _ in fail_on_specs]
    for expected in ["critical", "high", "medium", "low", "info", "none"]:
        assert expected in fail_on_values

    # 5. OpenRouter ZDR model completion hides :free models
    zdr_models = load_openrouter_zdr_models()
    for model_id, _ in zdr_models:
        assert not model_id.lower().endswith(":free"), (
            f"ZDR catalog contains free model: {model_id}"
        )
