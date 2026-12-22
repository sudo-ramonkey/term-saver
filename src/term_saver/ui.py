"""GTK4 + VTE screensaver UI for term-saver."""

from __future__ import annotations

import math
import os
import random
import signal
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Vte", "3.91")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Vte  # noqa: E402

try:
    from gi.repository import GLibUnix

    def _signal_add(signum: int, handler) -> int:
        return GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, handler)

except (ImportError, ValueError):  # pragma: no cover - older PyGObject

    def _signal_add(signum: int, handler) -> int:
        return GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, handler)


from . import APP_ID, log  # noqa: E402
from .animations import REGISTRY, resolve_pool  # noqa: E402
from .config import Config  # noqa: E402
from .runtime import open_lock, runtime_dir  # noqa: E402
from .wsl import is_wsl  # noqa: E402

BIN_PATH = Path(__file__).resolve().parent.parent.parent / "bin" / "term-saver"

UI_IDLE_POLL_MS = 200
UI_IDLE_DROP_MS = 500
UI_PREVIOUS_IDLE_MIN_MS = 1000
UI_BUS_RETRY_SECONDS = 5.0
UI_DBUS_TIMEOUT_MS = 1000
CHILD_KILL_GRACE_SECONDS = 1.5

IDLE_DEST = "org.gnome.Mutter.IdleMonitor"
IDLE_PATH = "/org/gnome/Mutter/IdleMonitor/Core"
IDLE_IFACE = "org.gnome.Mutter.IdleMonitor"


def _release_lock(fd: int | None) -> None:
    if fd is not None and fd >= 0:
        try:
            os.close(fd)
        except OSError:
            pass


def _make_blank_cursor():
    """A 1x1 transparent cursor so the mouse pointer is invisible over the saver."""
    try:
        texture = Gdk.MemoryTexture.new(
            1, 1, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(b"\x00\x00\x00\x00"), 4
        )
        cursor = Gdk.Cursor.new_from_texture(texture, 0, 0, None)
        if cursor is not None:
            return cursor
    except Exception as exc:  # noqa: BLE001 - fall back to a named cursor
        log(f"blank cursor texture failed: {exc}")
    try:
        return Gdk.Cursor.new_from_name("none", None)
    except Exception as exc:  # noqa: BLE001
        log(f"no blank cursor available: {exc}")
        return None


def _process_alive(pid: int) -> bool:
    """True while pid exists and is not a zombie (reaping it if it is our child)."""
    try:
        wpid, _status = os.waitpid(pid, os.WNOHANG)
        return wpid == 0
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
        state = stat.rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except (OSError, IndexError):
        return False


class SaverWindow:
    def __init__(self, ui: "SaverUI", app: Gtk.Application, monitor: Gdk.Monitor, index: int) -> None:
        self.ui = ui
        self.index = index
        self.pid: int | None = None
        self.spawned = False
        self._pty_closed = False

        geom = monitor.get_geometry()
        self.geom = (geom.width, geom.height)
        self.label = f"monitor{index}({geom.width}x{geom.height}+{geom.x}+{geom.y})"
        log(f"{self.label}: creating fullscreen window")

        cfg = ui.config
        self.dim_alpha = float(cfg.dim)
        raw_margin = int(cfg.pixel_shift_margin)
        self.shift_enabled = bool(cfg.pixel_shift) and raw_margin > 2
        if self.shift_enabled:
            self.margin = raw_margin
            self.shift_hi = max(0, self.margin - 2)
            self.dx = random.randint(-self.shift_hi, self.shift_hi)
            self.dy = random.randint(-self.shift_hi, self.shift_hi)
        else:
            # No oversize and no offset when shifting is disabled.
            self.margin = 0
            self.shift_hi = 0
            self.dx = 0
            self.dy = 0

        window = Gtk.Window(application=app, title="term-saver")
        self.window = window
        window.set_decorated(False)
        window.add_css_class("term-saver")
        window.set_default_size(geom.width, geom.height)
        window.fullscreen_on_monitor(monitor)

        overlay = Gtk.Overlay()
        self.overlay = overlay

        fixed = Gtk.Fixed()
        self.fixed = fixed
        fixed.set_hexpand(True)
        fixed.set_vexpand(True)

        vte = Vte.Terminal()
        self.vte = vte
        vte.set_size_request(geom.width + 2 * self.margin, geom.height + 2 * self.margin)
        vte.set_color_background(Gdk.RGBA(0.0, 0.0, 0.0, 1.0))
        vte.set_color_cursor(Gdk.RGBA(0.0, 0.0, 0.0, 1.0))
        vte.set_cursor_blink_mode(Vte.CursorBlinkMode.OFF)
        vte.set_scrollback_lines(0)
        vte.set_scroll_on_output(False)
        vte.set_scroll_on_keystroke(False)
        vte.set_rewrap_on_resize(False)
        vte.set_input_enabled(False)
        vte.set_clear_background(True)
        vte.set_font(Pango.FontDescription.from_string(f"{cfg.font_family} {cfg.font_size}"))
        fixed.put(vte, -self.margin + self.dx, -self.margin + self.dy)
        overlay.set_child(fixed)

        self.dim_area = None
        if self.dim_alpha > 0.0:
            dim_area = Gtk.DrawingArea()
            self.dim_area = dim_area
            dim_area.set_draw_func(self._draw_dim, None)
            dim_area.set_can_target(False)
            dim_area.set_hexpand(True)
            dim_area.set_vexpand(True)
            dim_area.set_halign(Gtk.Align.FILL)
            dim_area.set_valign(Gtk.Align.FILL)
            dim_area.set_size_request(geom.width, geom.height)
            overlay.add_overlay(dim_area)

        window.set_child(overlay)

        cursor = ui.cursor
        if cursor is not None:
            window.set_cursor(cursor)
            vte.set_cursor(cursor)
            if self.dim_area is not None:
                self.dim_area.set_cursor(cursor)

        window.connect("notify::is-active", self._on_active_changed)
        window.connect("notify::fullscreened", self._on_fullscreen_changed)
        window.connect("map", self._on_map)
        window.connect("close-request", self._on_close_request)

        key_controller = Gtk.EventControllerKey()
        key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_controller.connect("key-pressed", self._on_key_pressed)
        window.add_controller(key_controller)
        self._key_controller = key_controller

        click_controller = Gtk.GestureClick()
        click_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click_controller.set_button(0)  # any mouse button
        click_controller.connect("pressed", self._on_click_pressed)
        window.add_controller(click_controller)
        self._click_controller = click_controller

        self._mapped_at = 0.0
        self._last_motion: tuple[float, float] | None = None
        self._motion_controller = None
        if ui.use_motion_dismiss:
            motion_controller = Gtk.EventControllerMotion()
            motion_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            motion_controller.connect("motion", self._on_motion)
            window.add_controller(motion_controller)
            self._motion_controller = motion_controller

        vte.connect("child-exited", self._on_child_exited)

    # ------------------------------------------------------------------ drawing
    def _draw_dim(self, _area, cr, _width: int, _height: int, _data=None) -> None:
        cr.set_source_rgba(0.0, 0.0, 0.0, self.dim_alpha)
        cr.paint()

    # ------------------------------------------------------------------ lifecycle
    def present(self) -> None:
        self.window.present()

    def _on_map(self, _widget) -> None:
        if self.ui.exiting or self.spawned:
            return
        self._mapped_at = time.monotonic()
        self._last_motion = None
        log(f"{self.label}: mapped; waiting for allocation before spawning animate child")
        GLib.timeout_add(30, self._try_spawn)

    def _try_spawn(self) -> bool:
        if self.ui.exiting or self.spawned:
            return False
        if not self.window.get_mapped() or self.window.get_width() <= 1 or self.vte.get_column_count() <= 0:
            return True
        self.spawned = True
        log(
            f"{self.label}: allocated (window {self.window.get_width()}x{self.window.get_height()}, "
            f"pty {self.vte.get_column_count()}x{self.vte.get_row_count()}, "
            f"vte {self.vte.get_width()}x{self.vte.get_height()}): spawning animate child"
        )
        self.spawn_animate()
        return False

    def spawn_animate(self) -> None:
        argv = self.ui.animate_argv()
        envv = [f"{key}={value}" for key, value in os.environ.items()]
        try:
            self.vte.spawn_async(
                pty_flags=Vte.PtyFlags.DEFAULT,
                working_directory=None,
                argv=argv,
                envv=envv,
                spawn_flags=GLib.SpawnFlags.DEFAULT,
                child_setup=None,
                timeout=-1,
                cancellable=None,
                callback=self._on_spawn,
                user_data=None,
            )
        except (GLib.Error, TypeError) as exc:
            log(f"{self.label}: spawn_async failed: {exc}")
            self.ui.dismiss(f"spawn failed: {exc}", code=1)

    def _on_spawn(self, _terminal, pid: int, error, _user_data) -> None:
        if error is not None:
            log(f"{self.label}: failed to spawn animate child: {error.message}")
            if not self.ui.exiting:
                self.ui.dismiss(f"spawn failed: {error.message}", code=1)
            return
        if self.ui.exiting:
            if pid > 0:
                self.ui.animate_pids.add(pid)
                try:
                    os.kill(pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            return
        self.pid = pid
        self.ui.animate_pids.add(pid)
        log(f"{self.label}: animate child pid {pid} (pty {self.vte.get_column_count()}x{self.vte.get_row_count()})")

    def _on_child_exited(self, _terminal, status: int) -> None:
        pid = self.pid
        if pid is not None:
            self.ui.animate_pids.discard(pid)
        self.pid = None
        try:
            exitcode = os.waitstatus_to_exitcode(status)
        except ValueError:
            exitcode = -1
        if self.ui.exiting:
            log(f"{self.label}: animate child exited during shutdown (raw status {status}, exit code {exitcode})")
            return
        log(f"{self.label}: animate child exited unexpectedly (raw status {status}, exit code {exitcode})")
        self.ui.dismiss(f"animate child exited (exit code {exitcode})", code=0 if exitcode == 0 else 1)

    def _on_close_request(self, _window) -> bool:
        if self.ui.exiting:
            return False
        self.ui.dismiss("window close requested")
        return True

    def _on_active_changed(self, window: Gtk.Window, _pspec) -> None:
        log(f"{self.label}: is-active -> {window.get_property('is-active')}")

    def _on_fullscreen_changed(self, window: Gtk.Window, _pspec) -> None:
        log(f"{self.label}: fullscreened -> {window.get_property('fullscreened')}")

    # ------------------------------------------------------------------ input
    def _on_key_pressed(self, _controller, keyval: int, _keycode: int, _state) -> bool:
        name = Gdk.keyval_name(keyval) or str(keyval)
        self.ui.dismiss(f"key pressed ({name})")
        return True

    def _on_click_pressed(self, gesture: Gtk.GestureClick, _n_press: int, _x: float, _y: float) -> None:
        self.ui.dismiss(f"mouse button {gesture.get_current_button()} pressed")

    def _on_motion(self, _controller, x: float, y: float) -> None:
        if self.ui.exiting:
            return
        now = time.monotonic()
        if self._mapped_at == 0.0 or now - self._mapped_at < 0.35:
            self._last_motion = (x, y)
            return
        if self._last_motion is None:
            self._last_motion = (x, y)
            return
        dx = x - self._last_motion[0]
        dy = y - self._last_motion[1]
        if dx * dx + dy * dy > 16.0:
            self.ui.dismiss("pointer motion")

    def detach_pty(self) -> None:
        """Close the pty master early so the child sees EIO/SIGHUP immediately.

        Note: Vte.Terminal.set_pty(None) crashes this VTE/PyGObject build, so we
        only close the pty object (verified safe) and do it at most once.
        """
        if self._pty_closed:
            return
        self._pty_closed = True
        pty = None
        try:
            pty = self.vte.get_pty()
        except Exception as exc:  # noqa: BLE001
            log(f"{self.label}: get_pty failed: {exc}")
        if pty is not None:
            try:
                pty.close()
            except Exception as exc:  # noqa: BLE001
                log(f"{self.label}: pty close failed: {exc}")

    # ------------------------------------------------------------------ pixel shift
    def shift(self) -> None:
        if not self.shift_enabled:
            return
        old = (self.dx, self.dy)
        dx, dy = old
        for _ in range(8):
            dx = random.randint(-self.shift_hi, self.shift_hi)
            dy = random.randint(-self.shift_hi, self.shift_hi)
            if (dx, dy) != old:
                break
        self.dx, self.dy = dx, dy
        self.fixed.move(self.vte, -self.margin + dx, -self.margin + dy)
        log(f"{self.label}: pixel shift dx={dx:+d} dy={dy:+d} (vte at {self.offset()})")

    def offset(self) -> str:
        x = self.margin * -1 + self.dx
        y = self.margin * -1 + self.dy
        if x == 0 and y == 0:
            return "0,0"
        return f"{x:+d},{y:+d}"

    def log_state(self) -> None:
        log(
            f"{self.label}: window {self.window.get_width()}x{self.window.get_height()} "
            f"is-active={self.window.get_property('is-active')} fullscreen={self.window.is_fullscreen()} "
            f"vte {self.vte.get_width()}x{self.vte.get_height()} pty {self.vte.get_column_count()}x{self.vte.get_row_count()} "
            f"offset ({self.offset()})"
        )


class SaverUI:
    def __init__(
        self,
        config: Config,
        *,
        frame_rate: int,
        animation: str,
        animations: list[str],
        exclude_animations: list[str],
        animation_seconds: float,
        duration: float | None,
    ) -> None:
        self.config = config
        self.frame_rate = frame_rate
        self.animation = animation
        self.animations = animations
        self.exclude_animations = exclude_animations
        self.animation_seconds = animation_seconds
        self.duration = duration

        self.app: Gtk.Application | None = None
        self.windows: list[SaverWindow] = []
        self.animate_pids: set[int] = set()
        self.cursor = None
        self.exiting = False
        self.exit_code = 0
        self.dismiss_reason: str | None = None

        self.idle_timer_id: int | None = None
        self.duration_timer_id: int | None = None
        self.shift_timer_id: int | None = None
        self.map_log_timer_id: int | None = None

        self._ui_bus = None
        self._ui_idle_inflight = False
        self._ui_bus_retry_at = 0.0
        self._ui_bus_error_log = 0.0
        self._prev_ui_idle_ms: int | None = None
        self.use_motion_dismiss = is_wsl()

    # ------------------------------------------------------------------ entry
    def animate_argv(self) -> list[str]:
        return [
            sys.executable or "/usr/bin/python3",
            str(BIN_PATH),
            "_animate",
            "--animation",
            self.animation,
            "--animations",
            ",".join(self.animations),
            "--exclude-animations",
            ",".join(self.exclude_animations),
            "--animation-seconds",
            f"{self.animation_seconds:g}",
            "--frame-rate",
            str(self.frame_rate),
        ]

    def run(self) -> int:
        self.app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.app.connect("activate", self._on_activate)
        app = self.app

        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            _signal_add(signum, lambda signum=signum: self._on_signal(signum))

        log(
            f"starting UI: animation={self.animation} frame_rate={self.frame_rate} "
            f"animations={self.animations} exclude_animations={self.exclude_animations} "
            f"animation_seconds={self.animation_seconds:g} font={self.config.font_family!r} {self.config.font_size} "
            f"dim={self.config.dim} pixel_shift={self.config.pixel_shift} "
            f"margin={self.config.pixel_shift_margin} duration={self.duration if self.duration is not None else '<until input>'}"
        )
        app.run([sys.argv[0]])
        return self.exit_code

    # ------------------------------------------------------------------ app activation
    def _install_css(self, display: Gdk.Display) -> None:
        provider = Gtk.CssProvider()
        # Remove VTE's default 1px padding so the terminal's content area is
        # exactly the size we request (monitor size when pixel shift is off).
        css = "window.term-saver { background-color: #000000; } vte-terminal { padding: 0; }"
        try:
            if hasattr(provider, "load_from_string"):
                provider.load_from_string(css)
            else:
                provider.load_from_data(css.encode(), -1)
        except GLib.Error as exc:
            log(f"CSS provider failed: {exc.message}")
            return
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _on_activate(self, app: Gtk.Application) -> None:
        if self.exiting:
            return
        display = Gdk.Display.get_default()
        if display is None:
            log("no GDK display available")
            self.exit_code = 1
            app.quit()
            return
        self._install_css(display)
        self.cursor = _make_blank_cursor()

        monitors = display.get_monitors()
        count = monitors.get_n_items() if monitors is not None else 0
        log(f"display={type(display).__name__} monitors={count}")
        if count == 0:
            log("no monitors found")
            self.exit_code = 1
            app.quit()
            return

        for index in range(count):
            monitor = monitors.get_item(index)
            self.windows.append(SaverWindow(self, app, monitor, index))
        for saver_window in self.windows:
            saver_window.present()

        if self.duration is not None:
            self.duration_timer_id = GLib.timeout_add(
                max(1, int(self.duration * 1000)), self._on_duration_timeout
            )
        if self.config.pixel_shift:
            if self.config.pixel_shift_margin > 2:
                self.shift_timer_id = GLib.timeout_add(
                    max(1, int(self.config.pixel_shift_seconds * 1000)), self._on_shift_timeout
                )
                for saver_window in self.windows:
                    log(
                        f"{saver_window.label}: initial pixel shift dx={saver_window.dx:+d} "
                        f"dy={saver_window.dy:+d} (vte at {saver_window.offset()})"
                    )
            else:
                log("pixel_shift is enabled but pixel_shift_margin <= 2; pixel shift disabled (offset (0,0), monitor-sized terminal)")
        else:
            log("pixel_shift is disabled; terminal fills the monitor at offset (0,0)")
        self.map_log_timer_id = GLib.timeout_add(1000, self._on_map_log_timeout)
        if not self.use_motion_dismiss:
            self.idle_timer_id = GLib.timeout_add(UI_IDLE_POLL_MS, self._on_ui_idle_tick)

    # ------------------------------------------------------------------ UI timers
    def _on_duration_timeout(self) -> bool:
        self.duration_timer_id = None
        self.dismiss(f"duration {self.duration:g} s elapsed")
        return False

    def _on_shift_timeout(self) -> bool:
        if self.exiting:
            self.shift_timer_id = None
            return False
        for saver_window in self.windows:
            saver_window.shift()
        return True

    def _on_map_log_timeout(self) -> bool:
        self.map_log_timer_id = None
        for saver_window in self.windows:
            saver_window.log_state()
        return False

    def _cancel_timer(self, attr: str) -> None:
        timer_id = getattr(self, attr)
        if timer_id is not None:
            setattr(self, attr, None)
            GLib.source_remove(timer_id)

    # ------------------------------------------------------------------ Mutter idle poll
    def _ui_log_bus_error(self, message: str) -> None:
        now = time.monotonic()
        if now - self._ui_bus_error_log >= 30.0:
            log(message)
            self._ui_bus_error_log = now

    def _on_ui_idle_tick(self) -> bool:
        if self.exiting:
            self.idle_timer_id = None
            return False
        now = time.monotonic()
        if self._ui_bus is None:
            if now < self._ui_bus_retry_at:
                return True
            try:
                self._ui_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except GLib.Error as exc:
                self._ui_bus_retry_at = now + UI_BUS_RETRY_SECONDS
                self._ui_log_bus_error(f"cannot connect to session bus: {exc.message}")
                return True
        if not self._ui_idle_inflight:
            self._ui_idle_inflight = True
            try:
                self._ui_bus.call(
                    IDLE_DEST,
                    IDLE_PATH,
                    IDLE_IFACE,
                    "GetIdletime",
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    UI_DBUS_TIMEOUT_MS,
                    None,
                    self._on_ui_idle_reply,
                    None,
                )
            except GLib.Error as exc:
                self._ui_idle_inflight = False
                self._ui_log_bus_error(f"IdleMonitor.GetIdletime call failed: {exc.message}")
        return True

    def _on_ui_idle_reply(self, conn, res, _user_data) -> None:
        self._ui_idle_inflight = False
        if self.exiting:
            return
        try:
            reply = conn.call_finish(res)
            (idle_ms,) = reply.unpack()
            idle_ms = int(idle_ms)
        except (GLib.Error, TypeError, ValueError) as exc:
            message = exc.message if isinstance(exc, GLib.Error) else str(exc)
            self._ui_log_bus_error(f"IdleMonitor.GetIdletime failed: {message}")
            return
        previous = self._prev_ui_idle_ms
        self._prev_ui_idle_ms = idle_ms
        if previous is not None and previous > UI_PREVIOUS_IDLE_MIN_MS and idle_ms < previous - UI_IDLE_DROP_MS:
            self.dismiss(f"input detected (idle {previous} ms -> {idle_ms} ms)")

    # ------------------------------------------------------------------ dismissal
    def _signal_children(self, signum: int) -> None:
        for pid in list(self.animate_pids):
            try:
                os.kill(pid, signum)
            except (ProcessLookupError, PermissionError):
                pass

    def dismiss(self, reason: str, code: int = 0) -> None:
        if self.exiting:
            return
        self.exiting = True
        self.dismiss_reason = reason
        self.exit_code = code
        log(f"dismissing: {reason}")
        for attr in ("idle_timer_id", "duration_timer_id", "shift_timer_id", "map_log_timer_id"):
            self._cancel_timer(attr)
        self._signal_children(signal.SIGTERM)
        for saver_window in list(self.windows):
            saver_window.detach_pty()
        for saver_window in list(self.windows):
            saver_window.window.close()
        if self.app is not None:
            self.app.quit()

    def _on_signal(self, signum: int) -> bool:
        if self.exiting:
            # Keep the GLib source installed (G_SOURCE_CONTINUE) so a repeated
            # SIGTERM from the daemon cannot restore the default disposition and
            # kill us mid-cleanup.
            return True
        try:
            name = signal.Signals(signum).name
        except ValueError:
            name = str(signum)
        log(f"received {name}")
        self.dismiss(f"signal {name}")
        return True

    def final_cleanup(self) -> None:
        """Make sure no animate processes survive the UI process."""
        self.exiting = True
        for saver_window in self.windows:
            saver_window.detach_pty()
        pids = set(self.animate_pids)
        for saver_window in self.windows:
            if saver_window.pid is not None:
                pids.add(saver_window.pid)
        if pids:
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            deadline = time.monotonic() + CHILD_KILL_GRACE_SECONDS
            remaining = set(pids)
            while remaining and time.monotonic() < deadline:
                remaining = {pid for pid in remaining if _process_alive(pid)}
                if remaining:
                    time.sleep(0.05)
            for pid in remaining:
                log(f"animate child pid {pid} still alive after SIGTERM; sending SIGKILL")
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            for pid in pids:
                try:
                    os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pass
        log(f"UI finished: reason={self.dismiss_reason or 'unknown'} exit_code={self.exit_code}")


def run(
    config: Config,
    *,
    animation: str | None = None,
    frame_rate: int | None = None,
    duration: float | None = None,
) -> int:
    """Run the foreground UI. Returns the process exit code."""
    base = runtime_dir()
    if base is None:
        log("error: cannot create a private runtime directory (checked XDG_RUNTIME_DIR, /run/user, ~/.cache)")
        return 1
    try:
        lock_fd, lock_state = open_lock(base / "ui.lock")
    except RuntimeError as exc:
        log(f"error: {exc}")
        return 1
    if lock_state == "busy":
        log("another UI instance already holds the lock; exiting 0")
        return 0

    try:
        chosen_frame_rate = int(config.frame_rate if frame_rate is None else frame_rate)
        if not (1 <= chosen_frame_rate <= 240):
            log(f"frame_rate must be between 1 and 240 (got {chosen_frame_rate}); using {config.frame_rate}")
            chosen_frame_rate = int(config.frame_rate)
        chosen_animation = (config.animation if animation is None else animation).strip() or "random"
        if chosen_animation != "random" and chosen_animation not in REGISTRY:
            log(f"unknown animation {chosen_animation!r}; available: {', '.join(['random', *REGISTRY])}")
            return 2
        if chosen_animation == "random" and not resolve_pool(config.animations, config.exclude_animations):
            log("no animations remain after applying animations/exclude_animations")
            return 2
        if duration is not None:
            duration = float(duration)
            if not math.isfinite(duration) or not (0.05 <= duration <= 1_000_000.0):
                log(f"error: duration must be a finite number between 0.05 and 1000000 seconds (got {duration})")
                return 2

        ui = SaverUI(
            config,
            frame_rate=chosen_frame_rate,
            animation=chosen_animation,
            animations=list(config.animations),
            exclude_animations=list(config.exclude_animations),
            animation_seconds=float(config.animation_seconds),
            duration=duration,
        )
        try:
            return ui.run()
        finally:
            ui.final_cleanup()
    finally:
        _release_lock(lock_fd)
