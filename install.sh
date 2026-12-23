#!/usr/bin/env bash
# ============================================================================
#  install.sh — One-line installer for ERBoard (Engineering Review Board)
#  Usage: curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/install.sh | bash
# ============================================================================
set -euo pipefail

# ---- Configuration ---------------------------------------------------------
PACKAGE_NAME="erboard"
INSTALL_SOURCE="${ERB_INSTALL_SOURCE:-${ERBOARD_INSTALL_SOURCE:-$PACKAGE_NAME}}"
BIN_DIR="$HOME/.local/bin"
VENV_DIR="$HOME/.local/share/erboard/venv"
if [ -n "${ERB_HOME:-}" ]; then
    ERB_DATA_DIR="${ERB_HOME%/}/.erboard"
else
    ERB_DATA_DIR="$HOME/.erboard"
fi
# ----------------------------------------------------------------------------

# ---- Parse Options ---------------------------------------------------------
EDITABLE=0
for arg in "$@"; do
    case "$arg" in
        -e|--editable)
            EDITABLE=1
            ;;
        -h|--help)
            echo "Usage: ./install.sh [OPTIONS]"
            echo ""
            echo "Install ERBoard (Engineering Review Board) globally as a standalone CLI tool."
            echo ""
            echo "Options:"
            echo "  -e, --editable    Install in editable mode (local cloned repository only)"
            echo "  -h, --help        Show this help message and exit"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            echo "Run './install.sh --help' for usage." >&2
            exit 2
            ;;
    esac
done
# ----------------------------------------------------------------------------

# ---- Colors ----------------------------------------------------------------
if [[ -t 1 ]]; then
    BOLD=$'\033[1m'; DIM=$'\033[2m'
    RED=$'\033[31m'; GREEN=$'\033[32m'
    YELLOW=$'\033[33m'; CYAN=$'\033[36m'
    RESET=$'\033[0m'
else
    BOLD=""; DIM=""; RED=""; GREEN=""; YELLOW=""; CYAN=""; RESET=""
fi

error()   { printf '%s✗%s   %s\n' "$RED"   "$RESET" "$*" >&2; }
info()    { printf '%s==>%s %s\n' "$CYAN"  "$RESET" "$*"; }
ok()      { printf '%s✓%s   %s\n' "$GREEN" "$RESET" "$*"; }
warn()    { printf '%s!%s   %s\n' "$YELLOW" "$RESET" "$*"; }
die()     { error "$*"; exit 1; }

# ---- Platform detection ----------------------------------------------------
PLATFORM="$(uname -ms)"
OS=""
ARCH=""

case "$PLATFORM" in
    'Linux x86_64')  OS=linux;  ARCH=x86_64 ;;
    'Linux aarch64'|'Linux arm64') OS=linux; ARCH=aarch64 ;;
    'Darwin x86_64') OS=macos;  ARCH=x86_64 ;;
    'Darwin arm64')  OS=macos;  ARCH=aarch64 ;;
    MINGW64*|MSYS_NT*|CYGWIN*)
        OS=windows
        ARCH=x86_64
        ;;
    *) die "Unsupported platform: $PLATFORM" ;;
esac

# Detect WSL
if grep -qi microsoft /proc/version 2>/dev/null; then
    OS=wsl
fi

# Handle native Windows
if [ "$OS" = "windows" ]; then
    printf '\n%s%sERBoard (Engineering Review Board) Installer%s\n\n' "$BOLD" "$CYAN" "$RESET"
    warn "Native Windows detected."
    info "This bash script is designed for Linux and macOS."
    echo
    info "To install on native Windows (PowerShell 5.1+ / 7+), run:"
    echo "  irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1 | iex"
    echo
    exit 0
fi

printf '\n%s%s============================================================%s\n' "$BOLD" "$CYAN" "$RESET"
printf '%s%s  ERBoard - Engineering Review Board Global Installer%s\n' "$BOLD" "$CYAN" "$RESET"
printf '%s%s============================================================%s\n\n' "$BOLD" "$CYAN" "$RESET"

# Detect if running from within cloned source repo
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

IS_LOCAL_SOURCE=0
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/pyproject.toml" ] && grep -q 'name = "erboard"' "$SCRIPT_DIR/pyproject.toml"; then
    IS_LOCAL_SOURCE=1
fi

if [ "$EDITABLE" -eq 1 ] && [ "$IS_LOCAL_SOURCE" -eq 0 ]; then
    die "--editable can only be used when installing from a cloned local repository."
fi

REMOTE_SRC="$INSTALL_SOURCE"
case "$REMOTE_SRC" in
    testpypi|https://test.pypi.org/simple|https://test.pypi.org/simple/)
        die "TestPyPI index mixing was removed to prevent dependency confusion. Pass a direct .whl URL via ERB_INSTALL_SOURCE instead."
        ;;
    http://*.git|https://*.git)
        REMOTE_SRC="git+${REMOTE_SRC}"
        ;;
esac

check_cmd() { command -v "$1" >/dev/null 2>&1; }

# ---- Choose installation method --------------------------------------------
INSTALL_METHOD=""

if check_cmd uv; then
    INSTALL_METHOD="uv"
elif check_cmd pipx; then
    INSTALL_METHOD="pipx"
elif check_cmd python3; then
    # Verify Python version >= 3.13
    PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")"
    PY_MAJOR="$(echo "$PY_VER" | cut -d. -f1)"
    PY_MINOR="$(echo "$PY_VER" | cut -d. -f2)"
    if [ "$PY_MAJOR" -ge 3 ] && [ "$PY_MINOR" -ge 13 ]; then
        INSTALL_METHOD="venv"
    else
        warn "python3 is version $PY_VER, but ERBoard requires Python >= 3.13."
    fi
fi

if [ -z "$INSTALL_METHOD" ]; then
    error "No suitable installer found. ERBoard requires uv, pipx, or Python >= 3.13."
    echo
    info "Recommended: Install uv (fast Python package and tool manager):"
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
    echo
    die "Please install uv or Python >= 3.13 and rerun install.sh."
fi

# ---- Install ERBoard -----------------------------------------------------------
mkdir -p "$BIN_DIR"

if [ "$INSTALL_METHOD" = "uv" ]; then
    info "Installing globally via uv tool..."
    if [ "$IS_LOCAL_SOURCE" -eq 1 ]; then
        if [ "$EDITABLE" -eq 1 ]; then
            uv tool install --python 3.13 --compile-bytecode --force --editable "$SCRIPT_DIR"
        else
            uv tool install --python 3.13 --compile-bytecode --force "$SCRIPT_DIR"
        fi
    else
        uv tool install --python 3.13 --compile-bytecode --force "$REMOTE_SRC"
    fi
    ok "Installed via uv tool."

elif [ "$INSTALL_METHOD" = "pipx" ]; then
    info "Installing globally via pipx..."
    if [ "$IS_LOCAL_SOURCE" -eq 1 ]; then
        if [ "$EDITABLE" -eq 1 ]; then
            pipx install --force --editable "$SCRIPT_DIR"
        else
            pipx install --force "$SCRIPT_DIR"
        fi
    else
        pipx install --force "$REMOTE_SRC"
    fi
    ok "Installed via pipx."

elif [ "$INSTALL_METHOD" = "venv" ]; then
    info "Installing into dedicated standalone environment (~/.local/share/erboard/venv)..."
    mkdir -p "$(dirname "$VENV_DIR")"
    python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install --upgrade pip --quiet
    if [ "$IS_LOCAL_SOURCE" -eq 1 ]; then
        if [ "$EDITABLE" -eq 1 ]; then
            "$VENV_DIR/bin/pip" install --upgrade -e "$SCRIPT_DIR" --quiet
        else
            "$VENV_DIR/bin/pip" install --upgrade "$SCRIPT_DIR" --quiet
        fi
    else
        "$VENV_DIR/bin/pip" install --upgrade "$REMOTE_SRC" --quiet
    fi
    ln -sf "$VENV_DIR/bin/erboard" "$BIN_DIR/erboard"
    ok "Installed standalone into $VENV_DIR with symlink at $BIN_DIR/erboard."
fi

# ---- Verify PATH -----------------------------------------------------------
echo
if ! check_cmd erboard; then
    warn "$BIN_DIR is not currently in your PATH."
    info "To use 'erboard' from anywhere, add this line to your ~/.bashrc or ~/.zshrc:"
    echo
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
    echo
    export PATH="$BIN_DIR:$PATH"
fi

if check_cmd erboard; then
    VERSION_OUTPUT="$(erboard version 2>/dev/null || true)"
    ok "$VERSION_OUTPUT successfully installed and verified!"
else
    warn "Executable installed to $BIN_DIR/erboard."
fi

# ---- Install Shell Autocompletion -------------------------------------------
if check_cmd erboard; then
    USER_SHELL="$(basename "${SHELL:-bash}")"
    if [ "$USER_SHELL" = "zsh" ] || [ -f "$HOME/.zshrc" ]; then
        erboard completion install zsh >/dev/null 2>&1 || true
    fi
    if [ "$USER_SHELL" = "bash" ] || [ -f "$HOME/.bashrc" ]; then
        erboard completion install bash >/dev/null 2>&1 || true
    fi
    if [ "$USER_SHELL" = "fish" ] || [ -d "$HOME/.config/fish" ]; then
        erboard completion install fish >/dev/null 2>&1 || true
    fi
    ok "Installed blue-themed interactive Tab/Space autocomplete for $USER_SHELL (run 'source ~/.${USER_SHELL}rc' or open a new terminal to activate)."
fi

# ---- Ensure ~/.erboard Directory --------------------------------------------
mkdir -p "$ERB_DATA_DIR"
mkdir -p "$ERB_DATA_DIR/completions"

if [ "$IS_LOCAL_SOURCE" -eq 1 ] && [ -f "$SCRIPT_DIR/src/erboard/llm/vertex_locations.json" ] && [ ! -f "$ERB_DATA_DIR/vertex_locations.json" ]; then
    cp "$SCRIPT_DIR/src/erboard/llm/vertex_locations.json" "$ERB_DATA_DIR/vertex_locations.json" 2>/dev/null || true
elif check_cmd erboard && [ ! -f "$ERB_DATA_DIR/vertex_locations.json" ]; then
    TOOL_PYTHON=""
    if [ "$INSTALL_METHOD" = "venv" ] && [ -x "$VENV_DIR/bin/python" ]; then
        TOOL_PYTHON="$VENV_DIR/bin/python"
    elif [ "$INSTALL_METHOD" = "uv" ] && check_cmd uv; then
        UV_TOOL_DIR="$(uv tool dir 2>/dev/null || true)"
        UV_TOOL_DIR="${UV_TOOL_DIR%/}"
        if [ -n "$UV_TOOL_DIR" ] && [ -x "$UV_TOOL_DIR/erboard/bin/python" ]; then
            TOOL_PYTHON="$UV_TOOL_DIR/erboard/bin/python"
        fi
    fi
    if [ -z "$TOOL_PYTHON" ]; then
        ERB_BIN="$(command -v erboard 2>/dev/null || true)"
        if [ -n "$ERB_BIN" ] && [ -f "$ERB_BIN" ]; then
            SHEBANG="$(head -n 1 "$ERB_BIN" 2>/dev/null || true)"
            case "$SHEBANG" in
                '#!'*)
                    CANDIDATE="${SHEBANG#\#!}"
                    CANDIDATE="${CANDIDATE#"${CANDIDATE%%[![:space:]]*}"}"
                    case "$CANDIDATE" in
                        *python*)
                            if [ -x "$CANDIDATE" ] && [ "$CANDIDATE" != "/usr/bin/env" ]; then
                                TOOL_PYTHON="$CANDIDATE"
                            fi
                            ;;
                    esac
                    ;;
            esac
        fi
    fi
    if [ -z "$TOOL_PYTHON" ] && [ -x "$HOME/.local/pipx/venvs/erboard/bin/python" ]; then
        TOOL_PYTHON="$HOME/.local/pipx/venvs/erboard/bin/python"
    fi
    if [ -n "$TOOL_PYTHON" ]; then
        "$TOOL_PYTHON" -c "from erboard.llm.settings import ensure_vertex_locations_file; ensure_vertex_locations_file()" 2>/dev/null || true
    fi
fi

# ---- Refresh Existing Project Reports UI Assets & docs.json -----------------
if [ -d "$ERB_DATA_DIR/reports" ] && [ -n "$(ls -A "$ERB_DATA_DIR/reports" 2>/dev/null)" ] && check_cmd erboard; then
    erboard dashboard --all --refresh-ui --no-serve >/dev/null 2>&1 || true
fi

# ---- Interactive Setup Prompt ----------------------------------------------
ENV_FILE="$ERB_DATA_DIR/.env"
if [ ! -f "$ENV_FILE" ]; then
    echo
    info "No ~/.erboard/.env file found."
    info "ERBoard needs an LLM provider (Google Gemini, Vertex AI, OpenRouter, or Ollama) to run reviews."
    echo
    if [[ -t 0 ]] && [[ -t 1 ]]; then
        read -r -p "Would you like to run 'erboard setup' now to configure credentials? [Y/n] " response || response="y"
        response="${response:-y}"
        if [[ "$response" =~ ^([yY][eE][sS]|[yY])$ ]]; then
            erboard setup
        else
            info "You can configure your credentials anytime by running: erboard setup"
        fi
    elif [[ -t 1 ]] && [[ -r /dev/tty ]]; then
        read -r -p "Would you like to run 'erboard setup' now to configure credentials? [Y/n] " response < /dev/tty || response="y"
        response="${response:-y}"
        if [[ "$response" =~ ^([yY][eE][sS]|[yY])$ ]]; then
            erboard setup < /dev/tty
        else
            info "You can configure your credentials anytime by running: erboard setup"
        fi
    else
        info "Run 'erboard setup' anytime to configure your credentials."
    fi
else
    ok "Found existing global configuration at $ENV_FILE."
fi

# ---- Pre-fetch Model Catalogs for 0ms Tab Completion ------------------------
if check_cmd erboard; then
    erboard models --refresh >/dev/null 2>&1 || true
fi

echo
printf '%s%s🎉 ERBoard is ready to use!%s\n' "$BOLD" "$GREEN" "$RESET"
echo "Run reviews from any project directory:"
echo "  erboard review <path-to-repo>"
echo "  erboard review ."
echo
