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
    assert "One-liner:" in res_install.stdout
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


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_completion_ast_and_space_trigger(tmp_path: Path) -> None:
    """Verify completion show powershell parses with 0 AST errors and triggers accurately."""
    from tests.support.cli import run_erb_cli

    res_show = run_erb_cli(["completion", "show", "powershell"], base_dir=tmp_path)
    assert res_show.returncode == 0, f"completion show powershell failed: {res_show.stderr}"
    ps_script = res_show.stdout
    assert ps_script.isascii()

    script_file = tmp_path / "erboard.ps1"
    script_file.write_text(ps_script, encoding="utf-8")

    # 1. Verify 0 AST parse errors on exact stdout of `erboard completion show powershell`
    parse_cmd = (
        "$code = [Console]::In.ReadToEnd(); "
        "$tokens = $null; $errors = $null; "
        "[System.Management.Automation.Language.Parser]::ParseInput("
        "$code, [ref]$tokens, [ref]$errors) | Out-Null; "
        "if ($errors.Count -gt 0) { "
        "  $errors | ForEach-Object { Write-Error $_.ToString() }; "
        "  exit 1 "
        "}"
    )
    proc_parse = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", parse_cmd],
        input=ps_script,
        text=True,
        capture_output=True,
    )
    assert proc_parse.returncode == 0, f"PowerShell AST parse errors:\n{proc_parse.stderr}"

    # 2. Dot-source erboard.ps1 under StrictMode and test Test-ERBoardSpaceTrigger positive/negative
    trigger_cmd = (
        "Set-StrictMode -Version Latest; "
        "$ErrorActionPreference = 'Stop'; "
        f". '{script_file}'; "
        "$positives = @("
        "  'erboard ', "
        "  'erboard review ', "
        "  'erboard review . --profile ', "
        "  'erboard review . --thinking-level ', "
        "  'erboard logs --level ', "
        "  'erboard review . ', "
        "  '& erboard.exe review --gemini '"
        "); "
        "$negatives = @("
        "  'git status ', "
        "  'erboard  ', "
        "  'echo erboard ', "
        "  'erboard', "
        "  'erboard version '"
        "); "
        "foreach ($p in $positives) { "
        "  if (-not (Test-ERBoardSpaceTrigger $p)) { "
        '    Write-Error "Expected positive trigger for: [$p]"; exit 1 '
        "  } "
        "}; "
        "foreach ($n in $negatives) { "
        "  if (Test-ERBoardSpaceTrigger $n) { "
        '    Write-Error "Expected negative trigger for: [$n]"; exit 1 '
        "  } "
        "}; "
        "if (-not (Test-ERBoardInUnclosedQuote 'erboard review \"my')) { "
        "  Write-Error 'Expected unclosed double quote'; exit 1 "
        "}; "
        'if (-not (Test-ERBoardInUnclosedQuote "erboard review \'my")) { '
        "  Write-Error 'Expected unclosed single quote'; exit 1 "
        "}; "
        "if (Test-ERBoardInUnclosedQuote 'erboard review \"my repo\" ') { "
        "  Write-Error 'Expected closed double quote'; exit 1 "
        "}"
    )
    proc_trigger = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", trigger_cmd],
        text=True,
        capture_output=True,
    )
    assert proc_trigger.returncode == 0, (
        "Test-ERBoardSpaceTrigger failed:\n"
        f"Stdout: {proc_trigger.stdout}\nStderr: {proc_trigger.stderr}"
    )


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_pwsh_forwards_double_dash_to_complete_verbatim(tmp_path: Path) -> None:
    """Verify pwsh splatted array passes '--' and trailing flags like '--profile' verbatim."""
    import sys

    probe_script = tmp_path / "arg_probe.py"
    probe_script.write_text(
        "import sys; print('|'.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    pwsh_cmd = (
        "$cword = 4; "
        "$words = @('erboard', 'review', '.', '--profile', ''); "
        "$invokeArgs = @('_complete', '--cword', \"$cword\", '--') + $words; "
        f"& '{sys.executable}' '{probe_script}' @invokeArgs"
    )
    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", pwsh_cmd],
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, f"pwsh probe failed: {proc.stderr}"
    received = proc.stdout.strip().split("|")
    assert received[:4] == ["_complete", "--cword", "4", "--"]
    assert "erboard" in received and "--profile" in received


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_uninstall_cleans_ps_profiles_safely(tmp_path: Path) -> None:
    """Verify uninstall.ps1 strips PowerShell autocomplete blocks without corrupting user lines."""
    fake_home = tmp_path / "fake_user"
    fake_home.mkdir()

    ps7_profile = fake_home / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"
    ps51_profile = (
        fake_home / "Documents" / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1"
    )
    explicit_profile = fake_home / "custom_profile.ps1"
    ps7_profile.parent.mkdir(parents=True)
    ps51_profile.parent.mkdir(parents=True)

    legacy_hook_block = (
        "# ERBOARD CLI Autocomplete\n"
        "$_erboardComp = Join-Path (if ($env:ERB_HOME) { Join-Path $env:ERB_HOME '.erboard' } "
        "else { Join-Path $HOME '.erboard' }) 'completions\\erboard.ps1'\n"
        "if (Test-Path -LiteralPath $_erboardComp) { . $_erboardComp }\n"
        "Remove-Variable -Name _erboardComp -ErrorAction SilentlyContinue\n"
    )
    new_hook_block = (
        "# ERBOARD CLI Autocomplete\n"
        "$_erboardBase = if ($env:ERB_HOME) { Join-Path $env:ERB_HOME '.erboard' } "
        "else { Join-Path $HOME '.erboard' }\n"
        "$_erboardComp = Join-Path (Join-Path $_erboardBase 'completions') 'erboard.ps1'\n"
        "if (Test-Path -LiteralPath $_erboardComp) { . $_erboardComp }\n"
        "Remove-Variable -Name _erboardBase, _erboardComp -ErrorAction SilentlyContinue\n"
    )

    ps7_profile.write_text(
        f"# PS7 Header\nSet-Alias ll Get-ChildItem\n\n{new_hook_block}\nWrite-Host 'PS7 Ready'\n",
        encoding="utf-8",
    )
    ps51_profile.write_text(
        f"# PS51 Header\n\n{legacy_hook_block}",
        encoding="utf-8",
    )
    explicit_profile.write_text(
        f"# Explicit Host Profile\n{new_hook_block}# Tail Comment\n",
        encoding="utf-8",
    )

    comp_dir = fake_home / ".erboard" / "completions"
    comp_dir.mkdir(parents=True)
    (comp_dir / "erboard.ps1").write_text("# dummy\n", encoding="utf-8")

    env = os.environ.copy()
    env["USERPROFILE"] = str(fake_home)
    env["HOME"] = str(fake_home)
    env["LOCALAPPDATA"] = str(fake_home / "AppData" / "Local")
    env["ERB_PWSH_PROFILE"] = str(explicit_profile)
    env["ERB_TEST_FORCE_WINDOWS"] = "1"

    res = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-KeepData"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"uninstall.ps1 failed:\n{res.stderr}"
    assert not comp_dir.exists()

    ps7_after = ps7_profile.read_text(encoding="utf-8")
    assert "# PS7 Header" in ps7_after
    assert "Set-Alias ll Get-ChildItem" in ps7_after
    assert "Write-Host 'PS7 Ready'" in ps7_after
    assert "# ERBOARD CLI Autocomplete" not in ps7_after
    assert "erboard.ps1" not in ps7_after
    assert "_erboardBase" not in ps7_after
    assert "_erboardComp" not in ps7_after
    assert "Remove-Variable" not in ps7_after

    ps51_after = ps51_profile.read_text(encoding="utf-8")
    assert "# PS51 Header" in ps51_after
    assert "# ERBOARD CLI Autocomplete" not in ps51_after
    assert "_erboardBase" not in ps51_after
    assert "_erboardComp" not in ps51_after
    assert "Join-Path (if" not in ps51_after
    assert "erboard.ps1" not in ps51_after
    assert "Remove-Variable" not in ps51_after

    explicit_after = explicit_profile.read_text(encoding="utf-8")
    assert "# Explicit Host Profile" in explicit_after
    assert "# Tail Comment" in explicit_after
    assert "# ERBOARD CLI Autocomplete" not in explicit_after
    assert "erboard.ps1" not in explicit_after
    assert "_erboardBase" not in explicit_after
    assert "_erboardComp" not in explicit_after
    assert "Remove-Variable" not in explicit_after


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_installed_profile_hook_ast_and_runtime(tmp_path: Path) -> None:
    """Verify installed Microsoft.PowerShell_profile.ps1 parses and runs cleanly."""
    from tests.support.cli import run_erb_cli

    fake_home = tmp_path / "ps_profile_home"
    ps7_dir = fake_home / "Documents" / "PowerShell"
    ps7_dir.mkdir(parents=True)
    ps7_profile = ps7_dir / "Microsoft.PowerShell_profile.ps1"
    ps7_profile.write_text(
        "# Existing user profile\n$global:ERBUserLoaded = $true\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["HOME"] = str(fake_home)
    env["USERPROFILE"] = str(fake_home)
    env["ERB_HOME"] = str(fake_home)
    env.pop("ERB_PWSH_PROFILE", None)

    res = run_erb_cli(["completion", "install", "powershell"], base_dir=fake_home, env=env)
    assert res.returncode == 0, f"completion install powershell failed:\n{res.stderr}"

    assert ps7_profile.is_file()
    profile_content = ps7_profile.read_text(encoding="utf-8")
    assert profile_content.isascii(), "Installed profile must be pure ASCII"
    assert "Join-Path (if" not in profile_content
    assert "# ERBOARD CLI Autocomplete" in profile_content
    assert "$_erboardBase" in profile_content
    assert "$_erboardComp" in profile_content
    assert "Remove-Variable -Name _erboardBase, _erboardComp" in profile_content
    assert "$global:ERBUserLoaded = $true" in profile_content

    # 1. Parse installed profile via PowerShell AST Parser
    parse_cmd = (
        "$code = [Console]::In.ReadToEnd(); "
        "$tokens = $null; $errors = $null; "
        "[System.Management.Automation.Language.Parser]::ParseInput("
        "$code, [ref]$tokens, [ref]$errors) | Out-Null; "
        "if ($errors.Count -gt 0) { "
        "  $errors | ForEach-Object { Write-Error $_.ToString() }; "
        "  exit 1 "
        "}"
    )
    proc_parse = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", parse_cmd],
        input=profile_content,
        text=True,
        capture_output=True,
    )
    assert proc_parse.returncode == 0, (
        f"AST parse error in installed Microsoft.PowerShell_profile.ps1:\n{proc_parse.stderr}"
    )

    # 2. Execute installed profile in sandboxed pwsh -NoProfile subprocess (ERB_HOME set and unset)
    for use_erb_home in (True, False):
        run_env = os.environ.copy()
        run_env["HOME"] = str(fake_home)
        run_env["USERPROFILE"] = str(fake_home)
        if use_erb_home:
            run_env["ERB_HOME"] = str(fake_home)
        else:
            run_env.pop("ERB_HOME", None)

        exec_cmd = (
            "Set-StrictMode -Version Latest; "
            "$ErrorActionPreference = 'Stop'; "
            f". '{ps7_profile}'; "
            "if (-not $global:ERBUserLoaded) { "
            "  Write-Error 'User profile line did not run'; exit 1 "
            "}; "
            "if (-not (Get-Command Test-ERBoardSpaceTrigger -ErrorAction SilentlyContinue)) { "
            "  Write-Error 'erboard.ps1 was not dot-sourced'; exit 1 "
            "}; "
            "if (Get-Variable -Name _erboardBase,_erboardComp -ErrorAction SilentlyContinue) { "
            "  Write-Error 'Temporary profile hook variables leaked'; exit 1 "
            "}"
        )
        proc_exec = subprocess.run(
            ["pwsh", "-NoProfile", "-Command", exec_cmd],
            env=run_env,
            text=True,
            capture_output=True,
        )
        assert proc_exec.returncode == 0, (
            f"Profile execution failed (use_erb_home={use_erb_home}):\n"
            f"Stdout: {proc_exec.stdout}\nStderr: {proc_exec.stderr}"
        )


@pytest.mark.e2e
def test_powershell_completion_install_and_uninstall_cp1252_stdout(tmp_path: Path) -> None:
    """Verify completion install/uninstall powershell work under strict cp1252 stdout."""
    import sys

    from tests.support.cli import build_isolated_env

    explicit_profile = tmp_path / "cp1252_profile.ps1"
    env = build_isolated_env(
        tmp_path,
        extra_env={
            "ERB_PWSH_PROFILE": str(explicit_profile),
            "PYTHONIOENCODING": "cp1252",
            "PYTHONUTF8": "0",
        },
    )

    res_install = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "completion", "install", "powershell"],
        env=env,
        capture_output=True,
        text=True,
        encoding="cp1252",
        timeout=30.0,
        check=False,
    )
    assert res_install.returncode == 0, (
        f"completion install powershell failed under cp1252:\n{res_install.stderr}"
    )
    assert "[OK] Installed blue-themed autocomplete for powershell" in res_install.stdout
    assert "UnicodeEncodeError" not in res_install.stderr

    res_uninstall = subprocess.run(
        [sys.executable, "-m", "erboard.cli", "completion", "uninstall"],
        env=env,
        capture_output=True,
        text=True,
        encoding="cp1252",
        timeout=30.0,
        check=False,
    )
    assert res_uninstall.returncode == 0, (
        f"completion uninstall failed under cp1252:\n{res_uninstall.stderr}"
    )
    assert "[OK] Uninstalled ERBoard autocomplete scripts" in res_uninstall.stdout
    assert "UnicodeEncodeError" not in res_uninstall.stderr


def test_install_ps1_contract_ascii_and_no_testpypi_mixing() -> None:
    """Verify install.ps1 is pure ASCII, upgrades venv installs, and omits TestPyPI mixing."""
    text = INSTALL_PS1.read_text(encoding="utf-8")
    assert text.isascii(), "install.ps1 must be 100% pure 7-bit ASCII"
    assert '@("install", "--upgrade")' in text

    lower_text = text.lower()
    for forbidden in ("unsafe-best-match", "--extra-index-url", "usetestpypi"):
        assert forbidden not in lower_text, f"Forbidden string in install.ps1: {forbidden}"


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
@pytest.mark.parametrize("bad_source", ["testpypi", "https://test.pypi.org/simple/"])
def test_install_ps1_remote_mode_rejects_testpypi(tmp_path: Path, bad_source: str) -> None:
    """Verify a remote-mode copy of install.ps1 rejects TestPyPI index mixing with exit code 1."""
    remote_dir = tmp_path / "remote"
    remote_dir.mkdir()
    script_copy = remote_dir / "install.ps1"
    shutil.copy2(INSTALL_PS1, script_copy)

    env = os.environ.copy()
    env["ERB_INSTALL_SOURCE"] = bad_source
    env["ERB_TEST_FORCE_WINDOWS"] = "1"

    res = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(script_copy)],
        cwd=remote_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 1, (
        f"Expected exit code 1, got {res.returncode}\nStdout: {res.stdout}\nStderr: {res.stderr}"
    )
    assert ".whl" in res.stderr


@pytest.mark.skipif(not pwsh_available, reason="PowerShell (pwsh) is not installed on PATH")
@pytest.mark.e2e
def test_powershell_uninstall_purge_with_explicit_erb_home(tmp_path: Path) -> None:
    """Verify uninstall.ps1 -Purge with ERB_HOME=fake_home only deletes fake_home/.erboard."""
    fake_home = tmp_path / "fake_user"
    fake_home.mkdir()
    sibling_file = fake_home / "keep_me.txt"
    sibling_file.write_text("sentinel\n", encoding="utf-8")

    erb_dir = fake_home / ".erboard"
    erb_dir.mkdir()
    (erb_dir / ".env").write_text("ERB_GEMINI_API_KEY=test\n", encoding="utf-8")

    env = os.environ.copy()
    env["USERPROFILE"] = str(fake_home)
    env["HOME"] = str(fake_home)
    env["ERB_HOME"] = str(fake_home)
    env["LOCALAPPDATA"] = str(fake_home / "AppData" / "Local")
    env["ERB_TEST_FORCE_WINDOWS"] = "1"

    res = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(UNINSTALL_PS1), "-Purge"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"uninstall.ps1 -Purge failed:\n{res.stderr}"
    assert not erb_dir.exists()
    assert fake_home.is_dir()
    assert sibling_file.is_file()
    assert sibling_file.read_text(encoding="utf-8") == "sentinel\n"
