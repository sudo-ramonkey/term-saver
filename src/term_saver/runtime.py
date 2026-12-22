"""Per-user runtime directory and safe advisory lock helpers."""

from __future__ import annotations

import errno
import fcntl
import os
import stat
from pathlib import Path


def _candidates() -> list[Path]:
    uid = os.getuid()
    out: list[Path] = []
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        out.append(Path(xdg) / "term-saver")
    out.append(Path(f"/run/user/{uid}") / "term-saver")
    out.append(Path(os.path.expanduser("~/.cache/term-saver")))
    return out


def runtime_dir() -> Path | None:
    """Return a private (0700, owned by us) runtime directory, creating it if needed."""
    uid = os.getuid()
    for base in _candidates():
        try:
            try:
                st = os.lstat(base)
            except FileNotFoundError:
                parent = base.parent
                if not parent.exists():
                    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.mkdir(base, 0o700)
                st = os.lstat(base)
            if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
                continue
            if st.st_uid != uid:
                continue
            if stat.S_IMODE(st.st_mode) & 0o077:
                os.chmod(base, 0o700)
                st = os.lstat(base)
                if stat.S_IMODE(st.st_mode) & 0o077:
                    continue
            return base
        except OSError:
            continue
    return None


def open_lock(path: Path) -> tuple[int | None, str]:
    """Open and exclusively flock a lock file.

    Returns (fd, "locked") on success and (None, "busy") when another process
    holds the lock. Raises RuntimeError for any unsafe or unusable path.
    """
    uid = os.getuid()
    flags = (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        raise RuntimeError(f"cannot open lock file {path}: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise RuntimeError(f"lock path {path} is not a regular file")
        if st.st_uid != uid:
            raise RuntimeError(f"lock file {path} is owned by uid {st.st_uid}, expected {uid}")
        if stat.S_IMODE(st.st_mode) & 0o077:
            try:
                os.fchmod(fd, 0o600)
            except OSError as exc:
                raise RuntimeError(f"lock file {path} has unsafe permissions: {exc}") from exc
            st = os.fstat(fd)
            if stat.S_IMODE(st.st_mode) & 0o077:
                raise RuntimeError(f"lock file {path} has unsafe permissions {oct(st.st_mode & 0o777)}")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                os.close(fd)
                fd = -1
                return None, "busy"
            raise RuntimeError(f"cannot lock {path}: {exc}") from exc
        if fd < 0:
            return None, "busy"
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode())
        except OSError as exc:
            raise RuntimeError(f"cannot write lock file {path}: {exc}") from exc
        return fd, "locked"
    except BaseException:
        if fd >= 0:
            os.close(fd)
        raise
