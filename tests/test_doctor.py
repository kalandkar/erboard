"""Deterministic unit tests for `erboard.doctor`."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from erboard.completion import install_completion
from erboard.doctor import (
    CheckStatus,
    DoctorReport,
    _check_env_files,
    _check_erb_home_writable,
    _check_git_cli,
    _check_ollama_auth,
    _check_python_version,
    _check_shell_completion,
    run_doctor,
)
from erboard.llm.config import LLMProviderName
from erboard.llm.errors import LLMConfigurationError
from erboard.llm.vertex_diagnostics import VertexAuthState

_ENV_KEYS_TO_CLEAR = (
    "ERB_LLM_PROVIDER",
    "ERB_LLM_MODEL",
    "ERB_GEMINI_API_KEY",
    "ERB_GEMINI_MODEL",
    "ERB_VERTEX_PROJECT",
    "ERB_VERTEX_LOCATION",
    "ERB_VERTEX_API_KEY",
    "ERB_VERTEX_MODEL",
    "ERB_OPENROUTER_API_KEY",
    "ERB_OPENROUTER_MODEL",
    "ERB_OPENROUTER_ZDR",
    "ERB_OLLAMA_MODEL",
    "ERB_OLLAMA_BASE_URL",
    "ERB_OLLAMA_API_KEY",
    "OLLAMA_API_KEY",
    "GOOGLE_CLOUD_PROJECT",
    "GOOGLE_CLOUD_LOCATION",
    "ERB_PWSH_PROFILE",
)


def _isolate_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    home_dir: Path | None = None,
    erb_home: Path | None = None,
) -> Path:
    for key in _ENV_KEYS_TO_CLEAR:
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key, raising=False)

    resolved_home = home_dir or (tmp_path / "home")
    resolved_home.mkdir(parents=True, exist_ok=True)
    resolved_erb_home = erb_home or (tmp_path / "erb_home")

    monkeypatch.setenv("HOME", str(resolved_home))
    monkeypatch.setenv("USERPROFILE", str(resolved_home))
    monkeypatch.setenv("ERB_HOME", str(resolved_erb_home))
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.check_adc_available", lambda: False)
    monkeypatch.setattr("erboard.llm.vertex_diagnostics.get_gcloud_project_hint", lambda: None)
    return resolved_home


def _get_check(report: DoctorReport, check_id: str):
    for check in report.checks:
        if check.id == check_id:
            return check
    raise AssertionError(f"Check '{check_id}' not found in report")


class _VersionInfo(NamedTuple):
    major: int
    minor: int
    micro: int


def test_python_version_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "version_info", _VersionInfo(3, 13, 2))
    assert _check_python_version().status == CheckStatus.PASS

    monkeypatch.setattr(sys, "version_info", _VersionInfo(3, 14, 0))
    assert _check_python_version().status == CheckStatus.WARN

    monkeypatch.setattr(sys, "version_info", _VersionInfo(3, 12, 9))
    fail_check = _check_python_version()
    assert fail_check.status == CheckStatus.FAIL
    assert "3.13" in (fail_check.remediation or "")


def test_git_cli_present_missing_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Present
    monkeypatch.setattr("erboard.doctor.shutil.which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(
        "erboard.doctor.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args=args[0], returncode=0, stdout="git version 2.47.1\n", stderr=""
        ),
    )
    ok_check = _check_git_cli()
    assert ok_check.status == CheckStatus.PASS
    assert "2.47.1" in ok_check.summary

    # 2. Missing
    monkeypatch.setattr("erboard.doctor.shutil.which", lambda name: None)
    missing_check = _check_git_cli()
    assert missing_check.status == CheckStatus.WARN
    assert "not found" in missing_check.summary
    assert missing_check.remediation is not None

    # 3. Timeout
    monkeypatch.setattr("erboard.doctor.shutil.which", lambda name: "/usr/bin/git")

    def _raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=["git", "--version"], timeout=3)

    monkeypatch.setattr("erboard.doctor.subprocess.run", _raise_timeout)
    timeout_check = _check_git_cli()
    assert timeout_check.status == CheckStatus.WARN
    assert "timed out" in timeout_check.summary.lower()


def test_erb_home_writable_and_probe_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Existing writable directory leaves zero probe files behind
    existing = tmp_path / "existing_home" / ".erboard"
    existing.mkdir(parents=True)
    ok_check = _check_erb_home_writable(existing)
    assert ok_check.status == CheckStatus.PASS
    assert list(existing.iterdir()) == []

    # Non-existent .erboard checks parent writability without creating .erboard
    uncreated_parent = tmp_path / "fresh_root"
    uncreated_parent.mkdir(parents=True)
    uncreated_erb = uncreated_parent / ".erboard"
    parent_ok = _check_erb_home_writable(uncreated_erb)
    assert parent_ok.status == CheckStatus.PASS
    assert not uncreated_erb.exists()
    assert list(uncreated_parent.iterdir()) == []

    # Unwritable directory fails cleanly
    def _deny(*args, **kwargs):
        raise PermissionError("Permission denied")

    monkeypatch.setattr("erboard.doctor.tempfile.NamedTemporaryFile", _deny)
    fail_check = _check_erb_home_writable(existing)
    assert fail_check.status == CheckStatus.FAIL
    assert "not writable" in fail_check.summary
    assert fail_check.remediation is not None


def test_env_files_layering_and_secret_hygiene(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    erb_dir = tmp_path / "erb_home" / ".erboard"
    erb_dir.mkdir(parents=True)
    global_env = erb_dir / ".env"
    global_secret = "secret-global-env-token-1111"
    global_env.write_text(f"ERB_GEMINI_API_KEY={global_secret}\n", encoding="utf-8")

    cwd = tmp_path / "repo"
    cwd.mkdir()
    cwd_secret = "secret-cwd-env-token-2222"
    (cwd / ".env").write_text(f"ERB_OPENROUTER_API_KEY={cwd_secret}\n", encoding="utf-8")

    env_check = _check_env_files(cwd)
    assert env_check.status == CheckStatus.PASS
    assert "process env > ./.env > ~/.erboard/.env" in env_check.summary
    assert env_check.details["global_env_exists"] is True
    assert env_check.details["cwd_env_exists"] is True
    assert global_secret not in env_check.model_dump_json()
    assert cwd_secret not in env_check.model_dump_json()


@pytest.mark.parametrize(
    ("auth_state", "expected_status", "extra_ids"),
    [
        (
            VertexAuthState(
                mode="adc_project",
                project="proj-ok",
                project_source="ERB_VERTEX_PROJECT",
                location="global",
                location_source=None,
                key_source=None,
                ignored_gemini_key=False,
                adc_available=True,
                gcloud_installed=True,
                gcloud_project_hint="proj-ok",
            ),
            CheckStatus.PASS,
            set(),
        ),
        (
            VertexAuthState(
                mode="adc_project",
                project="proj-no-adc",
                project_source="ERB_VERTEX_PROJECT",
                location="us-central1",
                location_source=None,
                key_source=None,
                ignored_gemini_key=False,
                adc_available=False,
                gcloud_installed=True,
                gcloud_project_hint="proj-no-adc",
            ),
            CheckStatus.WARN,
            set(),
        ),
        (
            VertexAuthState(
                mode="express_key",
                project=None,
                project_source=None,
                location="global",
                location_source=None,
                key_source="ERB_VERTEX_API_KEY",
                ignored_gemini_key=True,
                adc_available=False,
                gcloud_installed=False,
                gcloud_project_hint=None,
            ),
            CheckStatus.PASS,
            {"vertex_ignored_gemini_key"},
        ),
        (
            VertexAuthState(
                mode="none",
                project=None,
                project_source=None,
                location="global",
                location_source=None,
                key_source=None,
                ignored_gemini_key=True,
                adc_available=False,
                gcloud_installed=True,
                gcloud_project_hint="hint-proj",
            ),
            CheckStatus.FAIL,
            {"vertex_ignored_gemini_key"},
        ),
        (
            VertexAuthState(
                mode="adc_project",
                project="proj-both",
                project_source="ERB_VERTEX_PROJECT",
                location="global",
                location_source=None,
                key_source="ERB_VERTEX_API_KEY",
                ignored_gemini_key=False,
                adc_available=True,
                gcloud_installed=True,
                gcloud_project_hint=None,
            ),
            CheckStatus.PASS,
            {"vertex_project_overrides_key"},
        ),
    ],
)
def test_vertex_ai_auth_states(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_state: VertexAuthState,
    expected_status: CheckStatus,
    extra_ids: set[str],
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    vertex_secret = "AQ.secret-vertex-express-9988"
    if auth_state.key_source:
        monkeypatch.setenv("ERB_VERTEX_API_KEY", vertex_secret)

    monkeypatch.setattr("erboard.doctor.resolve_vertex_auth", lambda: auth_state)

    report = run_doctor(provider=LLMProviderName.VERTEX_AI, cwd=tmp_path)
    llm_check = _get_check(report, "llm_auth")
    assert llm_check.status == expected_status
    if expected_status == CheckStatus.WARN:
        assert "application-default login" in (llm_check.remediation or "")
    for extra_id in extra_ids:
        assert _get_check(report, extra_id).status == CheckStatus.WARN
    assert vertex_secret not in report.model_dump_json()


def test_openrouter_zdr_valid_vs_free_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    or_secret = "sk-or-v1-zdr-secret-5566"
    monkeypatch.setenv("ERB_OPENROUTER_API_KEY", or_secret)

    valid_report = run_doctor(
        provider=LLMProviderName.OPENROUTER,
        model="google/gemini-2.5-flash",
        zdr=True,
        cwd=tmp_path,
    )
    assert valid_report.ok is True
    assert _get_check(valid_report, "openrouter_zdr").status == CheckStatus.PASS
    assert or_secret not in valid_report.model_dump_json()

    for free_model in ("google/gemini-2.0-flash-exp:free", "openrouter/free"):
        free_report = run_doctor(
            provider=LLMProviderName.OPENROUTER,
            model=free_model,
            zdr=True,
            cwd=tmp_path,
        )
        assert free_report.ok is False
        zdr_check = _get_check(free_report, "openrouter_zdr")
        assert zdr_check.status == CheckStatus.FAIL
        assert "cannot be used with free model" in zdr_check.summary

    # Non-OpenRouter with --zdr raises LLMConfigurationError (mapped to exit 2 in CLI)
    with pytest.raises(LLMConfigurationError):
        run_doctor(provider=LLMProviderName.OLLAMA, zdr=True, cwd=tmp_path)


def test_ollama_local_vs_cloud_without_network_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_env(tmp_path, monkeypatch)

    # Local URL with missing ollama binary -> WARN
    monkeypatch.setattr("erboard.doctor.shutil.which", lambda name: None)
    missing_check = _check_ollama_auth("qwen3.5:9b")
    assert missing_check.status == CheckStatus.WARN
    assert missing_check.details["mode"] == "local"

    # Cloud model with OLLAMA_API_KEY -> PASS without exposing raw key
    ollama_secret = "ollama-cloud-secret-token-3141"
    monkeypatch.setenv("OLLAMA_API_KEY", ollama_secret)
    cloud_check = _check_ollama_auth("gemma4:31b-cloud")
    assert cloud_check.status == CheckStatus.PASS
    assert cloud_check.details["mode"] == "cloud"
    assert ollama_secret not in cloud_check.model_dump_json()
    assert "…3141" in cloud_check.summary

    # Remote custom base URL without local binary -> PASS
    monkeypatch.delenv("OLLAMA_API_KEY")
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", "http://10.0.0.5:11434")
    remote_check = _check_ollama_auth("qwen3.5:9b")
    assert remote_check.status == CheckStatus.PASS


@pytest.mark.parametrize("shell_name", ["bash", "zsh", "fish", "powershell"])
def test_shell_completion_status_across_shells(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shell_name: str,
) -> None:
    home_dir = _isolate_env(tmp_path, monkeypatch, erb_home=tmp_path / "home")
    if shell_name == "powershell":
        ps_profile = home_dir / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"
        ps_profile.parent.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("ERB_PWSH_PROFILE", str(ps_profile))

    # Missing initially -> WARN
    missing_check = _check_shell_completion(shell_name)
    assert missing_check.status == CheckStatus.WARN
    assert f"erboard completion install {shell_name}" in (missing_check.remediation or "")

    # Install for that shell -> PASS
    install_completion(shell=shell_name, home=home_dir)
    installed_check = _check_shell_completion(shell_name)
    assert installed_check.status == CheckStatus.PASS
    assert installed_check.details["script_exists"] is True
    assert installed_check.details["hook_installed"] is True


def test_cross_platform_windows_style_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win_home = tmp_path / "Users" / "dev"
    win_erb = tmp_path / "AppData" / "erboard"
    _isolate_env(tmp_path, monkeypatch, home_dir=win_home, erb_home=win_erb)
    monkeypatch.setattr("erboard.doctor.detect_shell", lambda: "powershell")
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "AIzaSyWindowsPathTestKey0001")

    ps_profile = win_home / "Documents" / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1"
    ps_profile.parent.mkdir(parents=True, exist_ok=True)
    install_completion(shell="powershell", home=win_home, explicit_profile=ps_profile)

    report = run_doctor(cwd=tmp_path)
    assert report.ok is True
    assert report.passed > 0
    assert report.failed == 0
    assert "AIzaSyWindowsPathTestKey0001" not in report.model_dump_json()
