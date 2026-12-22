"""WSL support: Windows idle monitoring, lock detection, and launcher backends.

Pure Python standard library only (zero PyGObject/GTK imports).
"""

from __future__ import annotations

import errno
import fcntl
import glob
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import PACKAGE_SRC, log, with_package_pythonpath
from .config import Config
from .runtime import open_lock, runtime_dir

IDLE_POLL_MS = 500
INPUT_IDLE_MS = 1000
KILL_GRACE_SECONDS = 2.0
WT_LAUNCH_TIMEOUT_SECONDS = 8.0
MIN_LAUNCH_INTERVAL_SECONDS = 0.5
VALID_BACKENDS = ("auto", "wt", "wslg", "terminal")

# Uses GetLastInputInfo with unsigned 32-bit wraparound handling and checks for
# LogonUI.exe instead of OpenInputDesktop (which can return access denied from
# background WSL systemd units and falsely look like a locked session).
_POWERSHELL_IDLE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @"
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

public static class TermSaverIdle {
    [StructLayout(LayoutKind.Sequential)]
    struct LASTINPUTINFO {
        public uint cbSize;
        public uint dwTime;
    }

    [DllImport("user32.dll")]
    static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);

    public static uint GetIdleMs() {
        LASTINPUTINFO lii = new LASTINPUTINFO();
        lii.cbSize = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO));
        if (!GetLastInputInfo(ref lii)) {
            return 0;
        }
        return unchecked((uint)Environment.TickCount - lii.dwTime);
    }

    public static int IsLocked() {
        return Process.GetProcessesByName("LogonUI").Length > 0 ? 1 : 0;
    }
}
"@
[Console]::Out.WriteLine("READY")
[Console]::Out.Flush()
while ($true) {
    $idle = [TermSaverIdle]::GetIdleMs()
    $locked = [TermSaverIdle]::IsLocked()
    [Console]::Out.WriteLine("$idle $locked")
    [Console]::Out.Flush()
    Start-Sleep -Milliseconds 500
}
"""


class WslInteropError(RuntimeError):
    """Raised when WSL cannot execute Windows .exe binaries (e.g. ENOEXEC)."""


def is_wsl() -> bool:
    """Return True when running inside Windows Subsystem for Linux."""
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    for proc_file in ("/proc/sys/kernel/osrelease", "/proc/version"):
        try:
            text = Path(proc_file).read_text(encoding="ascii", errors="ignore").lower()
        except OSError:
            continue
        if "microsoft" in text or "wsl" in text:
            return True
    return False


def check_wsl_interop() -> tuple[bool, str]:
    """Check whether WSL Windows-interop (.exe execution) appears enabled."""
    wsl_conf = Path("/etc/wsl.conf")
    try:
        conf_text = wsl_conf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        conf_text = ""
    if conf_text:
        section = ""
        for raw_line in conf_text.splitlines():
            line = raw_line.split("#", 1)[0].split(";", 1)[0].strip()
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
                continue
            if section == "interop" and "=" in line:
                key, _, value = line.partition("=")
                if key.strip().lower() == "enabled" and value.strip().lower() in ("false", "0", "no"):
                    return False, "/etc/wsl.conf has [interop] enabled=false"

    binfmt_status = Path("/proc/sys/fs/binfmt_misc/status")
    if binfmt_status.exists():
        try:
            status = binfmt_status.read_text(encoding="ascii", errors="ignore").strip().lower()
        except OSError:
            status = ""
        if status and status != "enabled":
            return False, "/proc/sys/fs/binfmt_misc/status is disabled"
        entries = sorted(glob.glob("/proc/sys/fs/binfmt_misc/WSLInterop*"))
        if not entries:
            return False, "WSLInterop is not registered in /proc/sys/fs/binfmt_misc"
        any_enabled = False
        for entry in entries:
            try:
                content = Path(entry).read_text(encoding="ascii", errors="ignore").lstrip().lower()
            except OSError:
                continue
            if content.startswith("enabled"):
                any_enabled = True
                break
        if not any_enabled:
            return False, "WSLInterop is disabled in /proc/sys/fs/binfmt_misc"

    return True, ""


def format_interop_help(reason: str, exe_path: str | None = None) -> str:
    """Format an actionable error message when Windows .exe execution fails."""
    target = f" ({exe_path})" if exe_path else ""
    return (
        f"WSL interop unavailable{target}: {reason}. "
        "To re-enable Windows .exe execution: run 'wsl --shutdown' in Windows PowerShell and reopen WSL, "
        "or register binfmt_misc with "
        "\"sudo sh -c 'echo :WSLInterop:M::MZ::/init:PF > /proc/sys/fs/binfmt_misc/register'\" "
        "(or \"echo 1 > /proc/sys/fs/binfmt_misc/WSLInterop\" if disabled), "
        "and confirm /etc/wsl.conf does not set [interop] enabled=false. "
        "Standalone mode still works without interop: term-saver show --terminal"
    )


def _interop_socket_live(path: str) -> bool:
    if not path or not os.path.exists(path):
        return False
    base = os.path.basename(path)
    if base.endswith("_interop"):
        prefix = base[:-8]
        if prefix.isdigit() and not os.path.exists(f"/proc/{prefix}"):
            return False
    return True


def ensure_wsl_interop_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Ensure WSL_INTEROP points to a live /run/WSL/*_interop socket if available."""
    out = os.environ.copy() if env is None else env
    current = out.get("WSL_INTEROP", "")
    if _interop_socket_live(current):
        return out
    try:
        candidates = sorted(
            glob.glob("/run/WSL/*_interop"),
            key=lambda p: os.path.getmtime(p),
            reverse=True,
        )
    except OSError:
        candidates = []
    for candidate in candidates:
        if _interop_socket_live(candidate):
            out["WSL_INTEROP"] = candidate
            break
    return out


def _ensure_wslg_env(env: dict[str, str]) -> dict[str, str]:
    """Populate Wayland/X11 variables from /mnt/wslg when launched outside a shell."""
    wslg_runtime = "/mnt/wslg/runtime-dir"
    if not env.get("XDG_RUNTIME_DIR") and os.path.isdir(wslg_runtime):
        env["XDG_RUNTIME_DIR"] = wslg_runtime
    runtime = env.get("XDG_RUNTIME_DIR", "")
    if not env.get("WAYLAND_DISPLAY"):
        for directory in (runtime, wslg_runtime):
            if directory and os.path.exists(os.path.join(directory, "wayland-0")):
                env["WAYLAND_DISPLAY"] = "wayland-0"
                break
    if not env.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
        env["DISPLAY"] = ":0"
    return env


def _is_executable(path: str) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _windows_local_appdata() -> str | None:
    cmd_exe = shutil.which("cmd.exe")
    if not cmd_exe:
        for path in sorted(glob.glob("/mnt/[a-z]/Windows/System32/cmd.exe")):
            if _is_executable(path):
                cmd_exe = path
                break
    if not cmd_exe:
        return None
    env = ensure_wsl_interop_env()
    try:
        result = subprocess.run(
            [cmd_exe, "/c", "echo", "%LOCALAPPDATA%"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    win_path = result.stdout.strip()
    if not win_path or win_path == "%LOCALAPPDATA%":
        return None
    wslpath = shutil.which("wslpath")
    if not wslpath:
        return None
    try:
        converted = subprocess.run(
            [wslpath, "-u", win_path],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if converted.returncode != 0:
        return None
    return converted.stdout.strip() or None


def find_windows_exe(name: str) -> str | None:
    """Locate a Windows executable from WSL via PATH or standard /mnt/<drive> paths."""
    found = shutil.which(name)
    if found and _is_executable(found):
        return found

    lower = name.lower()
    if lower == "powershell.exe":
        patterns = [
            "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
            "/mnt/[a-z]/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
        ]
    elif lower == "wsl.exe":
        patterns = [
            "/mnt/c/Windows/System32/wsl.exe",
            "/mnt/[a-z]/Windows/System32/wsl.exe",
        ]
    elif lower == "wt.exe":
        local_appdata = _windows_local_appdata()
        if local_appdata:
            candidate = os.path.join(local_appdata, "Microsoft", "WindowsApps", "wt.exe")
            if _is_executable(candidate):
                return candidate
        patterns = [
            "/mnt/c/Users/*/AppData/Local/Microsoft/WindowsApps/wt.exe",
            "/mnt/[a-z]/Users/*/AppData/Local/Microsoft/WindowsApps/wt.exe",
        ]
    else:
        return None

    for pattern in patterns:
        if "*" in pattern or "[" in pattern:
            matches = sorted(glob.glob(pattern))
        else:
            matches = [pattern]
        for match in matches:
            if _is_executable(match):
                return match
    return None


def _has_wslg_display() -> bool:
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return True
    return os.path.exists("/mnt/wslg/runtime-dir/wayland-0") or os.path.exists("/tmp/.X11-unix/X0")


def _can_import_gtk_vte() -> bool:
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        gi.require_version("Vte", "3.91")
        from gi.repository import Gdk, Gtk, Vte  # noqa: F401

        return True
    except (ImportError, ValueError):
        return False


def resolve_wsl_backend(requested: str, *, interactive: bool) -> str:
    """Resolve a WSL backend name ('auto', 'wt', 'wslg', or 'terminal')."""
    choice = (requested or "auto").strip().lower()
    if choice not in VALID_BACKENDS:
        raise ValueError(f"invalid WSL backend {requested!r} (choose from: {', '.join(VALID_BACKENDS)})")
    if choice != "auto":
        return choice
    interop_ok, _ = check_wsl_interop()
    if interop_ok and find_windows_exe("wt.exe") and find_windows_exe("wsl.exe"):
        return "wt"
    if _has_wslg_display() and _can_import_gtk_vte():
        return "wslg"
    if interactive and sys.stdout.isatty():
        return "terminal"
    raise RuntimeError(
        "no non-interactive WSL display backend found: install Windows Terminal (wt.exe) "
        "or GTK4/VTE with WSLg, or run 'term-saver show --terminal' inside a terminal"
    )


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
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


def read_locked_pid(lock_path: Path) -> int | None:
    """Return the PID holding lock_path if it is actively locked and alive, else None."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(lock_path, flags)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                try:
                    raw = os.read(fd, 64).decode("ascii", errors="ignore").strip()
                except OSError:
                    return None
                if not raw:
                    return None
                try:
                    pid = int(raw.splitlines()[0].strip())
                except ValueError:
                    return None
                return pid if _pid_alive(pid) else None
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def build_wt_command(
    src_dir: Path = PACKAGE_SRC,
    *,
    animation: str | None = None,
    frame_rate: int | None = None,
    duration: float | None = None,
    wt_exe: str | None = None,
    wsl_exe: str | None = None,
    distro: str | None = None,
) -> list[str]:
    """Build the Windows Terminal command line launching term-saver fullscreen."""
    wt = wt_exe or find_windows_exe("wt.exe")
    wsl = wsl_exe or find_windows_exe("wsl.exe")
    if not wt:
        raise FileNotFoundError("Windows Terminal (wt.exe) not found")
    if not wsl:
        raise FileNotFoundError("wsl.exe not found")

    # wt.exe runs as a Windows process and cannot resolve Linux /mnt/... paths.
    wsl_arg = wsl_exe if (wsl_exe and not wsl_exe.startswith("/")) else "wsl.exe"
    cmd = [wt, "--window", "new", "--fullscreen", "--", wsl_arg]
    target_distro = distro if distro is not None else os.environ.get("WSL_DISTRO_NAME", "")
    if target_distro:
        cmd.extend(["-d", target_distro])
    cmd.extend(
        [
            "--",
            "env",
            f"PYTHONPATH={src_dir}",
            sys.executable or "/usr/bin/python3",
            "-m",
            "term_saver",
            "show",
            "--terminal",
        ]
    )
    if animation is not None:
        cmd.extend(["--animation", animation])
    if frame_rate is not None:
        cmd.extend(["--frame-rate", str(frame_rate)])
    if duration is not None:
        cmd.extend(["--duration", f"{duration:g}"])
    return cmd


class WindowsIdleMonitor:
    """Persistent PowerShell helper reporting Windows idle milliseconds and lock state."""

    def __init__(self, powershell_exe: str | None = None) -> None:
        self.powershell_exe = powershell_exe
        self.proc: subprocess.Popen | None = None
        self._buf = b""
        self._next_start_at = 0.0
        self._failures = 0
        self._last_error_log = 0.0

    def _log_error(self, message: str) -> None:
        now = time.monotonic()
        if now - self._last_error_log >= 30.0:
            log(message)
            self._last_error_log = now

    def _ensure_started(self) -> bool:
        if self.proc is not None and self.proc.poll() is None:
            return True
        if self.proc is not None:
            self.close()
        now = time.monotonic()
        if now < self._next_start_at:
            return False
        ps = self.powershell_exe or find_windows_exe("powershell.exe")
        if not ps:
            self._log_error("powershell.exe not found; cannot monitor Windows idle time")
            self._schedule_restart(now)
            return False
        env = ensure_wsl_interop_env()
        try:
            self.proc = subprocess.Popen(
                [
                    ps,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    _POWERSHELL_IDLE_SCRIPT,
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                close_fds=True,
            )
            self._buf = b""
            if self.proc.stdout is not None:
                os.set_blocking(self.proc.stdout.fileno(), False)
            if self.proc.stderr is not None:
                os.set_blocking(self.proc.stderr.fileno(), False)
            log(f"started Windows idle monitor (pid {self.proc.pid})")
            return True
        except OSError as exc:
            self.proc = None
            if exc.errno == errno.ENOEXEC:
                _, reason = check_wsl_interop()
                raise WslInteropError(format_interop_help(reason or str(exc), ps)) from exc
            self._log_error(f"failed to start powershell.exe idle monitor: {exc}")
            self._schedule_restart(now)
            return False

    def _schedule_restart(self, now: float) -> None:
        self._failures = min(self._failures + 1, 16)
        delay = min(60.0, 3.0 * (2 ** min(self._failures - 1, 5)))
        self._next_start_at = now + delay

    def _drain_stderr(self) -> str:
        proc = self.proc
        if proc is None or proc.stderr is None:
            return ""
        try:
            data = os.read(proc.stderr.fileno(), 4096)
        except OSError:
            return ""
        return data.decode("utf-8", errors="replace").strip()

    def poll_line(self, timeout: float = 0.5) -> tuple[int, bool] | None:
        """Read the latest '<idle_ms> <locked>' sample from PowerShell, or None."""
        if not self._ensure_started():
            if timeout > 0:
                time.sleep(min(timeout, 0.2))
            return None
        proc = self.proc
        assert proc is not None
        stdout = proc.stdout
        if stdout is None:
            self.close()
            self._schedule_restart(time.monotonic())
            return None
        fd = stdout.fileno()
        try:
            readable, _, _ = select.select([fd], [], [], max(0.0, timeout))
        except (OSError, ValueError):
            self.close()
            self._schedule_restart(time.monotonic())
            return None
        if not readable:
            if proc.poll() is not None:
                err = self._drain_stderr()
                self._log_error(
                    f"Windows idle monitor exited with status {proc.returncode}"
                    + (f": {err}" if err else "")
                )
                self.close()
                self._schedule_restart(time.monotonic())
            return None

        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            return None
        except OSError:
            chunk = b""

        if not chunk:
            err = self._drain_stderr()
            self._log_error(
                f"Windows idle monitor stream closed (rc={proc.poll()})"
                + (f": {err}" if err else "")
            )
            self.close()
            self._schedule_restart(time.monotonic())
            return None

        self._buf += chunk
        latest: tuple[int, bool] | None = None
        while b"\n" in self._buf:
            raw_line, self._buf = self._buf.split(b"\n", 1)
            line = raw_line.decode("ascii", errors="ignore").strip()
            if not line or line == "READY":
                continue
            parts = line.split()
            if len(parts) != 2:
                continue
            try:
                idle_ms = int(parts[0])
                locked = parts[1] == "1"
            except ValueError:
                continue
            latest = (idle_ms, locked)
            self._failures = 0
        return latest

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        self._buf = b""
        if proc is None:
            return
        if proc.poll() is None:
            try:
                os.kill(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=KILL_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                try:
                    os.kill(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def run_wsl_show(
    config: Config,
    *,
    backend: str | None = None,
    animation: str | None = None,
    frame_rate: int | None = None,
    duration: float | None = None,
) -> int:
    """Run the screensaver UI on WSL using the configured or requested backend."""
    requested = backend or config.wsl_backend
    try:
        chosen = resolve_wsl_backend(requested, interactive=True)
    except (ValueError, RuntimeError) as exc:
        log(f"error: {exc}")
        return 2

    if chosen == "terminal":
        from . import terminal_ui

        return terminal_ui.run(
            config,
            animation=animation,
            frame_rate=frame_rate,
            duration=duration,
        )

    if chosen == "wslg":
        _ensure_wslg_env(os.environ)
        try:
            from . import ui
        except (ImportError, ValueError) as exc:
            log(f"error: WSLg backend requires PyGObject with GTK4 and VTE ({exc}); use --terminal instead")
            return 2
        return ui.run(
            config,
            animation=animation,
            frame_rate=frame_rate,
            duration=duration,
        )

    # chosen == "wt"
    try:
        cmd = build_wt_command(
            animation=animation,
            frame_rate=frame_rate,
            duration=duration,
        )
    except FileNotFoundError as exc:
        log(f"error: {exc}; run 'term-saver show --terminal' to use the current terminal instead")
        return 2
    env = ensure_wsl_interop_env()
    try:
        result = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, check=False)
    except OSError as exc:
        if exc.errno == errno.ENOEXEC:
            if requested.strip().lower() == "auto" and sys.stdout.isatty():
                log(f"warning: cannot launch wt.exe ({exc}); falling back to current terminal")
                from . import terminal_ui

                return terminal_ui.run(
                    config,
                    animation=animation,
                    frame_rate=frame_rate,
                    duration=duration,
                )
            _, reason = check_wsl_interop()
            log(f"error: {format_interop_help(reason or str(exc), cmd[0])}")
            return 2
        log(f"error: failed to launch Windows Terminal: {exc}")
        return 1
    return result.returncode


class WslDaemon:
    """Idle-monitoring daemon for WSL using Windows GetLastInputInfo."""

    def __init__(self, config: Config, *, monitor: WindowsIdleMonitor | None = None) -> None:
        self.config = config
        self.threshold_ms = int(round(config.idle_seconds * 1000))
        self.monitor = monitor or WindowsIdleMonitor()
        self.stopping = False
        self.backend: str | None = None
        self.lock_path: Path | None = None

        # Child state for wslg backend
        self.child: subprocess.Popen | None = None
        self.child_started = 0.0

        # UI tracking for wt backend (runs inside a new Windows Terminal window)
        self.wt_launching = False
        self.wt_launch_started = 0.0
        self.ui_pid: int | None = None
        self.ui_started = 0.0
        self.kill_deadline: float | None = None

        self.cooldown_until = 0.0
        self.short_runs = 0
        self.last_locked_log = 0.0
        self.idle_state_logged: str | None = None

    def _ui_active(self) -> bool:
        return self.child is not None or self.wt_launching or self.ui_pid is not None

    def _install_signal_handlers(self) -> None:
        def on_signal(signum, _frame):
            if not self.stopping:
                try:
                    name = signal.Signals(signum).name
                except ValueError:
                    name = str(signum)
                log(f"received {name}; shutting down")
                self.stopping = True

        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, on_signal)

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

        self.lock_path = base / "ui.lock"
        interop_ok, interop_reason = check_wsl_interop()
        if not interop_ok:
            log(f"error: {format_interop_help(interop_reason)}")
            if lock_fd is not None:
                os.close(lock_fd)
            return 2
        try:
            self.backend = resolve_wsl_backend(self.config.wsl_backend, interactive=False)
        except (ValueError, RuntimeError) as exc:
            log(f"error: {exc}")
            if lock_fd is not None:
                os.close(lock_fd)
            return 2
        if self.backend == "terminal":
            log("error: wsl_backend='terminal' cannot be used by the background daemon; use 'auto', 'wt', or 'wslg'")
            if lock_fd is not None:
                os.close(lock_fd)
            return 2

        try:
            self._install_signal_handlers()
            log(
                f"WSL daemon starting: backend={self.backend} idle threshold {self.threshold_ms} ms "
                f"({self.config.idle_seconds:g} s), pid {os.getpid()}"
            )
            while not self.stopping:
                try:
                    sample = self.monitor.poll_line(timeout=IDLE_POLL_MS / 1000.0)
                except WslInteropError as exc:
                    log(f"error: {exc}")
                    return 2
                now = time.monotonic()
                self._update_active_ui(now)
                if sample is not None:
                    idle_ms, locked = sample
                    self._process_sample(idle_ms, locked, now)
            log("WSL daemon stopped")
            return 0
        finally:
            self._stop_active_ui_sync()
            self.monitor.close()
            if lock_fd is not None:
                try:
                    os.close(lock_fd)
                except OSError:
                    pass

    def _apply_backoff(self, now: float, *, failed: bool) -> None:
        self.short_runs = min(self.short_runs + 1, 16)
        delay = min(60.0, 3.0 * (2 ** min(self.short_runs - 1, 5)))
        self.cooldown_until = now + delay
        kind = "failed to launch" if failed else "exited immediately"
        log(f"UI {kind}; backing off {delay:.0f} s before the next attempt")

    def _update_active_ui(self, now: float) -> None:
        # Handle WSLg direct child process
        if self.child is not None:
            rc = self.child.poll()
            if rc is not None:
                runtime = now - self.child_started
                pid = self.child.pid
                self.child = None
                self.kill_deadline = None
                self.idle_state_logged = None
                log(f"UI pid {pid} exited with status {rc} after {runtime:.2f} s")
                if rc == 0 and runtime >= 2.0:
                    self.short_runs = 0
                    self.cooldown_until = now + 1.0
                elif runtime < 2.0:
                    self._apply_backoff(now, failed=rc != 0)
                else:
                    self.cooldown_until = now + 5.0
                return
            if self.kill_deadline is not None and now >= self.kill_deadline:
                self._force_kill_pid(self.child.pid)
                self.kill_deadline = None
                try:
                    self.child.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
                self.child = None
                self.idle_state_logged = None
                self.cooldown_until = now + 1.0
            return

        # Handle Windows Terminal launch / ui.lock tracking
        if self.wt_launching:
            pid = read_locked_pid(self.lock_path) if self.lock_path is not None else None
            if pid is not None:
                self.wt_launching = False
                self.ui_pid = pid
                self.ui_started = now
                log(f"Windows Terminal UI attached (pid {pid})")
            elif now - self.wt_launch_started >= WT_LAUNCH_TIMEOUT_SECONDS:
                log("timed out waiting for Windows Terminal UI lock")
                self.wt_launching = False
                self.idle_state_logged = None
                self._apply_backoff(now, failed=True)
            return

        if self.ui_pid is not None:
            if not _pid_alive(self.ui_pid):
                runtime = now - self.ui_started
                pid = self.ui_pid
                self.ui_pid = None
                self.kill_deadline = None
                self.idle_state_logged = None
                log(f"UI pid {pid} exited after {runtime:.2f} s")
                if runtime >= 2.0:
                    self.short_runs = 0
                    self.cooldown_until = now + 1.0
                else:
                    self._apply_backoff(now, failed=False)
                return
            if self.kill_deadline is not None and now >= self.kill_deadline:
                self._force_kill_pid(self.ui_pid)
                self.kill_deadline = None
                self.ui_pid = None
                self.idle_state_logged = None
                self.cooldown_until = now + 1.0

    def _process_sample(self, idle_ms: int, locked: bool, now: float) -> None:
        if self._ui_active():
            if idle_ms < INPUT_IDLE_MS:
                self._terminate_ui(f"input detected (idle {idle_ms} ms < {INPUT_IDLE_MS} ms)", now)
            return

        if locked:
            if now - self.last_locked_log >= 60.0:
                log("Windows session is locked (LogonUI active); not showing screensaver")
                self.last_locked_log = now
            self.idle_state_logged = "locked"
            return

        if idle_ms < self.threshold_ms:
            if self.idle_state_logged == "showing":
                log(f"idle reset to {idle_ms} ms; waiting for {self.threshold_ms} ms of inactivity")
            self.idle_state_logged = None
            return

        if now < self.cooldown_until:
            return
        if self.idle_state_logged is None:
            self.idle_state_logged = "idle"
            log(f"idle {idle_ms} ms >= {self.threshold_ms} ms; launching screensaver ({self.backend})")
        self._launch_ui(now)

    def _launch_ui(self, now: float) -> None:
        if self.stopping or self._ui_active():
            return
        if self.backend == "wt":
            try:
                cmd = build_wt_command()
            except FileNotFoundError as exc:
                log(f"failed to build Windows Terminal command: {exc}")
                self._apply_backoff(now, failed=True)
                return
            env = ensure_wsl_interop_env()
            try:
                subprocess.Popen(
                    cmd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
            except OSError as exc:
                log(f"failed to launch Windows Terminal: {exc}")
                self._apply_backoff(now, failed=True)
                return
            self.wt_launching = True
            self.wt_launch_started = now
            self.idle_state_logged = "showing"
            log(f"launched Windows Terminal screensaver (waiting up to {WT_LAUNCH_TIMEOUT_SECONDS:g} s for ui.lock)")
            return

        # WSLg direct launch
        env = with_package_pythonpath(_ensure_wslg_env(os.environ.copy()))
        cmd = [sys.executable or "/usr/bin/python3", "-m", "term_saver", "show", "--backend", "wslg"]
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
            log(f"failed to launch WSLg UI: {exc}")
            self._apply_backoff(now, failed=True)
            return
        self.child_started = now
        self.idle_state_logged = "showing"
        log(f"launched WSLg UI pid {self.child.pid}")

    def _terminate_ui(self, reason: str, now: float) -> None:
        if self.kill_deadline is not None:
            return
        target_pid: int | None = None
        if self.child is not None:
            target_pid = self.child.pid
        elif self.ui_pid is not None:
            target_pid = self.ui_pid
        elif self.wt_launching:
            pid = read_locked_pid(self.lock_path) if self.lock_path is not None else None
            self.wt_launching = False
            if pid is not None:
                self.ui_pid = pid
                self.ui_started = now
                target_pid = pid
            else:
                log(f"cancelling pending Windows Terminal launch: {reason}")
                self.idle_state_logged = None
                self.cooldown_until = now + MIN_LAUNCH_INTERVAL_SECONDS
                return
        if target_pid is None:
            return
        log(f"terminating UI pid {target_pid}: {reason}")
        try:
            os.kill(target_pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        self.kill_deadline = now + KILL_GRACE_SECONDS

    def _force_kill_pid(self, pid: int) -> None:
        log(f"UI pid {pid} still running after {KILL_GRACE_SECONDS:g} s; sending SIGKILL")
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _stop_active_ui_sync(self) -> None:
        if self.child is not None:
            if self.child.poll() is None:
                try:
                    os.kill(self.child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    self.child.wait(timeout=KILL_GRACE_SECONDS)
                except subprocess.TimeoutExpired:
                    self._force_kill_pid(self.child.pid)
                    try:
                        self.child.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        pass
            self.child = None
        if self.ui_pid is not None and _pid_alive(self.ui_pid):
            try:
                os.kill(self.ui_pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            deadline = time.monotonic() + KILL_GRACE_SECONDS
            while time.monotonic() < deadline and _pid_alive(self.ui_pid):
                time.sleep(0.05)
            if _pid_alive(self.ui_pid):
                self._force_kill_pid(self.ui_pid)
        self.ui_pid = None
        self.wt_launching = False


def run_wsl_daemon(config: Config) -> int:
    return WslDaemon(config).run()
