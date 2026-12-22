"""The `_animate` worker: paces animations and emits diffed truecolour ANSI into the pty."""

from __future__ import annotations

import errno
import fcntl
import os
import random
import select
import signal
import stat
import struct
import sys
import termios
import time
import traceback
from pathlib import Path

from .animations import REGISTRY, Animation, Grid, create, resolve_pool
from .runtime import runtime_dir

DEFAULT_COLS = 80
DEFAULT_ROWS = 24
WRITE_POLL_SECONDS = 0.05
RESTORE_BUDGET_SECONDS = 0.1
RESTORE_SEQUENCE = b"\x1b[0m\x1b[?7h\x1b[?25h"
START_SEQUENCE = b"\x1b[0m\x1b[?25l\x1b[?7l\x1b[2J\x1b[H"
CLEAR_SEQUENCE = b"\x1b[0m\x1b[2J\x1b[H"


def _diag_path() -> Path | None:
    base = runtime_dir()
    if base is None:
        return None
    return base / "animate.log"


DIAG_MAX_BYTES = 256 * 1024


def _diag(message: str) -> None:
    """Record diagnostics outside the pty, since stderr is the animated terminal."""
    try:
        path = _diag_path()
        if path is None:
            return
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_APPEND
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        fd = os.open(path, flags, 0o600)
    except OSError:
        return
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {message}\n".encode("utf-8", "replace")
        locked = False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        except OSError:
            pass
        try:
            st = os.fstat(fd)
            if st.st_size + len(line) > DIAG_MAX_BYTES:
                try:
                    os.ftruncate(fd, 0)
                except OSError:
                    pass
            try:
                os.write(fd, line)
            except OSError:
                pass
        except OSError:
            pass
        finally:
            if locked:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def terminal_size() -> tuple[int, int]:
    """Return (cols, rows) from the terminal attached to stdout, with sensible fallbacks."""
    try:
        data = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
        rows, cols, _xpix, _ypix = struct.unpack("HHHH", data)
        if cols > 0 and rows > 0:
            return int(cols), int(rows)
    except (OSError, ValueError, AttributeError):
        pass
    try:
        cols = int(os.environ.get("COLUMNS", "0"))
        rows = int(os.environ.get("LINES", "0"))
        if cols > 0 and rows > 0:
            return cols, rows
    except ValueError:
        pass
    return DEFAULT_COLS, DEFAULT_ROWS


class PtyWriter:
    """Non-blocking, stop-aware writer for the pty stdout.

    Never blocks indefinitely: if the pty buffer is full it waits for
    writability in short slices while polling should_stop(), and gives up on
    a closed/invalid pty (EIO, EPIPE, EBADF).
    """

    def __init__(self, fd: int, should_stop=None) -> None:
        self.fd = fd
        self.should_stop = should_stop or (lambda: False)
        self.broken = False
        try:
            os.set_blocking(fd, False)
        except OSError:
            pass

    def _stopped(self) -> bool:
        return self.broken or self.should_stop()

    def write(self, data: bytes, *, budget: float | None = None) -> bool:
        """Write all of data unless stopped, broken, or over budget. Returns True if fully written."""
        view = memoryview(data)
        total = len(view)
        sent = 0
        deadline = None if budget is None else time.monotonic() + budget
        while sent < total:
            if self._stopped():
                return False
            try:
                n = os.write(self.fd, view[sent:])
            except InterruptedError:
                continue
            except BlockingIOError:
                n = 0
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR):
                    n = 0
                else:
                    # BrokenPipeError, EIO, EBADF, ENXIO, ...: the reader is gone.
                    self.broken = True
                    return False
            if n > 0:
                sent += n
                continue
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                wait = min(WRITE_POLL_SECONDS, remaining)
            else:
                wait = WRITE_POLL_SECONDS
            try:
                select.select([], [self.fd], [], wait)
            except (OSError, ValueError):
                # A bad fd or pty hang-up: report as broken on the next pass.
                self.broken = True
                return False
        return True

    def write_once(self, data: bytes) -> bool:
        """One non-blocking write attempt; never waits."""
        if self.broken:
            return False
        view = memoryview(data)
        try:
            n = os.write(self.fd, view)
        except (BlockingIOError, InterruptedError):
            return False
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR):
                self.broken = True
            return False
        return n == len(view)


def _scale_rgb(color: int, factor: float) -> int:
    """Scale packed 0xRRGGBB brightness by factor (0.0..1.0)."""
    r = int(((color >> 16) & 255) * factor + 0.5)
    g = int(((color >> 8) & 255) * factor + 0.5)
    b = int((color & 255) * factor + 0.5)
    return (
        (0 if r < 0 else 255 if r > 255 else r) << 16
        | (0 if g < 0 else 255 if g > 255 else g) << 8
        | (0 if b < 0 else 255 if b > 255 else b)
    )


def _clamp_dim(dim: float) -> float:
    try:
        value = float(dim)
    except (TypeError, ValueError):
        return 0.0
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


class AnsiRenderer:
    """Emits only the cells that changed since the previous frame."""

    def __init__(self, writer: PtyWriter, cols: int, rows: int, dim: float = 0.0) -> None:
        self.writer = writer
        self.cols = cols
        self.rows = rows
        self.dim_factor = 1.0 - _clamp_dim(dim)
        n = cols * rows
        self.prev_chars = [" "] * n
        self.prev_fg = [0xFFFFFF] * n
        self.prev_bg = [0] * n
        self.cur_fg = -1  # -1 means the terminal's default colour
        self.cur_bg = -1

    def clear(self) -> bool:
        if not self.writer.write(CLEAR_SEQUENCE):
            return False
        self.cur_fg = -1
        self.cur_bg = -1
        n = self.cols * self.rows
        self.prev_chars[:] = [" "] * n
        self.prev_fg[:] = [0xFFFFFF] * n
        self.prev_bg[:] = [0] * n
        return True

    def emit(self, grid: Grid) -> bool:
        if self.writer._stopped():
            return False
        cols, rows = grid.cols, grid.rows
        chars, fgs, bgs = grid.chars, grid.fg, grid.bg
        pchars, pfgs, pbgs = self.prev_chars, self.prev_fg, self.prev_bg
        cur_fg = self.cur_fg
        cur_bg = self.cur_bg
        dim_factor = self.dim_factor
        apply_dim = dim_factor < 1.0
        parts: list[str] = []
        append = parts.append

        for y in range(0, rows, 8):
            if self.writer.should_stop():
                return False
            for yy in range(y, min(y + 8, rows)):
                base = yy * cols
                x = 0
                while x < cols:
                    i = base + x
                    ch = chars[i]
                    fg = fgs[i]
                    bg = bgs[i]
                    if ch == pchars[i] and bg == pbgs[i] and (ch == " " or fg == pfgs[i]):
                        x += 1
                        continue
                    run_start = x
                    append(f"\x1b[{yy + 1};{x + 1}H")
                    while x < cols:
                        i = base + x
                        ch = chars[i]
                        fg = fgs[i]
                        bg = bgs[i]
                        if x != run_start and ch == pchars[i] and bg == pbgs[i] and (ch == " " or fg == pfgs[i]):
                            break
                        if ch == " ":
                            if bg == 0:
                                if cur_bg != -1:
                                    append("\x1b[49m")
                                    cur_bg = -1
                            else:
                                out_bg = _scale_rgb(bg, dim_factor) if apply_dim else bg
                                if out_bg != cur_bg:
                                    append(
                                        f"\x1b[48;2;{(out_bg >> 16) & 255};{(out_bg >> 8) & 255};{out_bg & 255}m"
                                    )
                                    cur_bg = out_bg
                            append(" ")
                        else:
                            out_fg = _scale_rgb(fg, dim_factor) if apply_dim else fg
                            target_bg = -1 if bg == 0 else (_scale_rgb(bg, dim_factor) if apply_dim else bg)
                            if out_fg != cur_fg or target_bg != cur_bg:
                                params = []
                                if out_fg != cur_fg:
                                    params.append(
                                        f"38;2;{(out_fg >> 16) & 255};{(out_fg >> 8) & 255};{out_fg & 255}"
                                    )
                                    cur_fg = out_fg
                                if target_bg != cur_bg:
                                    if target_bg == -1:
                                        params.append("49")
                                    else:
                                        params.append(
                                            f"48;2;{(target_bg >> 16) & 255};{(target_bg >> 8) & 255};{target_bg & 255}"
                                        )
                                    cur_bg = target_bg
                                append("\x1b[" + ";".join(params) + "m")
                            append(ch)
                        x += 1

        self.cur_fg = cur_fg
        self.cur_bg = cur_bg
        if parts:
            data = "".join(parts).encode("utf-8")
            if not self.writer.write(data):
                return False
            pchars[:] = chars
            pfgs[:] = fgs
            pbgs[:] = bgs
        return True


def _pick_next(pool: list[str], current: str, rng: random.Random) -> str:
    if len(pool) <= 1:
        return pool[0]
    candidates = [name for name in pool if name != current]
    return rng.choice(candidates)


def _emergency_restore() -> None:
    """Best-effort, never-blocking terminal restore for unexpected error exits."""
    try:
        fd = sys.stdout.fileno()
        try:
            os.set_blocking(fd, False)
        except OSError:
            pass
        try:
            os.write(fd, RESTORE_SEQUENCE)
        except OSError:
            pass
    except Exception:
        pass


def _run(
    *,
    animation: str,
    animations: tuple[str, ...] | list[str],
    exclude_animations: tuple[str, ...] | list[str],
    animation_seconds: float,
    frame_rate: int,
    dim: float = 0.0,
) -> int:
    animation = (animation or "random").strip() or "random"
    if animation != "random" and animation not in REGISTRY:
        _diag(f"unknown animation {animation!r}; available: {', '.join(REGISTRY)}")
        return 2
    fixed = None if animation == "random" else animation
    pool: list[str] = []
    if fixed is None:
        pool = resolve_pool(list(animations), list(exclude_animations))
        if not pool:
            _diag("no animations available after applying allowlist/exclude list")
            return 2
    if not (isinstance(animation_seconds, (int, float)) and 0.05 <= animation_seconds <= 7 * 86400):
        animation_seconds = 45.0
    frame_rate = max(1, min(240, int(frame_rate)))
    frame_period = 1.0 / frame_rate

    state = {"stop": False, "resize": False}

    def on_stop(_signum, _frame):
        # Only set a flag; never raise from inside a signal handler.
        state["stop"] = True

    def on_winch(_signum, _frame):
        state["resize"] = True

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_stop)
    if hasattr(signal, "SIGWINCH"):
        signal.signal(signal.SIGWINCH, on_winch)

    writer = PtyWriter(sys.stdout.fileno(), should_stop=lambda: state["stop"])

    cols, rows = terminal_size()
    cols, rows = max(1, int(cols)), max(1, int(rows))
    dim = _clamp_dim(dim)
    if not writer.write(START_SEQUENCE):
        return 0
    renderer = AnsiRenderer(writer, cols, rows, dim=dim)

    rng = random.Random()
    current_name = fixed if fixed is not None else rng.choice(pool)
    anim: Animation = create(current_name)
    anim.init(cols, rows, random.Random(rng.getrandbits(64)))
    elapsed = 0.0
    frame_no = 0
    last_t = time.monotonic()
    next_t = last_t

    try:
        while not state["stop"]:
            now = time.monotonic()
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
            sleep_for = next_t - time.monotonic()
            if sleep_for > 0:
                end = next_t
                while not state["stop"]:
                    remaining = end - time.monotonic()
                    if remaining <= 0:
                        break
                    time.sleep(min(remaining, WRITE_POLL_SECONDS))
            else:
                # running behind: drop the missed frames instead of bursting
                next_t = time.monotonic()
    finally:
        # Best-effort restore only: one non-blocking attempt if we are
        # stopping (pty may be full and unread), bounded 100 ms otherwise.
        if state["stop"] or writer.broken:
            writer.write_once(RESTORE_SEQUENCE)
        else:
            writer.write(RESTORE_SEQUENCE, budget=RESTORE_BUDGET_SECONDS)
    return 0


def run_animate(
    *,
    animation: str = "random",
    animations: tuple[str, ...] | list[str] = (),
    exclude_animations: tuple[str, ...] | list[str] = (),
    animation_seconds: float = 45.0,
    frame_rate: int = 30,
    dim: float = 0.0,
) -> int:
    try:
        return _run(
            animation=animation,
            animations=animations,
            exclude_animations=exclude_animations,
            animation_seconds=animation_seconds,
            frame_rate=frame_rate,
            dim=dim,
        )
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    except BaseException as exc:  # never print tracebacks into the animated pty
        if isinstance(exc, SystemExit):
            raise
        _diag(f"unhandled error in animate driver: {exc!r}\n{traceback.format_exc()}")
        _emergency_restore()
        return 1
