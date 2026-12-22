"""Shared cell grid, colour helpers and the animation base class."""

from __future__ import annotations

import colorsys
import random

BLACK = 0x000000
WHITE = 0xFFFFFF


def rgb(r: int, g: int, b: int) -> int:
    """Pack 8-bit RGB components into 0xRRGGBB."""
    return (max(0, min(255, int(r))) << 16) | (max(0, min(255, int(g))) << 8) | max(0, min(255, int(b)))


def hsv(h: float, s: float, v: float) -> int:
    """Convert HSV (h degrees, s/v in 0..1) to a packed 0xRRGGBB colour."""
    r, g, b = colorsys.hsv_to_rgb((h % 360.0) / 360.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return (int(r * 255.0 + 0.5) << 16) | (int(g * 255.0 + 0.5) << 8) | int(b * 255.0 + 0.5)


def lerp_color(c1: int, c2: int, t: float) -> int:
    """Linear blend between two packed colours."""
    if t <= 0.0:
        return c1
    if t >= 1.0:
        return c2
    r1, g1, b1 = c1 >> 16, (c1 >> 8) & 0xFF, c1 & 0xFF
    r2, g2, b2 = c2 >> 16, (c2 >> 8) & 0xFF, c2 & 0xFF
    r = int(r1 + (r2 - r1) * t + 0.5)
    g = int(g1 + (g2 - g1) * t + 0.5)
    b = int(b1 + (b2 - b1) * t + 0.5)
    return (r << 16) | (g << 8) | b


def scale_color(c: int, k: float) -> int:
    """Multiply a colour's brightness by k (clamped to 0..255 per channel)."""
    r = int(((c >> 16) & 0xFF) * k + 0.5)
    g = int(((c >> 8) & 0xFF) * k + 0.5)
    b = int((c & 0xFF) * k + 0.5)
    if r > 255:
        r = 255
    if g > 255:
        g = 255
    if b > 255:
        b = 255
    return (r << 16) | (g << 8) | b


class Grid:
    """A cols x rows grid of single-cell glyphs with truecolour fg/bg.

    Cells with a space character and bg == BLACK are considered blank and are
    never emitted by the renderer.
    """

    __slots__ = ("cols", "rows", "n", "chars", "fg", "bg")

    def __init__(self, cols: int, rows: int) -> None:
        self.cols = cols
        self.rows = rows
        self.n = cols * rows
        self.chars = [" "] * self.n
        self.fg = [WHITE] * self.n
        self.bg = [BLACK] * self.n

    def reset(self) -> None:
        n = self.n
        self.chars[:] = [" "] * n
        self.fg[:] = [WHITE] * n
        self.bg[:] = [BLACK] * n

    def put(self, x: int, y: int, ch: str, fg: int = WHITE, bg: int = BLACK) -> None:
        if 0 <= x < self.cols and 0 <= y < self.rows:
            i = y * self.cols + x
            self.chars[i] = ch
            self.fg[i] = fg
            self.bg[i] = bg

    def text(self, x: int, y: int, text: str, fg: int = WHITE, bg: int = BLACK) -> None:
        if y < 0 or y >= self.rows:
            return
        cols = self.cols
        base = y * cols
        for k, ch in enumerate(text):
            cx = x + k
            if 0 <= cx < cols:
                i = base + cx
                self.chars[i] = ch
                self.fg[i] = fg
                self.bg[i] = bg

    def fill(self, x0: int, y0: int, x1: int, y1: int, ch: str, fg: int = WHITE, bg: int = BLACK) -> None:
        """Fill an inclusive rectangle, clipped to the grid."""
        cols, rows = self.cols, self.rows
        x0 = max(0, x0)
        y0 = max(0, y0)
        x1 = min(cols - 1, x1)
        y1 = min(rows - 1, y1)
        if x0 > x1 or y0 > y1:
            return
        row = [ch] * (x1 - x0 + 1)
        for y in range(y0, y1 + 1):
            base = y * cols + x0
            self.chars[base:base + len(row)] = row
            self.fg[base:base + len(row)] = [fg] * len(row)
            self.bg[base:base + len(row)] = [bg] * len(row)


class Animation:
    """Tiny base class every animation implements.

    Lifecycle: init(cols, rows, rng) -> reset() -> over and over:
    step(dt) (advance state and draw into self.grid) -> render() -> Grid.
    """

    name = ""
    description = ""

    def __init__(self) -> None:
        self.cols = 0
        self.rows = 0
        self.rng = random.Random()
        self.grid = Grid(0, 0)
        self.time = 0.0

    def init(self, cols: int, rows: int, rng: random.Random) -> None:
        # Clamp degenerate terminal sizes: a 0xN grid would crash most animations.
        cols = max(1, int(cols))
        rows = max(1, int(rows))
        self.cols = cols
        self.rows = rows
        self.rng = rng
        self.time = 0.0
        self.grid = Grid(cols, rows)
        self.reset()

    def reset(self) -> None:
        """Initialise or re-initialise internal state for the current size."""

    def step(self, dt: float) -> None:
        self.time += dt

    def render(self) -> Grid:
        return self.grid
