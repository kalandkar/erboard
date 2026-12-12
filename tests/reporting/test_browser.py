from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from erboard.reporting import browser as browser_mod
from erboard.reporting import server as server_mod


def _make_executable(path: Path, content: str = "#!/bin/sh\nexit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_non_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not executable\n", encoding="utf-8")
    path.chmod(0o644)
    return path


def test_find_headless_browser_binary_env_valid_and_symlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG, logger="erboard.reporting.browser")
    monkeypatch.setenv("PATH", "")

    real_bin = _make_executable(tmp_path / "opt" / "google-chrome")
    symlink_bin = tmp_path / "links" / "chrome-link"
    symlink_bin.parent.mkdir(parents=True, exist_ok=True)
    symlink_bin.symlink_to(real_bin)

    monkeypatch.setenv("ERB_CHROME_BINARY", f"  {symlink_bin}  ")
    resolved = browser_mod.find_headless_browser_binary()

    assert resolved == str(real_bin.resolve())
    assert capsys.readouterr().out == ""

    resolved_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "headless_browser_resolved"
    ]
    assert len(resolved_records) == 1
    assert resolved_records[0].levelno == logging.INFO
    assert resolved_records[0].erb_data["source"] == "env"


@pytest.mark.parametrize(
    "case",
    ["directory", "non_executable", "missing", "broken_symlink"],
)
def test_find_headless_browser_binary_rejects_invalid_env_and_falls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    case: str,
) -> None:
    caplog.set_level(logging.DEBUG, logger="erboard.reporting.browser")

    fallback_dir = tmp_path / "bin"
    fallback_chrome = _make_executable(fallback_dir / "chromium")
    monkeypatch.setenv("PATH", str(fallback_dir))

    if case == "directory":
        target = tmp_path / "chrome_dir"
        target.mkdir()
    elif case == "non_executable":
        if os.name == "nt":
            pytest.skip("POSIX execute permission bit test")
        target = _make_non_executable(tmp_path / "plain_file")
    elif case == "missing":
        target = tmp_path / "does_not_exist" / "chrome"
    else:
        target = tmp_path / "broken_chrome_link"
        target.symlink_to(tmp_path / "missing_target")

    monkeypatch.setenv("ERB_CHROME_BINARY", str(target))
    resolved = browser_mod.find_headless_browser_binary()

    assert resolved == str(fallback_chrome.resolve())
    assert capsys.readouterr().out == ""

    invalid_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "chrome_binary_invalid"
    ]
    assert len(invalid_records) == 1
    assert invalid_records[0].levelno == logging.WARNING

    resolved_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "headless_browser_resolved"
    ]
    assert len(resolved_records) == 1
    assert resolved_records[0].erb_data["source"] == "auto"


def test_find_headless_browser_binary_unrecognized_basename_warns_but_honors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG, logger="erboard.reporting.browser")
    monkeypatch.setenv("PATH", "")

    custom_wrapper = _make_executable(tmp_path / "wrappers" / "my-custom-pdf-browser")
    monkeypatch.setenv("ERB_CHROME_BINARY", str(custom_wrapper))

    resolved = browser_mod.find_headless_browser_binary()
    assert resolved == str(custom_wrapper.resolve())
    assert capsys.readouterr().out == ""

    warn_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "chrome_binary_unrecognized"
    ]
    assert len(warn_records) == 1
    assert warn_records[0].levelno == logging.WARNING
    assert warn_records[0].erb_data["basename"] == "my-custom-pdf-browser"

    info_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "headless_browser_resolved"
    ]
    assert len(info_records) == 1
    assert info_records[0].erb_data["source"] == "env"


def test_find_headless_browser_binary_recognizes_exe_basename_without_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="erboard.reporting.browser")
    monkeypatch.setenv("PATH", "")

    exe_bin = _make_executable(tmp_path / "win" / "msedge.exe")
    monkeypatch.setenv("ERB_CHROME_BINARY", str(exe_bin))

    resolved = browser_mod.find_headless_browser_binary()
    assert resolved == str(exe_bin.resolve())
    assert not any(
        getattr(r, "erb_event", None) == "chrome_binary_unrecognized" for r in caplog.records
    )


def test_find_headless_browser_binary_home_scrubbing_and_reexports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="erboard.reporting.browser")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")

    home_bin = _make_executable(tmp_path / "bin" / "chromium-browser")
    monkeypatch.setenv("ERB_CHROME_BINARY", "~/bin/chromium-browser")

    resolved = browser_mod.find_headless_browser_binary()
    assert resolved == str(home_bin.resolve())

    info_records = [
        r for r in caplog.records if getattr(r, "erb_event", None) == "headless_browser_resolved"
    ]
    assert len(info_records) == 1
    assert str(tmp_path) not in info_records[0].erb_data["resolved_path"]
    assert "~" in info_records[0].erb_data["resolved_path"]

    assert server_mod.find_headless_browser_binary is browser_mod.find_headless_browser_binary
    assert server_mod._launch_browser_gracefully is browser_mod._launch_browser_gracefully
