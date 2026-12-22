"""Terminal screensaver for GNOME Wayland with OLED burn-in protection."""

from __future__ import annotations

import sys
import time

__version__ = "1.0.0"

APP_ID = "dev.ramonkey.TermSaver"


def log(message: str) -> None:
    """Write a timestamped diagnostic line to stderr."""
    now = time.time()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    millis = int((now % 1) * 1000)
    print(f"[{stamp}.{millis:03d}] term-saver: {message}", file=sys.stderr, flush=True)
