#!/usr/bin/env bash
# Remove the term-saver user service and restore GNOME's idle blank/lock delay.
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_HOME/systemd/user"
UNIT_FILE="$UNIT_DIR/term-saver.service"
STATE_DIR="$CONFIG_HOME/term-saver"
STATE_FILE="$STATE_DIR/install-state"
LAUNCHER_PATH="$HOME/.local/bin/term-saver"
LEGACY_LAUNCHER_TARGET="$PROJECT_DIR/bin/term-saver"
MANAGED_MARKER="# managed-by: term-saver install.sh"
PROJECT_MARKER="# project-dir: $PROJECT_DIR"

is_wsl() {
  [[ -n "${WSL_DISTRO_NAME:-}" || -n "${WSL_INTEROP:-}" ]] && return 0
  grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null
}

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user disable --now term-saver.service 2>/dev/null || true
fi
rm -f -- "$UNIT_FILE"
if command -v systemctl >/dev/null 2>&1; then
  # A failed reload must not prevent restoring the user's idle-delay below.
  systemctl --user daemon-reload 2>/dev/null || true
fi

if [[ -L "$LAUNCHER_PATH" ]]; then
  link_dest="$(readlink -m -- "$LAUNCHER_PATH" 2>/dev/null || true)"
  target_legacy="$(readlink -m -- "$LEGACY_LAUNCHER_TARGET" 2>/dev/null || true)"
  if [[ -n "$link_dest" && -n "$target_legacy" && "$link_dest" == "$target_legacy" ]]; then
    rm -f -- "$LAUNCHER_PATH"
    echo "Removed legacy launcher symlink $LAUNCHER_PATH"
  else
    echo "Leaving $LAUNCHER_PATH (points to ${link_dest:-unknown})"
  fi
elif [[ -f "$LAUNCHER_PATH" ]]; then
  if grep -Fqx -- "$MANAGED_MARKER" "$LAUNCHER_PATH" && grep -Fqx -- "$PROJECT_MARKER" "$LAUNCHER_PATH"; then
    rm -f -- "$LAUNCHER_PATH"
    echo "Removed launcher $LAUNCHER_PATH"
  else
    echo "Leaving $LAUNCHER_PATH (not managed by this repo)"
  fi
fi

if is_wsl; then
  echo "term-saver uninstalled (WSL mode)."
  exit 0
fi

restore_delay="uint32 300"
if [[ -f "$STATE_FILE" ]]; then
  saved="$(head -n 1 -- "$STATE_FILE" | tr -d '\r\n' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/[[:space:]][[:space:]]*/ /g')"
  if [[ "$saved" =~ ^uint32\ ([0-9]+)$ ]]; then
    saved_num="${BASH_REMATCH[1]}"
    while [[ ${#saved_num} -gt 1 && "${saved_num:0:1}" == "0" ]]; do
      saved_num="${saved_num:1}"
    done
    if [[ ${#saved_num} -lt 10 ]] || { [[ ${#saved_num} -eq 10 ]] && [[ ! "$saved_num" > "4294967295" ]]; }; then
      restore_delay="uint32 $saved_num"
    fi
  fi
fi

# Keep install-state until the restore actually succeeded, so a failed
# gsettings call can be retried by running uninstall.sh again.
if gsettings set org.gnome.desktop.session idle-delay "$restore_delay"; then
  if [[ -f "$STATE_FILE" ]]; then
    rm -f -- "$STATE_FILE"
  fi
  echo "term-saver uninstalled."
  echo "GNOME idle blank/lock restored (org.gnome.desktop.session idle-delay $restore_delay)."
else
  echo "term-saver uninstalled."
  if [[ -f "$STATE_FILE" ]]; then
    echo "error: could not restore org.gnome.desktop.session idle-delay; kept $STATE_FILE for retry" >&2
  else
    echo "error: could not restore org.gnome.desktop.session idle-delay" >&2
  fi
  exit 1
fi
