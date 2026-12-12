"""Headless browser binary discovery and graceful browser tab handoff."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

from erboard.logging import get_logger, log_event, scrub_home_path

_logger = get_logger(__name__)

KNOWN_CHROMIUM_BINARIES: tuple[str, ...] = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
    "microsoft-edge",
    "microsoft-edge-stable",
    "msedge",
    "brave-browser",
    "brave",
)

_KNOWN_CHROMIUM_BASENAMES: frozenset[str] = frozenset(KNOWN_CHROMIUM_BINARIES)


def _windows_executable_extensions() -> frozenset[str]:
    raw_pathext = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    exts = {ext.strip().lower() for ext in raw_pathext.split(";") if ext.strip()}
    return frozenset(exts or {".exe"})


def _is_executable_file(path: Path) -> bool:
    """Return True if resolved path is an executable file on the current OS."""
    if not os.access(path, os.X_OK):
        return False
    if os.name == "nt":
        return path.suffix.lower() in _windows_executable_extensions()
    return True


def _resolve_candidate_executable(
    candidate: str,
    *,
    allow_which: bool,
) -> tuple[Path | None, str | None]:
    """Resolve symlinks and verify candidate points to a regular executable file."""
    if allow_which:
        found = shutil.which(candidate)
        if not found:
            return None, "not_found_on_path"
        raw_path = Path(found)
    else:
        raw_path = Path(candidate).expanduser()

    try:
        resolved = raw_path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        return None, f"unresolvable_path:{type(exc).__name__}"

    if resolved.is_dir():
        return None, "is_directory"
    if not resolved.is_file():
        return None, "not_regular_file"
    if not _is_executable_file(resolved):
        return None, "not_executable"
    return resolved, None


def find_headless_browser_binary() -> str | None:
    """Discover and validate a Chromium-family binary for headless PDF conversion."""
    raw_custom = os.environ.get("ERB_CHROME_BINARY", "")
    custom_bin = raw_custom.strip()
    if custom_bin:
        is_path_like = ("/" in custom_bin) or ("\\" in custom_bin) or custom_bin.startswith("~")
        resolved, failure_reason = _resolve_candidate_executable(
            custom_bin,
            allow_which=not is_path_like,
        )
        if resolved is None:
            log_event(
                _logger,
                logging.WARNING,
                "chrome_binary_invalid",
                f"Ignoring invalid ERB_CHROME_BINARY override: {scrub_home_path(custom_bin)}",
                data={
                    "env_var": "ERB_CHROME_BINARY",
                    "configured_value": scrub_home_path(custom_bin),
                    "reason": failure_reason,
                },
            )
        else:
            normalized_name = resolved.name.lower().removesuffix(".exe")
            if normalized_name not in _KNOWN_CHROMIUM_BASENAMES:
                log_event(
                    _logger,
                    logging.WARNING,
                    "chrome_binary_unrecognized",
                    (
                        f"ERB_CHROME_BINARY points to unrecognized executable '{resolved.name}'; "
                        "honoring explicit override"
                    ),
                    data={
                        "env_var": "ERB_CHROME_BINARY",
                        "resolved_path": scrub_home_path(str(resolved)),
                        "basename": resolved.name,
                    },
                )
            log_event(
                _logger,
                logging.INFO,
                "headless_browser_resolved",
                f"Resolved headless browser binary: {scrub_home_path(str(resolved))}",
                data={
                    "resolved_path": scrub_home_path(str(resolved)),
                    "source": "env",
                    "basename": resolved.name,
                },
            )
            return str(resolved)

    for name in KNOWN_CHROMIUM_BINARIES:
        resolved, _ = _resolve_candidate_executable(name, allow_which=True)
        if resolved is not None:
            log_event(
                _logger,
                logging.INFO,
                "headless_browser_resolved",
                f"Resolved headless browser binary: {scrub_home_path(str(resolved))}",
                data={
                    "resolved_path": scrub_home_path(str(resolved)),
                    "source": "auto",
                    "basename": resolved.name,
                },
            )
            return str(resolved)
    return None


def _launch_browser_gracefully(
    url: str,
    force_isolate: bool = False,
    sleep_time: float = 0.25,
) -> None:
    """Launch url in the user's default browser with OS file-descriptor isolation.

    Captures file descriptors 1 (stdout) and 2 (stderr) during browser launch
    to prevent Chromium zygote IPC teardown broken-pipe warnings from polluting
    the terminal. Emits a clean Step 2 status line indicating handoff or launch success.
    """
    is_monkeypatched = getattr(webbrowser.open, "__module__", "") != "webbrowser"
    in_test_env = "PYTEST_CURRENT_TEST" in os.environ

    if (is_monkeypatched or in_test_env) and not force_isolate:
        success = False
        try:
            res = webbrowser.open(url)
            success = res is not False
        except Exception:
            success = False

        if success:
            log_event(
                _logger,
                logging.INFO,
                "browser_handoff",
                "Browser launched successfully",
                data={"url": url, "result": "launched"},
            )
            sys.stderr.write("  ✓ Browser launched successfully\n")
        else:
            log_event(
                _logger,
                logging.WARNING,
                "browser_handoff",
                "Could not auto-launch browser",
                data={"url": url, "result": "failed"},
            )
            sys.stderr.write("  ! Could not auto-launch browser. Open the URL above manually.\n")
        sys.stderr.flush()
        return

    captured_output = ""
    success = False

    sys.stdout.flush()
    sys.stderr.flush()

    saved_stdout = -1
    saved_stderr = -1
    has_saved_fds = False

    try:
        saved_stdout = os.dup(1)
        saved_stderr = os.dup(2)
        has_saved_fds = True
    except OSError:
        has_saved_fds = False

    if has_saved_fds:
        temp_file = None
        try:
            temp_file = tempfile.TemporaryFile(mode="w+b")
            os.dup2(temp_file.fileno(), 1)
            os.dup2(temp_file.fileno(), 2)
            try:
                res = webbrowser.open(url)
                success = res is not False
            except Exception:
                success = False

            if sleep_time > 0:
                time.sleep(sleep_time)
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            try:
                os.dup2(saved_stdout, 1)
                os.dup2(saved_stderr, 2)
                os.close(saved_stdout)
                os.close(saved_stderr)
            except OSError:
                pass

            if temp_file is not None:
                try:
                    temp_file.seek(0)
                    captured_output = temp_file.read().decode("utf-8", errors="replace")
                    temp_file.close()
                except OSError:
                    pass
    else:
        try:
            res = webbrowser.open(url)
            success = res is not False
        except Exception:
            success = False
        if sleep_time > 0:
            time.sleep(sleep_time)

    # Filter out Chromium internal zygote broken-pipe lines
    filtered_lines = [
        line
        for line in captured_output.splitlines()
        if "zygote_linux.cc" not in line
        and "zygote_main_linux.cc" not in line
        and not ("broken pipe" in line.lower() and "zygote" in line.lower())
    ]
    _ = "\n".join(filtered_lines)

    if "opening in existing browser session" in captured_output.lower():
        log_event(
            _logger,
            logging.INFO,
            "browser_handoff",
            "Opened dashboard tab in existing browser session",
            data={"url": url, "result": "existing_session"},
        )
        sys.stderr.write("  ✓ Browser handoff complete (opened tab in existing browser session)\n")
    elif success:
        log_event(
            _logger,
            logging.INFO,
            "browser_handoff",
            "Browser launched successfully",
            data={"url": url, "result": "launched"},
        )
        sys.stderr.write("  ✓ Browser launched successfully\n")
    else:
        log_event(
            _logger,
            logging.WARNING,
            "browser_handoff",
            "Could not auto-launch browser",
            data={"url": url, "result": "failed"},
        )
        sys.stderr.write("  ! Could not auto-launch browser. Open the URL above manually.\n")
    sys.stderr.flush()
