#!/usr/bin/env bash
# Install term-saver as a systemd user service on GNOME Wayland or WSL.
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$PROJECT_DIR/src"
USER_NAME="${USER:-$(id -un)}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_HOME/systemd/user"
UNIT_FILE="$UNIT_DIR/term-saver.service"
TEMPLATE="$PROJECT_DIR/term-saver.service.in"
STATE_DIR="$CONFIG_HOME/term-saver"
STATE_FILE="$STATE_DIR/install-state"
LOCAL_BIN_DIR="$HOME/.local/bin"
LAUNCHER_PATH="$LOCAL_BIN_DIR/term-saver"
LEGACY_LAUNCHER_TARGET="$PROJECT_DIR/bin/term-saver"
MANAGED_MARKER="# managed-by: term-saver install.sh"

is_wsl() {
  [[ -n "${WSL_DISTRO_NAME:-}" || -n "${WSL_INTEROP:-}" ]] && return 0
  grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null
}

write_managed_launcher() {
  local quoted_src
  quoted_src="$(/usr/bin/python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$SRC_DIR")"
  {
    printf '%s\n' '#!/usr/bin/env bash'
    printf '%s\n' "$MANAGED_MARKER"
    printf '# project-dir: %s\n' "$PROJECT_DIR"
    printf 'export PYTHONPATH=%s"${PYTHONPATH:+:$PYTHONPATH}"\n' "$quoted_src"
    printf '%s\n' 'exec /usr/bin/python3 -m term_saver "$@"'
  } >"$LAUNCHER_PATH"
  chmod 0755 -- "$LAUNCHER_PATH"
  echo "Installed launcher $LAUNCHER_PATH"
}

install_launcher() {
  mkdir -p "$LOCAL_BIN_DIR"
  if [[ -L "$LAUNCHER_PATH" ]]; then
    local link_dest target_legacy
    link_dest="$(readlink -m -- "$LAUNCHER_PATH" 2>/dev/null || true)"
    target_legacy="$(readlink -m -- "$LEGACY_LAUNCHER_TARGET" 2>/dev/null || true)"
    if [[ -n "$link_dest" && -n "$target_legacy" && "$link_dest" == "$target_legacy" ]]; then
      rm -f -- "$LAUNCHER_PATH"
      write_managed_launcher
    else
      echo "warning: $LAUNCHER_PATH already points elsewhere; leaving it unchanged" >&2
    fi
  elif [[ -e "$LAUNCHER_PATH" ]]; then
    if [[ -f "$LAUNCHER_PATH" ]] && grep -Fqx -- "$MANAGED_MARKER" "$LAUNCHER_PATH"; then
      write_managed_launcher
    else
      echo "warning: $LAUNCHER_PATH already exists and is not managed by term-saver; leaving it unchanged" >&2
    fi
  else
    write_managed_launcher
  fi
}

render_unit() {
  local mode="$1"
  local distro="${WSL_DISTRO_NAME:-}"
  mkdir -p "$UNIT_DIR"
  # Render the unit in one regex pass with Python: substitutions are never
  # rescanned (so a project path containing "@USER@" stays literal), and values
  # are escaped for systemd's double-quoted Environment syntax plus the unit's
  # %-specifier expansion.
  local rendered
  rendered="$(
    /usr/bin/python3 - "$TEMPLATE" "$SRC_DIR" "$USER_NAME" "$mode" "$distro" <<'PY'
import re
import sys

template_path, src_dir, user_name, mode, distro = sys.argv[1:6]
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
    "@SRC_DIR@": escape_exec_argument(src_dir),
    "@USER@": escape_description(user_name),
}
output = re.sub(r"@SRC_DIR@|@USER@", lambda match: replacements[match.group(0)], template)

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
if [[ ! -d "$SRC_DIR/term_saver" ]]; then
  echo "error: missing package directory: $SRC_DIR/term_saver" >&2
  exit 1
fi

if is_wsl; then
  install_launcher
  if [[ -f /proc/sys/fs/binfmt_misc/status ]]; then
    binfmt_state="$(tr -d '[:space:]' </proc/sys/fs/binfmt_misc/status 2>/dev/null || true)"
    interop_ready=0
    if [[ "$binfmt_state" == "enabled" ]]; then
      for entry in /proc/sys/fs/binfmt_misc/WSLInterop*; do
        if [[ -f "$entry" ]] && head -n 1 -- "$entry" 2>/dev/null | grep -q '^enabled$'; then
          interop_ready=1
          break
        fi
      done
    fi
    if [[ "$interop_ready" -eq 0 ]]; then
      echo "warning: WSLInterop is not enabled in /proc/sys/fs/binfmt_misc." >&2
      echo "  Running Windows .exe files (powershell.exe / wt.exe) will fail with Exec format error." >&2
      echo "  Fix: run 'wsl --shutdown' in Windows PowerShell and reopen WSL, or run:" >&2
      echo "    sudo sh -c 'echo :WSLInterop:M::MZ::/init:PF > /proc/sys/fs/binfmt_misc/register'" >&2
      echo "  (If WSLInterop exists but is disabled, run: sudo sh -c 'echo 1 > /proc/sys/fs/binfmt_misc/WSLInterop')" >&2
      echo "  Standalone mode still works without interop: term-saver show --terminal" >&2
    fi
  fi
  if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
    render_unit "wsl"
    systemctl --user daemon-reload
    systemctl --user enable --now term-saver.service
    echo "term-saver installed and started (WSL mode, systemd user service)."
  else
    echo "WSL detected without an active systemd user session."
    echo "Launcher installed at $LAUNCHER_PATH."
    echo "To run the background daemon manually:"
    echo "  $LAUNCHER_PATH daemon"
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
install_launcher

systemctl --user daemon-reload
systemctl --user enable --now term-saver.service

# Stop GNOME from blanking/locking on idle; term-saver handles idle instead.
# org.gnome.desktop.screensaver lock-enabled is intentionally left alone so Super+L still locks.
gsettings set org.gnome.desktop.session idle-delay 0

echo "term-saver installed and started."
echo "GNOME idle blank/lock disabled (org.gnome.desktop.session idle-delay 0); Super+L still locks."
