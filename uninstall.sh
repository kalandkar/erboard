#!/usr/bin/env bash
# ============================================================================
#  uninstall.sh — One-line uninstaller for Engineering Review Board (ERB)
#  Usage: curl -fsSL https://raw.githubusercontent.com/kaustubh-26/engineering-review-board/main/uninstall.sh | bash
# ============================================================================
set -euo pipefail

# ---- Configuration ---------------------------------------------------------
PACKAGE_NAME="engineering-review-board"
BIN_FILE="$HOME/.local/bin/erboard"
VENV_DIR="$HOME/.local/share/erb"
ERB_HOME="$HOME/.erb"
# ----------------------------------------------------------------------------

# ---- Parse Options ---------------------------------------------------------
PURGE=0
KEEP_DATA=0

for arg in "$@"; do
    case "$arg" in
        --purge|--all)
            PURGE=1
            ;;
        --keep-data|--yes|-y)
            KEEP_DATA=1
            ;;
        -h|--help)
            echo "Usage: ./uninstall.sh [OPTIONS]"
            echo ""
            echo "Uninstall Engineering Review Board (ERB) global CLI tool and clean up assets."
            echo ""
            echo "Options:"
            echo "  --purge, --all      Remove CLI binary AND permanently delete all data in ~/.erb"
            echo "  --keep-data, -y     Remove CLI binary non-interactively, keeping ~/.erb data"
            echo "  -h, --help          Show this help message and exit"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            echo "Run './uninstall.sh --help' for usage." >&2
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

check_cmd() { command -v "$1" >/dev/null 2>&1; }

printf '\n%s%s============================================================%s\n' "$BOLD" "$CYAN" "$RESET"
printf '%s%s  Engineering Review Board (ERB) Global Uninstaller%s\n' "$BOLD" "$CYAN" "$RESET"
printf '%s%s============================================================%s\n\n' "$BOLD" "$CYAN" "$RESET"

UNINSTALLED=0

# ---- Shell Autocomplete Cleanup --------------------------------------------
if check_cmd erboard; then
    erboard completion uninstall 2>/dev/null || true
elif check_cmd erb; then
    erb completion uninstall 2>/dev/null || true
fi
rm -rf "$ERB_HOME/completions"
rm -f "$HOME/.bash_completions/erboard.sh" "$HOME/.bash_completion.d/erboard"
rm -f "$HOME/.config/fish/completions/erboard.fish" "$HOME/.config/fish/completions/erb.fish"
rm -f "$HOME/.zfunc/_erboard" "$HOME/.zsh/completion/_erboard"
for rc in "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.config/fish/config.fish"; do
    if [ -f "$rc" ]; then
        sed -i.bak '/# ERBOARD CLI Autocomplete/,+1d' "$rc" 2>/dev/null || true
        sed -i.bak '/# ERB CLI Autocomplete/,+1d' "$rc" 2>/dev/null || true
        sed -i.bak '/\.erb\/completions\/erboard\./d' "$rc" 2>/dev/null || true
        sed -i.bak '/\.erb\/completions\/erb\./d' "$rc" 2>/dev/null || true
        rm -f "${rc}.bak"
    fi
done

# 1. uv tool
if check_cmd uv; then
    if uv tool list 2>/dev/null | grep -q "$PACKAGE_NAME"; then
        info "Uninstalling $PACKAGE_NAME from uv tool..."
        uv tool uninstall "$PACKAGE_NAME"
        ok "Uninstalled via uv tool."
        UNINSTALLED=1
    fi
fi

# 2. pipx
if check_cmd pipx; then
    if pipx list 2>/dev/null | grep -q "$PACKAGE_NAME"; then
        info "Uninstalling $PACKAGE_NAME from pipx..."
        pipx uninstall "$PACKAGE_NAME"
        ok "Uninstalled via pipx."
        UNINSTALLED=1
    fi
fi

# 3. Standalone Venv (~/.local/share/erb)
if [ -d "$VENV_DIR" ]; then
    info "Removing standalone environment at $VENV_DIR..."
    rm -rf "$VENV_DIR"
    ok "Removed $VENV_DIR."
    UNINSTALLED=1
fi

# 4. Binary / Symlink Cleanup (~/.local/bin/erboard)
if [ -e "$BIN_FILE" ] || [ -L "$BIN_FILE" ]; then
    info "Removing executable at $BIN_FILE..."
    rm -f "$BIN_FILE"
    ok "Removed $BIN_FILE."
    UNINSTALLED=1
fi
if [ -e "$HOME/.local/bin/erb" ] || [ -L "$HOME/.local/bin/erb" ]; then
    rm -f "$HOME/.local/bin/erb"
fi

if [ "$UNINSTALLED" -eq 0 ]; then
    ok "No active global ERB binary found (already uninstalled)."
fi

# ---- User Data (~/.erb) Cleanup --------------------------------------------
if [ -d "$ERB_HOME" ]; then
    echo
    if [ "$PURGE" -eq 1 ]; then
        info "Purging all ERB configuration, credentials, and reports ($ERB_HOME)..."
        rm -rf "$ERB_HOME"
        ok "Purged $ERB_HOME."
    elif [ "$KEEP_DATA" -eq 1 ]; then
        info "Keeping configuration and reports intact at $ERB_HOME."
    else
        HAS_TTY=0
        if [[ -t 0 ]] && [[ -t 1 ]]; then
            HAS_TTY=1
        elif [[ -t 1 ]] && [[ -r /dev/tty ]]; then
            HAS_TTY=2
        fi

        if [ "$HAS_TTY" -eq 0 ]; then
            info "Non-interactive session. Keeping configuration and reports at $ERB_HOME (use --purge to delete)."
        else
            info "Found user data directory at $ERB_HOME."

            ask_user() {
                local prompt="$1"
                local reply="n"
                if [ "$HAS_TTY" -eq 1 ]; then
                    read -r -p "$prompt" reply || reply="n"
                else
                    read -r -p "$prompt" reply < /dev/tty || reply="n"
                fi
                echo "${reply:-n}"
            }

            # 1. Credentials and agent config
            if [ -f "$ERB_HOME/.env" ] || [ -f "$ERB_HOME/agent_config.json" ]; then
                ans=$(ask_user "Remove global credentials and agent config (~/.erb/.env, ~/.erb/agent_config.json)? [y/N] ")
                if [[ "$ans" =~ ^([yY][eE][sS]|[yY])$ ]]; then
                    rm -f "$ERB_HOME/.env" "$ERB_HOME/agent_config.json"
                    ok "Removed credentials and agent config."
                else
                    info "Preserved global credentials and configuration."
                fi
            fi

            # 2. Generated review reports
            if [ -d "$ERB_HOME/reports" ]; then
                ans=$(ask_user "Remove all generated review reports (~/.erb/reports/)? [y/N] ")
                if [[ "$ans" =~ ^([yY][eE][sS]|[yY])$ ]]; then
                    rm -rf "$ERB_HOME/reports"
                    ok "Removed ~/.erb/reports/."
                else
                    info "Preserved generated review reports."
                fi
            fi

            # Remove empty ~/.erb if no files/directories remain
            rmdir "$ERB_HOME" 2>/dev/null && ok "Removed empty directory $ERB_HOME." || true
        fi
    fi
fi

echo
printf '%s%s✓ Engineering Review Board uninstallation complete.%s\n' "$BOLD" "$GREEN" "$RESET"
echo
