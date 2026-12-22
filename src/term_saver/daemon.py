"""Idle-monitoring daemon for term-saver. Deliberately GTK-less."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("GLib", "2.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

try:
    from gi.repository import GLibUnix

    def _signal_add(signum: int, handler) -> int:
        return GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, handler)

except (ImportError, ValueError):  # pragma: no cover - older PyGObject

    def _signal_add(signum: int, handler) -> int:
        return GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, handler)


from . import log  # noqa: E402
from .runtime import open_lock, runtime_dir  # noqa: E402

IDLE_POLL_MS = 500
INPUT_IDLE_MS = 1000
DBUS_TIMEOUT_MS = 1500
KILL_GRACE_SECONDS = 2.0
MIN_LAUNCH_INTERVAL_SECONDS = 0.5

IDLE_DEST = "org.gnome.Mutter.IdleMonitor"
IDLE_PATH = "/org/gnome/Mutter/IdleMonitor/Core"
IDLE_IFACE = "org.gnome.Mutter.IdleMonitor"
SCREENSAVER_DEST = "org.gnome.ScreenSaver"
SCREENSAVER_PATH = "/org/gnome/ScreenSaver"
SCREENSAVER_IFACE = "org.gnome.ScreenSaver"

BIN_PATH = Path(__file__).resolve().parent.parent.parent / "bin" / "term-saver"


def _systemd_user_environment() -> dict[str, str]:
    """Ask the user manager for its environment (used when the daemon started before the session)."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return {}
    try:
        result = subprocess.run(
            [systemctl, "--user", "show-environment"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as exc:
        log(f"could not query systemctl --user show-environment: {exc}")
        return {}
    if result.returncode != 0:
        log(f"systemctl --user show-environment failed with status {result.returncode}")
        return {}
    env: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, sep, value = line.partition("=")
        if sep and key:
            env[key] = value
    return env


class Daemon:
    def __init__(self, config) -> None:
        self.config = config
        self.threshold_ms = int(round(config.idle_seconds * 1000))
        self.loop = GLib.MainLoop()
        self.bus = None
        self.idle_inflight = False
        self.active_inflight = False
        self.child: subprocess.Popen | None = None
        self.child_started = 0.0
        self.kill_timer_id: int | None = None
        self.idle_timer_id: int | None = None
        self.last_idle_ms: int | None = None
        self.cooldown_until = 0.0
        self.short_runs = 0
        self.last_active_check = 0.0
        self.last_locked_log = 0.0
        self.last_bus_error_log = 0.0
        self.idle_state_logged: str | None = None
        self.stopping = False

    # ------------------------------------------------------------------ lifecycle
    def run(self) -> int:
        base = runtime_dir()
        if base is None:
            log("error: cannot create a private runtime directory (checked XDG_RUNTIME_DIR, /run/user, ~/.cache)")
            return 2
        try:
            lock_fd, lock_state = open_lock(base / "daemon.lock")
        except RuntimeError as exc:
            log(f"error: {exc}")
            return 2
        if lock_state == "busy":
            log("another daemon instance already holds the lock; exiting 0")
            return 0
        try:
            for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                _signal_add(signum, lambda signum=signum: self._on_signal(signum))
            log(
                f"daemon starting: idle threshold {self.threshold_ms} ms "
                f"({self.config.idle_seconds:g} s), pid {os.getpid()}"
            )
            self.idle_timer_id = GLib.timeout_add(IDLE_POLL_MS, self._poll_tick)
            self._ensure_bus()
            self._request_idle()
            self.loop.run()
            log("daemon stopped")
            return 0
        finally:
            if lock_fd is not None:
                try:
                    os.close(lock_fd)
                except OSError:
                    pass

    # ------------------------------------------------------------------ dbus
    def _ensure_bus(self) -> bool:
        if self.bus is not None:
            return True
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            self._log_bus_error_throttled(f"cannot connect to session bus: {exc.message}")
            return False
        return True

    def _log_bus_error_throttled(self, message: str) -> None:
        now = time.monotonic()
        if now - self.last_bus_error_log >= 30.0:
            log(message)
            self.last_bus_error_log = now

    def _request_idle(self) -> None:
        if self.stopping or self.idle_inflight or not self._ensure_bus():
            return
        self.idle_inflight = True
        try:
            self.bus.call(
                IDLE_DEST,
                IDLE_PATH,
                IDLE_IFACE,
                "GetIdletime",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                DBUS_TIMEOUT_MS,
                None,
                self._on_idle_reply,
                None,
            )
        except GLib.Error as exc:
            self.idle_inflight = False
            self._log_bus_error_throttled(f"IdleMonitor.GetIdletime call failed: {exc.message}")

    def _on_idle_reply(self, conn, res, _user_data) -> None:
        self.idle_inflight = False
        if self.stopping:
            return
        try:
            reply = conn.call_finish(res)
            (idle_ms,) = reply.unpack()
            self.last_idle_ms = int(idle_ms)
        except (GLib.Error, TypeError, ValueError) as exc:
            message = exc.message if isinstance(exc, GLib.Error) else str(exc)
            self._log_bus_error_throttled(f"IdleMonitor.GetIdletime failed: {message}")
            return

        self._check_child_input()
        self._evaluate()

    def _evaluate(self) -> None:
        if self.stopping or self.child is not None or self.last_idle_ms is None:
            return
        if self.last_idle_ms < self.threshold_ms:
            if self.idle_state_logged == "showing":
                log(f"idle reset to {self.last_idle_ms} ms; waiting for {self.threshold_ms} ms of inactivity")
            self.idle_state_logged = None
            return
        now = time.monotonic()
        if now < self.cooldown_until or self.active_inflight:
            return
        if now - self.last_active_check < MIN_LAUNCH_INTERVAL_SECONDS:
            return
        self.active_inflight = True
        self.last_active_check = now

        if self.idle_state_logged is None:
            self.idle_state_logged = "idle"
            log(f"idle {self.last_idle_ms} ms >= {self.threshold_ms} ms; checking ScreenSaver lock state")
        if not self._ensure_bus():
            self.active_inflight = False
            return
        try:
            self.bus.call(
                SCREENSAVER_DEST,
                SCREENSAVER_PATH,
                SCREENSAVER_IFACE,
                "GetActive",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                DBUS_TIMEOUT_MS,
                None,
                self._on_active_reply,
                None,
            )
        except GLib.Error as exc:
            self.active_inflight = False
            self._log_bus_error_throttled(
                f"ScreenSaver.GetActive call failed: {exc.message}; assuming unlocked"
            )
            self._launch_ui()

    def _on_active_reply(self, conn, res, _user_data) -> None:
        self.active_inflight = False
        if self.stopping:
            return
        try:
            reply = conn.call_finish(res)
            (active,) = reply.unpack()
        except (GLib.Error, TypeError, ValueError) as exc:
            message = exc.message if isinstance(exc, GLib.Error) else str(exc)
            self._log_bus_error_throttled(
                f"ScreenSaver.GetActive failed: {message}; assuming unlocked"
            )
            active = False
        if active:
            now = time.monotonic()
            if now - self.last_locked_log >= 60.0:
                log("session is locked (ScreenSaver active); not showing screensaver")
                self.last_locked_log = now
            self.idle_state_logged = "locked"
            return
        if (
            self.child is None
            and self.last_idle_ms is not None
            and self.last_idle_ms >= self.threshold_ms
            and time.monotonic() >= self.cooldown_until
        ):
            self._launch_ui()

    # ------------------------------------------------------------------ timer
    def _poll_tick(self) -> bool:
        if self.stopping:
            return False
        self._reap_child()
        self._evaluate()
        self._request_idle()
        return True

    # ------------------------------------------------------------------ UI child
    def _build_ui_env(self) -> dict[str, str]:
        env = os.environ.copy()
        needed = ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
        if any(not env.get(key) for key in needed):
            for key, value in _systemd_user_environment().items():
                if not env.get(key):
                    env[key] = value

        if not env.get("XDG_RUNTIME_DIR"):
            runtime = f"/run/user/{os.getuid()}"
            if os.path.isdir(runtime):
                env["XDG_RUNTIME_DIR"] = runtime

        runtime = env.get("XDG_RUNTIME_DIR", "")
        if not env.get("DBUS_SESSION_BUS_ADDRESS") and runtime:
            bus_path = os.path.join(runtime, "bus")
            if os.path.exists(bus_path):
                env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus_path}"

        if not env.get("WAYLAND_DISPLAY") and runtime:
            try:
                entries = sorted(os.listdir(runtime))
            except OSError:
                entries = []
            for name in entries:
                if name.startswith("wayland-") and not name.endswith(".lock"):
                    if os.path.exists(os.path.join(runtime, name)):
                        env["WAYLAND_DISPLAY"] = name
                        break

        if not env.get("WAYLAND_DISPLAY") and not env.get("DISPLAY"):
            log("warning: session has neither WAYLAND_DISPLAY nor DISPLAY; UI launch will likely fail")
        return env

    def _launch_ui(self) -> None:
        if self.stopping or self.child is not None:
            return
        now = time.monotonic()
        env = self._build_ui_env()
        cmd = [sys.executable or "/usr/bin/python3", str(BIN_PATH), "show"]
        try:
            self.child = subprocess.Popen(
                cmd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=None,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            log(f"failed to launch UI: {exc}")
            self._apply_backoff(now, failed=True)
            return
        self.child_started = now
        self.idle_state_logged = "showing"
        log(
            f"launched UI pid {self.child.pid} (idle {self.last_idle_ms} ms); "
            f"WAYLAND_DISPLAY={env.get('WAYLAND_DISPLAY', '<unset>')!r} "
            f"DISPLAY={env.get('DISPLAY', '<unset>')!r} "
            f"GDK_BACKEND={env.get('GDK_BACKEND', '<unset>')!r} "
            f"XDG_RUNTIME_DIR={env.get('XDG_RUNTIME_DIR', '<unset>')!r} "
            f"DBUS_SESSION_BUS_ADDRESS={'set' if env.get('DBUS_SESSION_BUS_ADDRESS') else '<unset>'}"
        )

    def _apply_backoff(self, now: float, *, failed: bool) -> None:
        # Cap the counter and the exponent: the delay saturates well before
        # 2**5, and capping short_runs prevents 2**n overflow in long failure streaks.
        self.short_runs = min(self.short_runs + 1, 16)
        delay = min(60.0, 3.0 * (2 ** min(self.short_runs - 1, 5)))
        self.cooldown_until = now + delay
        kind = "failed to launch" if failed else "exited immediately"
        log(f"UI {kind}; backing off {delay:.0f} s before the next attempt")

    def _check_child_input(self) -> None:
        if self.child is None or self.last_idle_ms is None:
            return
        if self.last_idle_ms < INPUT_IDLE_MS:
            self._terminate_child(f"input detected (idle {self.last_idle_ms} ms < {INPUT_IDLE_MS} ms)")

    def _reap_child(self) -> None:
        child = self.child
        if child is None:
            return
        rc = child.poll()
        if rc is None:
            return
        now = time.monotonic()
        runtime = now - self.child_started
        self.child = None
        if self.kill_timer_id is not None:
            GLib.source_remove(self.kill_timer_id)
            self.kill_timer_id = None
        log(f"UI pid {child.pid} exited with status {rc} after {runtime:.2f} s")
        self.idle_state_logged = None
        if rc == 0 and runtime >= 2.0:
            self.short_runs = 0
            self.cooldown_until = now + 1.0
        elif runtime < 2.0:
            self._apply_backoff(now, failed=rc != 0)
        else:
            self.cooldown_until = now + 5.0

    def _terminate_child(self, reason: str) -> None:
        if self.kill_timer_id is not None:
            # A termination is already in flight; only signal the UI once.
            return
        child = self.child
        if child is None:
            return
        if child.poll() is not None:
            self._reap_child()
            return
        log(f"terminating UI pid {child.pid}: {reason}")
        try:
            os.kill(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        self.kill_timer_id = GLib.timeout_add(int(KILL_GRACE_SECONDS * 1000), self._force_kill)

    def _force_kill(self) -> bool:
        self.kill_timer_id = None
        child = self.child
        if child is not None and child.poll() is None:
            log(f"UI pid {child.pid} still running after {KILL_GRACE_SECONDS:g} s; sending SIGKILL")
            try:
                os.kill(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
            self._reap_child()
        return False

    # ------------------------------------------------------------------ shutdown
    def _on_signal(self, signum: int) -> bool:
        if self.stopping:
            return True
        try:
            name = signal.Signals(signum).name
        except ValueError:
            name = str(signum)
        log(f"received {name}; shutting down")
        self.stopping = True
        if self.idle_timer_id is not None:
            GLib.source_remove(self.idle_timer_id)
            self.idle_timer_id = None
        if self.kill_timer_id is not None:
            GLib.source_remove(self.kill_timer_id)
            self.kill_timer_id = None
        child = self.child
        if child is not None:
            rc = child.poll()
            if rc is None:
                try:
                    os.kill(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    rc = child.wait(timeout=KILL_GRACE_SECONDS)
                except subprocess.TimeoutExpired:
                    log(f"UI pid {child.pid} ignored SIGTERM; sending SIGKILL")
                    try:
                        os.kill(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        rc = child.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        rc = None
            log(f"stopped UI pid {child.pid} (status {rc})")
            self.child = None
        self.loop.quit()
        return True


def run_daemon(config) -> int:
    return Daemon(config).run()
