#!/usr/bin/env bash
# Install term-saver as a systemd user service on GNOME Wayland or WSL.
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
USER_NAME="${USER:-$(id -un)}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_HOME/systemd/user"
UNIT_FILE="$UNIT_DIR/term-saver.service"
TEMPLATE="$PROJECT_DIR/term-saver.service.in"
STATE_DIR="$CONFIG_HOME/term-saver"
STATE_FILE="$STATE_DIR/install-state"
LOCAL_BIN_DIR="$HOME/.local/bin"
LAUNCHER_LINK="$LOCAL_BIN_DIR/term-saver"
LAUNCHER_TARGET="$PROJECT_DIR/bin/term-saver"

is_wsl() {
  [[ -n "${WSL_DISTRO_NAME:-}" || -n "${WSL_INTEROP:-}" ]] && return 0
  grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null
}

link_launcher() {
  mkdir -p "$LOCAL_BIN_DIR"
  if [[ -L "$LAUNCHER_LINK" ]]; then
    if [[ "$(readlink -f -- "$LAUNCHER_LINK" 2>/dev/null || true)" == "$(readlink -f -- "$LAUNCHER_TARGET")" ]]; then
      echo "Launcher already linked: $LAUNCHER_LINK"
    else
      echo "warning: $LAUNCHER_LINK already points elsewhere; leaving it unchanged" >&2
    fi
  elif [[ -e "$LAUNCHER_LINK" ]]; then
    echo "warning: $LAUNCHER_LINK already exists and is not a symlink; leaving it unchanged" >&2
  else
    ln -s -- "$LAUNCHER_TARGET" "$LAUNCHER_LINK"
    echo "Linked $LAUNCHER_LINK -> $LAUNCHER_TARGET"
  fi
}

render_unit() {
  local mode="$1"
  local distro="${WSL_DISTRO_NAME:-}"
  mkdir -p "$UNIT_DIR"
  # Render the unit in one regex pass with Python: substitutions are never
  # rescanned (so a project path containing "@USER@" stays literal), and values
  # are escaped for systemd's double-quoted ExecStart argument syntax plus the
  # unit's %-specifier expansion.
  local rendered
  rendered="$(
    /usr/bin/python3 - "$TEMPLATE" "$PROJECT_DIR" "$USER_NAME" "$mode" "$distro" <<'PY'
import re
import sys

template_path, project_dir, user_name, mode, distro = sys.argv[1:6]
with open(template_path, encoding="utf-8") as handle:
    template = handle.read()


def escape_exec_argument(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "$$")
        .replace("%", "%%")
    )


def escape_description(value: str) -> str:
    return value.replace("%", "%%")


replacements = {
    "@PROJECT_DIR@": escape_exec_argument(project_dir),
    "@USER@": escape_description(user_name),
}
output = re.sub(r"@PROJECT_DIR@|@USER@", lambda match: replacements[match.group(0)], template)

if mode == "wsl":
    lines = []
    for line in output.splitlines():
        if line in ("After=graphical-session.target", "PartOf=graphical-session.target"):
            continue
        lines.append(line)
        if line == "Type=simple" and distro:
            lines.append(f'Environment="WSL_DISTRO_NAME={escape_exec_argument(distro)}"')
    output = "\n".join(lines) + "\n"

sys.stdout.write(output)
PY
  )"
  printf '%s\n' "$rendered" >"$UNIT_FILE"
  echo "Installed $UNIT_FILE"
}

if [[ ! -f "$TEMPLATE" ]]; then
  echo "error: missing unit template: $TEMPLATE" >&2
  exit 1
fi
if [[ ! -x "$LAUNCHER_TARGET" ]]; then
  chmod +x "$LAUNCHER_TARGET"
fi

if is_wsl; then
  link_launcher
  if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
    render_unit "wsl"
    systemctl --user daemon-reload
    systemctl --user enable --now term-saver.service
    echo "term-saver installed and started (WSL mode, systemd user service)."
  else
    echo "WSL detected without an active systemd user session."
    echo "Launcher installed at $LAUNCHER_LINK."
    echo "To run the background daemon manually:"
    echo "  $LAUNCHER_LINK daemon"
    echo "Or enable systemd in /etc/wsl.conf ([boot] systemd=true), restart WSL, and re-run ./install.sh."
  fi
  echo "Try it now with: term-saver show --terminal --duration 6"
  exit 0
fi

# Remember the idle-delay that was active before our first install so that
# uninstall can restore it. Never overwrite an existing saved value, which keeps
# repeated installs idempotent.
mkdir -p "$STATE_DIR"
if [[ ! -f "$STATE_FILE" ]]; then
  original_delay="$(gsettings get org.gnome.desktop.session idle-delay 2>/dev/null || true)"
  if [[ -z "$original_delay" ]]; then
    original_delay="uint32 300"
  fi
  printf '%s\n' "$original_delay" >"$STATE_FILE"
  echo "Saved current idle-delay ($original_delay) to $STATE_FILE"
fi

render_unit "gnome"
link_launcher

systemctl --user daemon-reload
systemctl --user enable --now term-saver.service

# Stop GNOME from blanking/locking on idle; term-saver handles idle instead.
# org.gnome.desktop.screensaver lock-enabled is intentionally left alone so Super+L still locks.
gsettings set org.gnome.desktop.session idle-delay 0

echo "term-saver installed and started."
echo "GNOME idle blank/lock disabled (org.gnome.desktop.session idle-delay 0); Super+L still locks."
