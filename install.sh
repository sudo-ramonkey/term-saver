#!/usr/bin/env bash
# Install term-saver as a systemd user service and disable GNOME's idle blank/lock.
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

if [[ ! -f "$TEMPLATE" ]]; then
  echo "error: missing unit template: $TEMPLATE" >&2
  exit 1
fi
if [[ ! -x "$LAUNCHER_TARGET" ]]; then
  chmod +x "$LAUNCHER_TARGET"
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

mkdir -p "$UNIT_DIR"
# Render the unit in one regex pass with Python: substitutions are never
# rescanned (so a project path containing "@USER@" stays literal), and values
# are escaped for systemd's double-quoted ExecStart argument syntax plus the
# unit's %-specifier expansion.
rendered="$(
  /usr/bin/python3 - "$TEMPLATE" "$PROJECT_DIR" "$USER_NAME" <<'PY'
import re
import sys

template_path, project_dir, user_name = sys.argv[1], sys.argv[2], sys.argv[3]
with open(template_path, encoding="utf-8") as handle:
    template = handle.read()


def escape_exec_argument(value: str) -> str:
    # Inside double quotes systemd interprets backslash escapes, $variables and
    # %specifiers; double each special character.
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
sys.stdout.write(re.sub(r"@PROJECT_DIR@|@USER@", lambda match: replacements[match.group(0)], template))
PY
)"
printf '%s\n' "$rendered" >"$UNIT_FILE"
echo "Installed $UNIT_FILE"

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

systemctl --user daemon-reload
systemctl --user enable --now term-saver.service

# Stop GNOME from blanking/locking on idle; term-saver handles idle instead.
# org.gnome.desktop.screensaver lock-enabled is intentionally left alone so Super+L still locks.
gsettings set org.gnome.desktop.session idle-delay 0

echo "term-saver installed and started."
echo "GNOME idle blank/lock disabled (org.gnome.desktop.session idle-delay 0); Super+L still locks."
