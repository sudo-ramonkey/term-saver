# term-saver

A terminal screensaver for GNOME on Wayland, built for OLED panels. After 150
seconds without user input it covers every monitor with a pure black,
undecorated fullscreen window running a VTE terminal, where a collection of
original terminal animations plays continuously in 24-bit colour. It rotates to
a different random animation every 45 seconds. Any key press, mouse click, or
pointer motion dismisses it (pointer motion via the idle poll described below),
and it never locks the session.

GNOME does not support `wlr-layer-shell`, so each monitor gets an ordinary
fullscreen GTK4 window. It does not need focus to cover the screen, and `Super+L`
keeps working normally.

## Animations

Run `term-saver --list-animations` for the current list. The 12 bundled animations:

| Name | Description |
| --- | --- |
| `doom` | 3D Doom-style terminal raycaster: UAC techbase corridors, floating demons, plasma fire and dynamic lighting |
| `maze` | Windows 95 style 3D Maze raycaster: textured brick/stone corridors, glowing trophy goal and live minimap |
| `snake` | Classic arcade Snake in a centred neon frame: square-cell gradient snake, pulsing fruit, golden bonus stars, SCORE/HI header and sparkle bursts |
| `sort` | Sorting visualizer: rainbow bars cycle through 17 algorithms including quicksort, timsort, bitonic, comb, cycle, gnome and bogosort with live counters and pointer rail |
| `sort-race` | 2x2 sorting race across rotating matchups of 17 algorithms (including Bogo Sort!) with pointer rails, live progress bars, victory sweeps and podium badges |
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

- Linux desktop with GNOME Shell / Mutter (uses `org.gnome.Mutter.IdleMonitor`
  and `org.gnome.ScreenSaver` on the session bus) and systemd user units
- Python 3.11+ (`tomllib`) at `/usr/bin/python3`; no third-party Python packages
- PyGObject with GTK 4, GDK 4, Pango and VTE 3.91 (`gi.require_version("Vte", "3.91")`)
- A monospace font; the default configuration uses `Iosevka SS15`
- `gsettings` with the `org.gnome.desktop.session` schema

Tested on openSUSE Tumbleweed, GNOME Shell 51.2 on Wayland, GTK 4.24.2, VTE
0.84, and under Xvfb on a single 2560x1440 monitor (214x46 cells). Multi-monitor
layouts and key-focus handling on a real Wayland session still need live
verification.

## Install

```bash
./install.sh
```

`install.sh` writes `~/.config/systemd/user/term-saver.service` (Type=simple,
`ExecStart="/usr/bin/python3" "<repo>/bin/term-saver" daemon`, Restart=on-failure,
RestartSec=3, RestartPreventExitStatus=2, WantedBy=default.target), reloads the
user manager, and runs `systemctl --user enable --now term-saver.service`. The
project path is quoted in the unit and `%` is escaped as `%%`. It also links
`~/.local/bin/term-saver` to `<repo>/bin/term-saver` (without clobbering an
unrelated file) and runs:

```bash
gsettings set org.gnome.desktop.session idle-delay 0
```

so GNOME no longer blanks or locks the session on its own idle timer. Before
changing it, the previous `idle-delay` value is saved once to
`~/.config/term-saver/install-state` (an existing state file is never
overwritten, so re-running `install.sh` is idempotent).
`org.gnome.desktop.screensaver lock-enabled` is left untouched, so locking
manually with `Super+L` still works; the daemon does not show the saver while
`org.gnome.ScreenSaver.GetActive` is true.

## Uninstall

```bash
./uninstall.sh
```

Stops, disables, and removes the user unit. A failed `systemctl --user
daemon-reload` is ignored so the delay restore still runs. It removes
`~/.local/bin/term-saver` only if it is a symlink pointing at this repo, then
restores `org.gnome.desktop.session idle-delay` from the saved `uint32 N` value
in `~/.config/term-saver/install-state` when it is a valid `uint32` in
0..4294967295, or `uint32 300` otherwise. The state file is deleted only after
`gsettings set` succeeds; if the restore fails, the state file is kept and the
script reports the error and exits 1 so re-running it can retry.

## Configuration

Optional. Copy `config.example.toml` to `~/.config/term-saver/config.toml`, or
set `TERM_SAVER_CONFIG=/path/to/config.toml`. The file is parsed with
`tomllib`; unknown keys are logged and ignored.

| Key | Default | Meaning |
| --- | --- | --- |
| `idle_seconds` | `150` | Seconds of inactivity before the saver appears (1 to 604800) |
| `frame_rate` | `30` | Animation frame rate, 1-240 |
| `font_family` | `"Iosevka SS15"` | Terminal font family |
| `font_size` | `18` | Terminal font size |
| `dim` | `0.2` | Opacity of the black overlay above the terminal (0.0-1.0) |
| `pixel_shift` | `true` | Slowly move the terminal inside the monitor; `false` means monitor-sized terminal at offset (0,0) |
| `pixel_shift_seconds` | `60` | Seconds between pixel shifts (0.05 to 604800) |
| `pixel_shift_margin` | `8` | Extra terminal pixels beyond each monitor edge, 0-4096 (shift within ±(margin-2) px; values ≤2 disable shifting and act as 0) |
| `animation` | `"random"` | `"random"` rotates animations; any other name pins that one |
| `animations` | `[]` | Allowlist of animations for random rotation (empty = all) |
| `exclude_animations` | `[]` | Animations excluded from random rotation |
| `animation_seconds` | `45` | Seconds before switching to another random animation (0.05 to 604800; random mode only) |

All numeric values must be finite (`nan`/`inf` are rejected) and
`pixel_shift_margin` must be an integer from 0 to 4096. Invalid configuration
is reported with a `term-saver: error: ...` message and exit status 2; the
systemd unit uses `RestartPreventExitStatus=2` so a bad config does not loop.
The daemon also exits 2 (no restart loop) when its runtime directory or
`daemon.lock` is unusable; a lock already held by another daemon exits 0.

Environment overrides:

- `TERM_SAVER_CONFIG`: alternate config file path
- `TERM_SAVER_IDLE_SECONDS`: overrides `idle_seconds` (handy for testing)

## CLI

```text
term-saver [daemon]              # default: run the idle-monitoring daemon
term-saver show [OPTIONS]        # force the UI now, in the foreground
term-saver --list-animations     # print animation names and descriptions
term-saver --help
term-saver --version
```

`show` options:

- `--animation NAME` run this animation (`random` or a name from
  `--list-animations`); overrides the config
- `--frame-rate N` animation frame rate (1-240)
- `--duration SECONDS` exit after this long (0.05-1000000; testing aid)

A hidden `_animate` mode is the worker VTE runs inside the terminal. On normal
runs it prints nothing except ANSI escape sequences; invalid arguments to this
internal command are reported by argparse on the pty, while driver/diagnostic
errors go to `$XDG_RUNTIME_DIR/term-saver/animate.log`.

## Behavior

- **Idle detection:** `daemon` (no GTK imports) polls
  `org.gnome.Mutter.IdleMonitor.GetIdletime` every 0.5 s over D-Bus. Once idle
  reaches `idle_seconds`, it checks `org.gnome.ScreenSaver.GetActive`; if the
  session is not locked it launches `show`. If idle drops below 1000 ms while the
  UI is running (any input), the daemon terminates it (SIGTERM, SIGKILL after
  about 2 s), and re-arms. If the UI exits, it is reaped and re-armed with a
  cooldown/backoff so crashes cannot cause a respawn loop.
- **UI lifecycle:** `show` takes an exclusive `flock` on
  `$XDG_RUNTIME_DIR/term-saver/ui.lock` (falling back to
  `/run/user/<uid>/term-saver`, then `~/.cache/term-saver`), so only one UI runs
  at a time; when the lock is busy it exits 0 immediately. The lock file is
  opened with `O_NOFOLLOW`, checked to be a regular file owned by the user, and
  any unusable path makes `show` exit 1 with an error. It opens one undecorated
  fullscreen window per Gdk monitor and starts the `_animate` child in a VTE
  terminal on each. The daemon is also single-instance through
  `daemon.lock` in the same runtime directory (a second daemon logs the fact
  and exits 0).
- **Dismissal:** any key press or mouse button click on a window dismisses
  immediately (event controllers in the capture phase). Pointer motion is not
  instantaneous: the UI polls Mutter idle time every 0.2 s and dismisses when
  the sampled idle drops by more than 500 ms from a previous sample above
  1000 ms (so within a poll tick, typically ~0.2-0.4 s after motion). Standalone
  `show` uses the same poll, so it may not dismiss on motion until it has
  observed more than 1000 ms of idle since starting. SIGTERM/SIGINT/SIGHUP
  close the windows, terminate the animate children, and quit; the signal
  source stays installed so repeated SIGTERMs from the daemon do not interrupt
  cleanup.
- **No locking:** the saver never locks the session. `Super+L` is handled by
  GNOME as usual, and the daemon stays idle while `ScreenSaver.GetActive` is
  true.
- **Service environment:** the daemon builds the child environment at launch.
  If `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, or `DBUS_SESSION_BUS_ADDRESS` are
  missing it fills them from `systemctl --user show-environment`, then falls
  back to `/run/user/<uid>`, the user bus socket, and the Wayland socket in the
  runtime directory.

## Animation engine

`_animate` runs directly inside the VTE pty:

- Queries the terminal size with `ioctl(TIOCGWINSZ)` on stdout and handles
  `SIGWINCH`/periodic size checks by re-initialising the current animation.
- Keeps the normal screen on pure black: clears once at start, disables
  autowrap (`CSI ?7l`) and hides the cursor (`CSI ?25l`), and restores both
  (`CSI ?7h`, `CSI ?25h`, `SGR 0`) on exit. It never prints newlines, so the
  terminal never scrolls.
- Each animation exposes `name`, `description`, `init(cols, rows, rng)`,
  `step(dt)`, and `render() -> Grid`. A `Grid` stores one glyph plus a 24-bit
  foreground colour per cell on a pure black background.
- The renderer diffs every frame against the previous grid, emits absolute
  cursor addressing per run of changed cells, and sets `SGR 38;2;r;g;b` only
  when colours change. Blank cells are emitted as plain spaces with the default
  background, so static areas cost nothing.
- The frame loop is paced with `time.monotonic()` at `frame_rate` (default 30
  fps) and feeds real elapsed time to each animation. Per-frame delta time is
  clamped (0.15 s in the driver, 0.08-0.12 s in a few animations), so motion
  speed is consistent at normal frame rates while very low frame rates (below
  about 10 fps) slow time-based motion; `frame_rate >= 10` is recommended.
  Missed frames are dropped rather than burst.
- Random mode picks an animation, then every `animation_seconds` clears the
  screen and switches to another allowed animation, never the same one twice in
  a row. A pinned animation runs until dismissal.
- All pty output goes through a non-blocking, stop-aware writer. Signal
  handlers only set a stop flag, so SIGTERM/SIGINT/SIGHUP aborts within about
  50 ms even when the pty buffer is full and nobody drains it; the restore
  sequence is a single best-effort non-blocking write (or a bounded 100 ms
  attempt on normal exit) and never blocks. A closed pty (`EIO`/`EPIPE`) exits
  quietly. Errors are never printed into the animated terminal.

## OLED burn-in protection

- **Pure black:** the window, VTE background, and cursor are `#000000`, and
  every animation draws on that black background. Background fills are used
  only for seamless solid shapes: the `snake` body/head (a few dozen cells) and
  the `sort` / `sort-race` bar bodies (dense while a sort is running, always
  moving); everything else is foreground glyphs on pure black. The panel's
  unlit pixels are truly off.
- **Dim overlay:** a non-interactive `Gtk.DrawingArea` above the terminal
  paints black at `dim` alpha (default 0.2), lowering overall light output.
- **Pixel shift:** `pixel_shift_margin` is 0-4096 (default 8). When shifting is
  enabled (`pixel_shift = true` and margin > 2), the VTE is sized to monitor +
  2×`pixel_shift_margin` inside a `Gtk.Fixed` and moved to
  `-margin + dx, -margin + dy`, where `dx`/`dy` are re-randomized in
  ±(margin-2) px every `pixel_shift_seconds`. The terminal is larger than the
  window, so edges stay covered and the pty size never changes. When
  `pixel_shift = false` or the margin is ≤ 2, the margin is treated as 0: the
  terminal is exactly monitor-sized, placed at offset (0,0), and no offsets are
  randomized.
- **Always moving:** every animation is continuously in motion, with no static
  bright regions, and rotation replaces the whole scene every 45 seconds by
  default.

## Logs and troubleshooting

- Daemon and UI log timestamped lines to stderr (the user journal):
  `journalctl --user -u term-saver -f`.
- Runtime files live in `$XDG_RUNTIME_DIR/term-saver/` (mode 0700; fallback
  `/run/user/<uid>/term-saver`, then `~/.cache/term-saver`): `ui.lock`,
  `daemon.lock`, and the `_animate` diagnostic log `animate.log` (opened with
  `O_NOFOLLOW|O_NONBLOCK`, regular file owned by the user, forced 0600,
  `flock`-serialised rotation at 256 KiB).
- Quick try-outs:

```bash
term-saver show --duration 6
term-saver show --animation snake --duration 10
term-saver show --animation sort --duration 10
term-saver show --animation sort-race --duration 10
TERM_SAVER_IDLE_SECONDS=5 term-saver daemon
```
