"""Terminal screensaver for GNOME Wayland and WSL with OLED burn-in protection."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

__version__ = "1.0.0"

APP_ID = "dev.ramonkey.TermSaver"
PACKAGE_SRC = Path(__file__).resolve().parent.parent


def with_package_pythonpath(env: dict[str, str] | None = None) -> dict[str, str]:
    """Ensure PACKAGE_SRC is present on PYTHONPATH so `python -m term_saver` works uninstalled."""
    out = os.environ.copy() if env is None else env
    src = str(PACKAGE_SRC)
    existing = out.get("PYTHONPATH", "")
    parts = [part for part in existing.split(os.pathsep) if part] if existing else []
    if src not in parts:
        out["PYTHONPATH"] = os.pathsep.join([src, *parts]) if parts else src
    return out


def log(message: str) -> None:
    """Write a timestamped diagnostic line to stderr."""
    now = time.time()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    millis = int((now % 1) * 1000)
    print(f"[{stamp}.{millis:03d}] term-saver: {message}", file=sys.stderr, flush=True)
