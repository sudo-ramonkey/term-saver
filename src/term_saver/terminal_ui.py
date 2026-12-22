"""Standalone terminal screensaver UI (pure Python stdlib, no GTK/VTE)."""

from __future__ import annotations

import errno
import math
import os
import random
import select
import signal
import sys
import termios
import time

from . import log
from .animate import AnsiRenderer, PtyWriter, _pick_next, terminal_size
from .animations import REGISTRY, Animation, create, resolve_pool
from .config import Config
from .runtime import open_lock, runtime_dir

TERM_START_SEQUENCE = b"\x1b[?1049h\x1b]11;#000000\x07\x1b[0m\x1b[?25l\x1b[?7l\x1b[2J\x1b[H"
TERM_RESTORE_SEQUENCE = b"\x1b]111\x07\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"
POLL_SLICE_SECONDS = 0.05
RESTORE_BUDGET_SECONDS = 0.1


def _release_lock(fd: int | None) -> None:
    if fd is not None and fd >= 0:
        try:
            os.close(fd)
        except OSError:
            pass


def _drain_stdin(fd: int) -> None:
    """Consume any queued keypress bytes (e.g. escape sequences) so they do not leak."""
    for _ in range(16):
        try:
            readable, _, _ = select.select([fd], [], [], 0.01)
        except (OSError, ValueError):
            return
        if not readable:
            return
        try:
            chunk = os.read(fd, 1024)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return
            return
        if not chunk:
            return


def _poll_keypress(fd: int, timeout: float) -> bool:
    """Wait up to timeout seconds for input on stdin; return True if a byte arrived."""
    try:
        readable, _, _ = select.select([fd], [], [], max(0.0, timeout))
    except InterruptedError:
        return False
    except (OSError, ValueError):
        return False
    if not readable:
        return False
    try:
        data = os.read(fd, 1024)
    except BlockingIOError:
        return False
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR):
            return False
        return False
    if not data:
        # EOF on stdin: avoid spinning tightly if stdin was closed.
        return False
    _drain_stdin(fd)
    return True


def _enter_raw_input(fd: int) -> list | None:
    """Disable canonical mode and echo while preserving signal keys (ISIG)."""
    try:
        old_attrs = termios.tcgetattr(fd)
    except (termios.error, OSError):
        return None
    new_attrs = termios.tcgetattr(fd)
    new_attrs[3] &= ~(termios.ICANON | termios.ECHO)
    new_attrs[6][termios.VMIN] = 0
    new_attrs[6][termios.VTIME] = 0
    try:
        termios.tcsetattr(fd, termios.TCSADRAIN, new_attrs)
    except (termios.error, OSError):
        return None
    return old_attrs


def _restore_input(fd: int, old_attrs: list | None) -> None:
    if old_attrs is None:
        return
    try:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
    except (termios.error, OSError):
        pass


def run(
    config: Config,
    *,
    animation: str | None = None,
    frame_rate: int | None = None,
    duration: float | None = None,
    hold_lock: bool = True,
) -> int:
    """Run the screensaver directly inside the current terminal."""
    lock_fd: int | None = None
    if hold_lock:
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
        pool: list[str] = []
        fixed: str | None = None if chosen_animation == "random" else chosen_animation
        if fixed is None:
            pool = resolve_pool(list(config.animations), list(config.exclude_animations))
            if not pool:
                log("no animations remain after applying animations/exclude_animations")
                return 2
        if duration is not None:
            duration = float(duration)
            if not math.isfinite(duration) or not (0.05 <= duration <= 1_000_000.0):
                log(f"error: duration must be a finite number between 0.05 and 1000000 seconds (got {duration})")
                return 2

        return _run_loop(
            fixed=fixed,
            pool=pool,
            animation_seconds=float(config.animation_seconds),
            frame_rate=chosen_frame_rate,
            dim=float(config.dim),
            duration=duration,
        )
    finally:
        _release_lock(lock_fd)


def _run_loop(
    *,
    fixed: str | None,
    pool: list[str],
    animation_seconds: float,
    frame_rate: int,
    dim: float,
    duration: float | None,
) -> int:
    frame_period = 1.0 / max(1, min(240, frame_rate))
    state = {"stop": False, "resize": False}

    def on_stop(_signum, _frame):
        state["stop"] = True

    def on_winch(_signum, _frame):
        state["resize"] = True

    prev_handlers: dict[int, object] = {}
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        prev_handlers[sig] = signal.getsignal(sig)
        signal.signal(sig, on_stop)
    if hasattr(signal, "SIGWINCH"):
        prev_handlers[signal.SIGWINCH] = signal.getsignal(signal.SIGWINCH)
        signal.signal(signal.SIGWINCH, on_winch)

    stdin_fd: int | None = None
    old_termios: list | None = None
    if sys.stdin.isatty():
        try:
            stdin_fd = sys.stdin.fileno()
            old_termios = _enter_raw_input(stdin_fd)
        except (OSError, ValueError):
            stdin_fd = None

    stdout_fd = sys.stdout.fileno()
    writer = PtyWriter(stdout_fd, should_stop=lambda: state["stop"])
    entered = False
    try:
        cols, rows = terminal_size()
        cols, rows = max(1, int(cols)), max(1, int(rows))
        if not writer.write(TERM_START_SEQUENCE):
            return 0
        entered = True
        renderer = AnsiRenderer(writer, cols, rows, dim=dim)

        rng = random.Random()
        current_name = fixed if fixed is not None else rng.choice(pool)
        anim: Animation = create(current_name)
        anim.init(cols, rows, random.Random(rng.getrandbits(64)))

        start_t = time.monotonic()
        end_t = start_t + duration if duration is not None else None
        last_t = start_t
        next_t = start_t
        elapsed = 0.0
        frame_no = 0

        while not state["stop"]:
            now = time.monotonic()
            if end_t is not None and now >= end_t:
                break

            if stdin_fd is not None and _poll_keypress(stdin_fd, 0.0):
                break

            if state["resize"] or frame_no % 30 == 0:
                state["resize"] = False
                new_cols, new_rows = terminal_size()
                new_cols, new_rows = max(1, int(new_cols)), max(1, int(new_rows))
                if (new_cols, new_rows) != (cols, rows):
                    cols, rows = new_cols, new_rows
                    renderer = AnsiRenderer(writer, cols, rows, dim=dim)
                    if not renderer.clear():
                        break
                    anim = create(current_name)
                    anim.init(cols, rows, random.Random(rng.getrandbits(64)))
                    elapsed = 0.0
                    last_t = now
                    next_t = now

            raw_dt = now - last_t
            if raw_dt < 0.0:
                raw_dt = 0.0
            dt = raw_dt if raw_dt < 0.15 else 0.15
            last_t = now
            elapsed += raw_dt

            if fixed is None and elapsed >= animation_seconds:
                current_name = _pick_next(pool, current_name, rng)
                anim = create(current_name)
                anim.init(cols, rows, random.Random(rng.getrandbits(64)))
                renderer = AnsiRenderer(writer, cols, rows, dim=dim)
                if not renderer.clear():
                    break
                elapsed = 0.0
                dt = 0.0
                next_t = time.monotonic()

            if state["stop"]:
                break
            anim.step(dt)
            grid = anim.render()
            if grid.cols != cols or grid.rows != rows:
                anim.init(cols, rows, random.Random(rng.getrandbits(64)))
                grid = anim.render()
            if not renderer.emit(grid):
                break
            frame_no += 1

            next_t += frame_period
            while not state["stop"]:
                now = time.monotonic()
                if end_t is not None and now >= end_t:
                    state["stop"] = True
                    break
                remaining = next_t - now
                if end_t is not None:
                    remaining = min(remaining, end_t - now)
                if remaining <= 0:
                    if next_t < now:
                        next_t = now
                    break
                wait = min(remaining, POLL_SLICE_SECONDS)
                if stdin_fd is not None:
                    if _poll_keypress(stdin_fd, wait):
                        state["stop"] = True
                        break
                else:
                    time.sleep(wait)
        return 0
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    finally:
        if entered:
            if writer.broken:
                pass
            elif state["stop"]:
                writer.write_once(TERM_RESTORE_SEQUENCE)
            else:
                writer.write(TERM_RESTORE_SEQUENCE, budget=RESTORE_BUDGET_SECONDS)
        if stdin_fd is not None:
            _restore_input(stdin_fd, old_termios)
        for sig, handler in prev_handlers.items():
            try:
                signal.signal(sig, handler)
            except (OSError, ValueError):
                pass
