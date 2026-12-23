#!/usr/bin/env bash
# ============================================================================
#  uninstall.sh — One-line uninstaller for ERBoard (Engineering Review Board)
#  Usage: curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.sh | bash
# ============================================================================
set -euo pipefail

# ---- Configuration ---------------------------------------------------------
PACKAGE_NAME="erboard"
BIN_FILE="$HOME/.local/bin/erboard"
VENV_DIR="$HOME/.local/share/erboard"
if [ -n "${ERB_HOME:-}" ]; then
    ERB_DATA_DIR="${ERB_HOME%/}/.erboard"
else
    ERB_DATA_DIR="$HOME/.erboard"
fi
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
            echo "Uninstall ERBoard (Engineering Review Board) global CLI tool and clean up assets."
            echo ""
            echo "Options:"
            echo "  --purge, --all      Remove CLI binary AND permanently delete all data in ~/.erboard"
            echo "  --keep-data, -y     Remove CLI binary non-interactively, keeping ~/.erboard data"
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

validate_erb_data_dir() {
    local target="$1"
    local norm_target="$target"
    while [ -n "$norm_target" ] && [ "$norm_target" != "/" ] && [ "${norm_target%/}" != "$norm_target" ]; do
        norm_target="${norm_target%/}"
    done
    local norm_home="${HOME:-}"
    while [ -n "$norm_home" ] && [ "$norm_home" != "/" ] && [ "${norm_home%/}" != "$norm_home" ]; do
        norm_home="${norm_home%/}"
    done

    if [ -z "$norm_target" ] || [ "$norm_target" = "/" ]; then
        error "Safety check failed: invalid ERBoard data directory '$target'. Refusing to delete."
        return 1
    fi
    if [ -n "$norm_home" ] && [ "$norm_target" = "$norm_home" ]; then
        error "Safety check failed: ERBoard data directory '$target' resolves to HOME. Refusing to delete."
        return 1
    fi
    case "$norm_target" in
        */.erboard) ;;
        *)
            error "Safety check failed: ERBoard data directory '$target' does not end with '/.erboard'. Refusing to delete."
            return 1
            ;;
    esac
    if [ -L "$norm_target" ]; then
        error "Safety check failed: ERBoard data directory '$norm_target' is a symlink. Refusing to delete."
        return 1
    fi
    return 0
}

clean_rc_file() {
    local rc="$1"
    [ -f "$rc" ] || return 0

    local rc_dir
    rc_dir="$(dirname "$rc")"
    local tmp_file
    if check_cmd mktemp; then
        tmp_file="$(mktemp "${rc_dir}/.erboard-rc-clean.XXXXXX")"
    else
        tmp_file="${rc}.tmp.$$"
    fi

    if ! awk '
        BEGIN { skip_next = 0 }
        {
            if (index($0, "# ERBOARD CLI Autocomplete") > 0) {
                skip_next = 1
                next
            }
            if (skip_next == 1) {
                skip_next = 0
                if (index($0, ".erboard/completions/erboard.") > 0 || $0 ~ /(^|[[:space:]])(source|\.)[[:space:]]+.*erboard\./) {
                    next
                }
            }
            if (index($0, ".erboard/completions/erboard.") > 0) {
                next
            }
            print
        }
    ' "$rc" > "$tmp_file"; then
        rm -f "$tmp_file"
        return 1
    fi

    if ! cmp -s "$rc" "$tmp_file"; then
        cat "$tmp_file" > "$rc"
    fi
    rm -f "$tmp_file"
}

printf '\n%s%s============================================================%s\n' "$BOLD" "$CYAN" "$RESET"
printf '%s%s  ERBoard (Engineering Review Board) Global Uninstaller%s\n' "$BOLD" "$CYAN" "$RESET"
printf '%s%s============================================================%s\n\n' "$BOLD" "$CYAN" "$RESET"

UNINSTALLED=0

# ---- Shell Autocomplete Cleanup --------------------------------------------
ERB_DATA_DIR_SAFE=0
if validate_erb_data_dir "$ERB_DATA_DIR" >/dev/null 2>&1; then
    ERB_DATA_DIR_SAFE=1
fi
if [ "$ERB_DATA_DIR_SAFE" -eq 1 ]; then
    if check_cmd erboard; then
        erboard completion uninstall 2>/dev/null || true
    fi
    if [ ! -L "$ERB_DATA_DIR/completions" ]; then
        rm -rf "$ERB_DATA_DIR/completions"
    fi
elif [ "$PURGE" -eq 0 ]; then
    warn "Skipping completions cleanup for unsafe or symlinked path: $ERB_DATA_DIR"
fi
rm -f "$HOME/.bash_completions/erboard.sh" "$HOME/.bash_completion.d/erboard"
rm -f "$HOME/.config/fish/completions/erboard.fish"
rm -f "$HOME/.zfunc/_erboard" "$HOME/.zsh/completion/_erboard"
for rc in "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.config/fish/config.fish"; do
    clean_rc_file "$rc"
done

# 1. uv tool
if check_cmd uv; then
    if uv tool list 2>/dev/null | grep -q "$PACKAGE_NAME"; then
        info "Uninstalling $PACKAGE_NAME from uv tool..."
        uv tool uninstall "$PACKAGE_NAME"
        ok "Uninstalled via uv tool."
        UNINSTALLED=1
    fi
    uv tool uninstall "engineering-review-board" 2>/dev/null || true
fi

# 2. pipx
if check_cmd pipx; then
    if pipx list 2>/dev/null | grep -q "$PACKAGE_NAME"; then
        info "Uninstalling $PACKAGE_NAME from pipx..."
        pipx uninstall "$PACKAGE_NAME"
        ok "Uninstalled via pipx."
        UNINSTALLED=1
    fi
    pipx uninstall "engineering-review-board" 2>/dev/null || true
fi

# 3. Standalone Venv (~/.local/share/erboard)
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

if [ "$UNINSTALLED" -eq 0 ]; then
    ok "No active global ERBoard binary found (already uninstalled)."
fi

# ---- User Data (~/.erboard) Cleanup ----------------------------------------
if [ -d "$ERB_DATA_DIR" ] || [ -L "$ERB_DATA_DIR" ]; then
    echo
    if [ "$PURGE" -eq 1 ]; then
        validate_erb_data_dir "$ERB_DATA_DIR" || exit 1
        info "Purging all ERBoard configuration, credentials, and reports ($ERB_DATA_DIR)..."
        rm -rf "$ERB_DATA_DIR"
        ok "Purged $ERB_DATA_DIR."
    elif [ "$KEEP_DATA" -eq 1 ]; then
        info "Keeping configuration and reports intact at $ERB_DATA_DIR."
    else
        HAS_TTY=0
        if [[ -t 0 ]] && [[ -t 1 ]]; then
            HAS_TTY=1
        elif [[ -t 1 ]] && [[ -r /dev/tty ]]; then
            HAS_TTY=2
        fi

        if [ "$HAS_TTY" -eq 0 ]; then
            info "Non-interactive session. Keeping configuration and reports at $ERB_DATA_DIR (use --purge to delete)."
        else
            validate_erb_data_dir "$ERB_DATA_DIR" || exit 1
            info "Found user data directory at $ERB_DATA_DIR."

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
            if [ -f "$ERB_DATA_DIR/.env" ] || [ -f "$ERB_DATA_DIR/agent_config.json" ]; then
                ans=$(ask_user "Remove global credentials and agent config (~/.erboard/.env, ~/.erboard/agent_config.json)? [y/N] ")
                if [[ "$ans" =~ ^([yY][eE][sS]|[yY])$ ]]; then
                    rm -f "$ERB_DATA_DIR/.env" "$ERB_DATA_DIR/agent_config.json"
                    ok "Removed credentials and agent config."
                else
                    info "Preserved global credentials and configuration."
                fi
            fi

            # 2. Generated review reports
            if [ -d "$ERB_DATA_DIR/reports" ]; then
                ans=$(ask_user "Remove all generated review reports (~/.erboard/reports/)? [y/N] ")
                if [[ "$ans" =~ ^([yY][eE][sS]|[yY])$ ]]; then
                    rm -rf "$ERB_DATA_DIR/reports"
                    ok "Removed ~/.erboard/reports/."
                else
                    info "Preserved generated review reports."
                fi
            fi

            # Remove empty ~/.erboard if no files/directories remain
            rmdir "$ERB_DATA_DIR" 2>/dev/null && ok "Removed empty directory $ERB_DATA_DIR." || true
        fi
    fi
fi

echo
printf '%s%s✓ ERBoard (Engineering Review Board) uninstallation complete.%s\n' "$BOLD" "$GREEN" "$RESET"
echo
