# term-saver

A terminal screensaver for **GNOME on Wayland** and **WSL (Windows 10/11)**,
built for OLED panels. After 150 seconds without user input it covers the screen
with a pure black, fullscreen truecolour terminal animation that rotates to a
different random animation every 45 seconds. Any key press, click, or mouse
motion dismisses it, and it never locks the session.

**[View all 11 animation screenshots →](docs/screenshots.md)**

| `donut` | `maze` |
| :---: | :---: |
| [![donut](docs/screenshots/donut.png)](docs/screenshots.md#donut) | [![maze](docs/screenshots/maze.png)](docs/screenshots.md#maze) |
| **`sort-race`** | **`plasma`** |
| [![sort-race](docs/screenshots/sort-race.png)](docs/screenshots.md#sort-race) | [![plasma](docs/screenshots/plasma.png)](docs/screenshots.md#plasma) |

## Quick Start

```bash
git clone https://github.com/sudo-ramonkey/term-saver.git
cd term-saver

# Preview immediately in your current terminal (no GTK/VTE required)
PYTHONPATH=src python3 -m term_saver show --terminal --duration 10

# Or install the idle-monitoring daemon (auto-detects GNOME Wayland or WSL)
./install.sh

# Or install as a standard Python package (provides the `term-saver` command)
pip install --user .   # or: pipx install .
```

## Animations

Run `term-saver --list-animations` for the current list, or browse the
**[full screenshots gallery](docs/screenshots.md)**. The 11 bundled animations:

| Name | Description |
| --- | --- |
| `maze` | Windows 95 style 3D Maze raycaster: textured brick/stone corridors, glowing trophy goal and live minimap |
| `snake` | Classic arcade Snake in a centred neon frame: square-cell gradient snake, pulsing fruit, golden bonus stars, SCORE/HI header and sparkle bursts |
| `sort` | Sorting visualizer: rainbow bars cycle through 17 algorithms including quicksort, timsort, bitonic, comb, cycle, gnome and bogosort with live counters and pointer rail |
| `sort-race` | 2×2 sorting race across rotating matchups of 17 algorithms (including Bogo Sort!) with pointer rails, live progress bars, victory sweeps and podium badges |
| `ripple` | Single ripple spreading from the centre of a dark pool, rendered in glowing ASCII |
| `donut` | Spinning 3D torus with rainbow surface shading and specular highlights |
| `plasma` | Fluid truecolour aurora plasma of orbiting interference waves rendered in glowing ASCII |
| `fire` | Organic roaring fire with smooth rising tongues of flame and drifting glowing embers |
| `starfield` | 3D warp starfield: streaking stars rush past a vanishing point in blue-white light |
| `matrix` | Digital rain: cascades of glowing green glyphs with bright white-hot heads |
| `fireworks` | Rockets arc up from the bottom and burst into glittering truecolour fireworks |

Every animation is written in pure Python (standard library only), adapts to
the terminal size, and draws only glyphs and truecolour foregrounds on pure
black. There are three background-fill exceptions for seamless solid shapes:
`snake` draws its square-cell body and head as full-cell truecolour background
blocks, and `sort` / `sort-race` draw their bars as full-cell background blocks
with half-block tips; no other animation paints background fills.

## Requirements

### Common (all platforms)

- Python 3.11+ (`tomllib`); **no third-party Python packages**
- A truecolour monospace terminal/font (the default config uses `Iosevka SS15`)

### Linux (GNOME on Wayland)

- GNOME Shell / Mutter (`org.gnome.Mutter.IdleMonitor` and `org.gnome.ScreenSaver`) and systemd user units
- PyGObject with GTK 4, GDK 4, Pango, and VTE 3.91 (`gi.require_version("Vte", "3.91")`)
- `gsettings` with the `org.gnome.desktop.session` schema

Install dependencies on common distributions:

```bash
# openSUSE Tumbleweed
sudo zypper install python3-gobject gtk4 typelib-1_0-Gtk-4_0 typelib-1_0-Vte-3_91

# Fedora
sudo dnf install python3-gobject gtk4 vte291-gtk4

# Ubuntu / Debian
sudo apt-get install -y python3-gi gir1.2-gtk-4.0 gir1.2-vte-3.91

# Arch Linux
sudo pacman -S --noconfirm python-gobject gtk4 vte4
```

Tested on openSUSE Tumbleweed, GNOME Shell 51.2 on Wayland, GTK 4.24.2, VTE
0.84, and under Xvfb on a single 2560×1440 monitor (214×46 cells). Multi-monitor
layouts and key-focus handling on a real Wayland session still need live
verification.

### WSL (Windows 10/11)

- **Zero GTK/VTE dependencies required** for the default Windows Terminal (`wt`)
  and standalone terminal (`--terminal`) backends
- WSL interop enabled (default) so the daemon can query Windows idle time via
  `powershell.exe` (`user32.dll` `GetLastInputInfo`) and detect the Windows lock
  screen (`LogonUI.exe`)
- [Windows Terminal](https://aka.ms/terminal) (`wt.exe`) recommended for automatic
  fullscreen launching when idle
- Optional: GTK 4 + VTE 3.91 + WSLg if you explicitly want the `wslg` backend

## Install

```bash
./install.sh
```

Ensure `~/.local/bin` is on your `PATH` so you can run `term-saver` from anywhere.

### On GNOME Wayland

`install.sh` writes `~/.config/systemd/user/term-saver.service` (`Type=simple`,
`Environment="PYTHONPATH=<repo>/src"`,
`ExecStart="/usr/bin/python3" -m term_saver daemon`,
`Restart=on-failure`, `RestartSec=3`, `RestartPreventExitStatus=2`,
`WantedBy=default.target`), reloads the user manager, and runs
`systemctl --user enable --now term-saver.service`. Special characters in the
path are escaped for systemd. It also generates a managed launcher script at
`~/.local/bin/term-saver` (without clobbering an unrelated file) and runs:

```bash
gsettings set org.gnome.desktop.session idle-delay 0
```

so GNOME no longer blanks or locks the session on its own idle timer. The
previous `idle-delay` is saved once to `~/.config/term-saver/install-state`
(never overwritten, so re-running `install.sh` is idempotent).
`org.gnome.desktop.screensaver lock-enabled` is left untouched, so `Super+L`
still locks; the daemon does not show the saver while
`org.gnome.ScreenSaver.GetActive` is true.

### On WSL

`install.sh` automatically detects WSL and:

- Skips all `gsettings` / GNOME calls.
- Installs a managed launcher script at `~/.local/bin/term-saver`.
- If systemd user services are active (`systemctl --user show-environment`
  succeeds), installs and starts `~/.config/systemd/user/term-saver.service`
  without `graphical-session.target` dependencies and preserves
  `WSL_DISTRO_NAME` in the unit environment.
- If systemd is not active in WSL, keeps the `~/.local/bin/term-saver` launcher
  and prints instructions to either run `term-saver daemon` manually or enable
  systemd in `/etc/wsl.conf`:

  ```ini
  [boot]
  systemd=true
  ```

  Then run `wsl --shutdown` in PowerShell, reopen your distro, and re-run
  `./install.sh`.

#### WSL backends

Set `wsl_backend` in `~/.config/term-saver/config.toml` or pass `--backend` to
`term-saver show`:

| Backend | Behavior |
| --- | --- |
| `auto` (default) | Uses `wt` if `wt.exe` and `wsl.exe` are found, else `wslg` if GTK4/VTE + display are available, else `terminal` for interactive `show` |
| `wt` | Opens a new fullscreen Windows Terminal window running `term-saver show --terminal` |
| `wslg` | Opens the GTK 4 + VTE fullscreen window via WSLg (uses pointer-motion event controller instead of Mutter D-Bus) |
| `terminal` | Runs directly inside the current terminal (manual `show` only; not valid for background daemon) |

> **Tip:** In Windows Terminal, pressing any key dismisses `term-saver` and
> closes the fullscreen window immediately. Moving the mouse or pressing a key
> on Windows also dismisses it via the Windows idle monitor daemon.

## Uninstall

```bash
./uninstall.sh
```

- **All platforms:** stops, disables, and removes the systemd user unit (if
  available) and removes `~/.local/bin/term-saver` only if it is managed by
  this repo (or is a legacy symlink pointing at this repo's former `bin/` script).
- **GNOME Wayland:** restores `org.gnome.desktop.session idle-delay` from
  `~/.config/term-saver/install-state` (falling back to `uint32 300`). The state
  file is deleted only after `gsettings set` succeeds, so a failed restore can
  be retried by re-running `uninstall.sh`.
- **WSL:** skips `gsettings` restore.

## Configuration

Optional. Copy `config.example.toml` to `~/.config/term-saver/config.toml`, or
set `TERM_SAVER_CONFIG=/path/to/config.toml`. The file is parsed with
`tomllib`; unknown keys are logged and ignored.

| Key | Default | Meaning |
| --- | --- | --- |
| `idle_seconds` | `150` | Seconds of inactivity before the saver appears (1 to 604800) |
| `frame_rate` | `30` | Animation frame rate, 1–240 |
| `font_family` | `"Iosevka SS15"` | Terminal font family (GTK/VTE backend) |
| `font_size` | `18` | Terminal font size (GTK/VTE backend) |
| `dim` | `0.2` | Black dimming level, 0.0–1.0 (overlay in GTK/VTE; RGB scaling in `--terminal` mode) |
| `pixel_shift` | `true` | Slowly move the terminal inside the monitor (GTK/VTE backend) |
| `pixel_shift_seconds` | `60` | Seconds between pixel shifts (0.05 to 604800) |
| `pixel_shift_margin` | `8` | Extra terminal pixels beyond each monitor edge, 0–4096 (values ≤2 disable shifting) |
| `animation` | `"random"` | `"random"` rotates animations; any other name pins that one |
| `animations` | `[]` | Allowlist of animations for random rotation (empty = all) |
| `exclude_animations` | `[]` | Animations excluded from random rotation |
| `animation_seconds` | `45` | Seconds before switching to another random animation (0.05 to 604800; random mode only) |
| `wsl_backend` | `"auto"` | WSL display backend: `"auto"`, `"wt"`, `"wslg"`, or `"terminal"` |

All numeric values must be finite (`nan`/`inf` are rejected) and
`pixel_shift_margin` must be an integer from 0 to 4096. Invalid configuration
reports `term-saver: error: ...` and exits with status 2; the systemd unit uses
`RestartPreventExitStatus=2` so a bad config does not loop.

Environment overrides:

- `TERM_SAVER_CONFIG`: alternate config file path
- `TERM_SAVER_IDLE_SECONDS`: overrides `idle_seconds` (handy for testing)

## CLI

```text
term-saver [daemon]              # default: run the idle-monitoring daemon
term-saver show [OPTIONS]        # force the UI now
term-saver --list-animations     # print animation names and descriptions
term-saver --help
term-saver --version
```

`show` options:

- `--animation NAME` run this animation (`random` or a name from `--list-animations`); overrides config
- `--frame-rate N` animation frame rate (1–240)
- `--duration SECONDS` exit after this long (0.05–1000000; testing aid)
- `--terminal` run directly inside the current terminal (no GTK/VTE required)
- `--backend {auto,gtk,wt,wslg,terminal}` override the display backend

Examples:

```bash
term-saver show --duration 6
term-saver show --terminal --animation maze --duration 10
term-saver show --animation snake --duration 10
term-saver show --animation sort-race --duration 10
TERM_SAVER_IDLE_SECONDS=5 term-saver daemon
```

A hidden `_animate` mode is the worker VTE runs inside the terminal. On normal
runs it prints nothing except ANSI escape sequences; driver diagnostics go to
`$XDG_RUNTIME_DIR/term-saver/animate.log`.

## How it works

### GNOME on Wayland

- **Idle detection:** `daemon` (no GTK imports) polls
  `org.gnome.Mutter.IdleMonitor.GetIdletime` every 0.5 s over D-Bus. Once idle
  reaches `idle_seconds`, it checks `org.gnome.ScreenSaver.GetActive`; if the
  session is not locked it launches `show`. Any input drops idle below 1000 ms,
  terminating the UI and re-arming with cooldown/backoff.
- **Fullscreen windows:** GNOME does not support `wlr-layer-shell`, so each
  monitor gets an undecorated fullscreen GTK 4 window containing a VTE terminal
  running `_animate`. It does not need focus to cover the screen, and `Super+L`
  keeps working normally.
- **Dismissal:** any key press or mouse click dismisses immediately (capture
  phase event controllers). Pointer motion polls Mutter idle time every 0.2 s
  and dismisses when idle drops by more than 500 ms from a sample above 1000 ms.

### WSL (Windows 10/11)

- **Idle detection:** `daemon` spawns a persistent `powershell.exe` helper using
  `user32.dll` `GetLastInputInfo` (32-bit wraparound-safe) and checks for
  `LogonUI.exe` to detect the Windows lock screen (`Win+L`). It avoids
  `OpenInputDesktop`, which can fail in background systemd units.
- **Fullscreen terminal (`wt`):** launches `wt.exe --window new --fullscreen`
  running `term-saver show --terminal`, tracking the active instance through
  `ui.lock`. Any Windows input or keypress inside the terminal dismisses and
  closes it cleanly.
- **Standalone terminal (`--terminal`):** switches to the alternate screen
  (`CSI ?1049h`), sets the terminal background to pure black (`OSC 11`), hides
  the cursor, applies software RGB dimming according to `dim`, disables echo and
  canonical input, exits on any keypress, and restores terminal state on exit.
- **WSLg (`wslg`):** reuses the GTK 4 + VTE UI with `/mnt/wslg` socket detection
  and a `Gtk.EventControllerMotion` dismissal controller instead of Mutter D-Bus
  polling.

## OLED burn-in protection

- **Pure black:** windows, VTE background, cursor, and `--terminal` OSC 11
  background are all `#000000`. Unlit pixels on OLED panels stay truly off.
- **Dimming:** GTK/VTE places a non-interactive black overlay at `dim` alpha
  (default `0.2`) above the terminal. Standalone `--terminal` mode scales RGB
  foreground/background values by `1 - dim` while leaving pure black cells untouched.
- **Pixel shift (GTK/VTE):** when `pixel_shift = true` and `pixel_shift_margin > 2`
  (default `8`), the VTE is oversized by `2×margin` inside a `Gtk.Fixed` and
  shifted randomly within `±(margin - 2)` px every `pixel_shift_seconds` without
  changing the PTY size.
- **Always moving:** every animation stays in continuous motion, and random mode
  rotates to a new scene every 45 seconds by default.

## Logs and troubleshooting

- Daemon and UI log timestamped lines to stderr (the user journal):
  `journalctl --user -u term-saver -f`.
- Runtime files live in `$XDG_RUNTIME_DIR/term-saver/` (mode 0700; fallback
  `/run/user/<uid>/term-saver`, then `~/.cache/term-saver`): `ui.lock`,
  `daemon.lock`, and `animate.log` (rotated at 256 KiB).
- Single-instance locks (`ui.lock` and `daemon.lock`) are opened with
  `O_NOFOLLOW`, verified as regular files owned by the current user, and exit 0
  if another instance already holds the lock.
- On WSL, verify interop works with `powershell.exe -NoProfile -Command "echo ok"`
  and that Windows Terminal is installed (`wt.exe`). If `wt.exe` is unavailable,
  use `term-saver show --terminal` or install GTK 4 + VTE for the `wslg` backend.
- If WSL logs `[Errno 8] Exec format error` on `powershell.exe` or `wt.exe`,
  the `WSLInterop` `binfmt_misc` handler is missing or disabled (common after
  enabling systemd on some WSL builds). Fix it by running `wsl --shutdown` in
  Windows PowerShell and reopening WSL, or re-register it manually:

  ```bash
  # If /proc/sys/fs/binfmt_misc/WSLInterop does not exist:
  sudo sh -c 'echo :WSLInterop:M::MZ::/init:PF > /proc/sys/fs/binfmt_misc/register'
  # If it exists but is disabled:
  sudo sh -c 'echo 1 > /proc/sys/fs/binfmt_misc/WSLInterop'
  ```

  Also confirm `/etc/wsl.conf` does not set `[interop] enabled=false`.
  `term-saver show --terminal` works even when Windows interop is unavailable.

## License

[MIT](LICENSE)
