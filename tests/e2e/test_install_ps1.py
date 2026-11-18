from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
INSTALL_PS1 = REPO_ROOT / "install.ps1"
UNINSTALL_PS1 = REPO_ROOT / "uninstall.ps1"

pwsh_available = shutil.which("pwsh") is not None


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_scripts_syntax_and_script_analyzer() -> None:
    """Verify install.ps1 and uninstall.ps1 have 0 parser errors and 0 analyzer warnings."""
    for script_path in [INSTALL_PS1, UNINSTALL_PS1]:
        assert script_path.is_file(), f"Script file not found: {script_path}"

        # 1. AST language parser validation
        parse_cmd = (
            "$tokens = $null; $errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile("
            f"'{script_path}', [ref]$tokens, [ref]$errors); "
            "if ($errors.Count -gt 0) { "
            "  $errors | ForEach-Object { Write-Error $_.ToString() }; "
            "  exit 1 "
            "}"
        )
        proc_parse = subprocess.run(
            ["pwsh", "-NoProfile", "-Command", parse_cmd],
            capture_output=True,
            text=True,
        )
        assert proc_parse.returncode == 0, (
            f"Parser error in {script_path.name}:\n{proc_parse.stderr}"
        )

        # 2. PSScriptAnalyzer validation if module is installed
        analyzer_cmd = (
            "if (Get-Module -ListAvailable PSScriptAnalyzer) { "
            f"  $res = Invoke-ScriptAnalyzer -Path '{script_path}' -Severity Error,Warning; "
            "  if ($res) { $res | Format-Table -AutoSize | Out-String | Write-Error; exit 1 } "
            "}"
        )
        proc_analyzer = subprocess.run(
            ["pwsh", "-NoProfile", "-Command", analyzer_cmd],
            capture_output=True,
            text=True,
        )
        assert proc_analyzer.returncode == 0, (
            f"PSScriptAnalyzer findings in {script_path.name}:\n{proc_analyzer.stderr}"
        )


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_scripts_help() -> None:
    """Verify install.ps1 and uninstall.ps1 respond to -Help with exit code 0."""
    res_install = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(INSTALL_PS1), "-Help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert res_install.returncode == 0, f"install.ps1 -Help failed:\n{res_install.stderr}"
    assert "Usage: .\\install.ps1" in res_install.stdout
    assert "One-liner with switches:" in res_install.stdout
    assert "-Editable" in res_install.stdout
    assert "-NoSetup" in res_install.stdout

    res_uninstall = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-Help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert res_uninstall.returncode == 0, f"uninstall.ps1 -Help failed:\n{res_uninstall.stderr}"
    assert "Usage: .\\uninstall.ps1" in res_uninstall.stdout
    assert "-Purge" in res_uninstall.stdout
    assert "-KeepData" in res_uninstall.stdout


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_scripts_unknown_parameter_exit_code_2() -> None:
    """Verify unrecognized options trigger exit code 2 and usage information."""
    res_install = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(INSTALL_PS1), "-UnknownParam"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert res_install.returncode == 2, (
        f"Expected exit code 2, got {res_install.returncode}\n"
        f"Stdout: {res_install.stdout}\nStderr: {res_install.stderr}"
    )
    assert "Unknown option" in res_install.stderr
    assert "Usage: .\\install.ps1" in res_install.stdout

    res_uninstall = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-InvalidSwitch"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert res_uninstall.returncode == 2, (
        f"Expected exit code 2, got {res_uninstall.returncode}\n"
        f"Stdout: {res_uninstall.stdout}\nStderr: {res_uninstall.stderr}"
    )
    assert "Unknown option" in res_uninstall.stderr
    assert "Usage: .\\uninstall.ps1" in res_uninstall.stdout


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_uninstall_lifecycle(tmp_path: Path) -> None:
    """Verify uninstall.ps1 preserves data with -KeepData, purges with -Purge, and is idempotent."""
    fake_home = tmp_path / "fake_user"
    fake_home.mkdir()

    # Create dummy bin dir and shim
    bin_dir = fake_home / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    erboard_cmd = bin_dir / "erboard.cmd"
    erboard_cmd.write_text("@echo off\necho erboard\n", encoding="utf-8")

    # Create dummy .erboard directory with config and reports
    erb_dir = fake_home / ".erboard"
    erb_dir.mkdir(parents=True)
    env_file = erb_dir / ".env"
    env_file.write_text("ERB_GEMINI_API_KEY=test-key-12345\n", encoding="utf-8")

    reports_dir = erb_dir / "reports" / "sample_project"
    reports_dir.mkdir(parents=True)
    report_file = reports_dir / "sample_report.json"
    report_file.write_text('{"summary": "sample"}\n', encoding="utf-8")

    env = os.environ.copy()
    env["USERPROFILE"] = str(fake_home)
    env["HOME"] = str(fake_home)
    env["LOCALAPPDATA"] = str(fake_home / "AppData" / "Local")
    env["ERB_TEST_FORCE_WINDOWS"] = "1"

    # 1. Non-destructive uninstall with -KeepData
    res_keep = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-KeepData"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_keep.returncode == 0, f"uninstall.ps1 -KeepData failed:\n{res_keep.stderr}"
    assert not erboard_cmd.exists(), "erboard.cmd shim was not removed by uninstall.ps1"
    assert env_file.is_file(), ".env file was purged despite -KeepData"
    assert report_file.is_file(), "Report file was purged despite -KeepData"

    # 2. Destructive uninstall with -Purge
    res_purge = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-Purge"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_purge.returncode == 0, f"uninstall.ps1 -Purge failed:\n{res_purge.stderr}"
    assert not erb_dir.exists(), ".erboard directory was not removed by uninstall.ps1 -Purge"

    # 3. Idempotent second run
    res_second = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-KeepData"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_second.returncode == 0, (
        f"Second uninstall run failed with code {res_second.returncode}:\n{res_second.stderr}"
    )
    assert (
        "already uninstalled" in res_second.stdout or "uninstallation complete" in res_second.stdout
    )
