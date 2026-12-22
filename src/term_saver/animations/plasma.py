"""Classic truecolour sinusoidal plasma."""

from __future__ import annotations

import math

from .base import Animation, hsv

PALETTE_SIZE = 80


class PlasmaAnimation(Animation):
    name = "plasma"
    description = "Full-screen truecolour plasma of intersecting sine waves with a cycling rainbow palette"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        self.phase = 0.0
        # precompute spatial phases to keep per-frame math to table lookups
        self.xa = [x * 0.105 for x in range(cols)]
        self.xc = [x * 0.090 for x in range(cols + rows)]
        self.yb = [y * 0.235 for y in range(rows)]
        self.xd = [x * 0.135 for x in range(cols + rows)]

    def step(self, dt: float) -> None:
        super().step(dt)
        t = self.time
        cols, rows = self.cols, self.rows
        sin = math.sin
        ta = t * 1.15
        tb = t * 0.85
        tc = t * 1.45
        td = t * 1.20
        A = [sin(ph + ta) for ph in self.xa]
        B = [sin(ph + tb) for ph in self.yb]
        C = [sin(ph + tc) for ph in self.xc]
        D = [sin(ph + td) for ph in self.xd]

        # palette rotates slowly through the hue wheel
        hue_offset = (t * 26.0) % 360.0
        palette = [
            hsv(hue_offset + i * 360.0 / PALETTE_SIZE, 0.80, 0.55 + 0.40 * (0.5 + 0.5 * math.sin(i * 0.29 + t * 2.0)))
            for i in range(PALETTE_SIZE)
        ]
        size = PALETTE_SIZE
        half = size // 2

        g = self.grid
        g.reset()
        chars = g.chars
        fgs = g.fg
        idx_row = 0
        for y in range(rows):
            by = B[y]
            c_off = y
            d_off = rows - 1 - y
            for x in range(cols):
                v = A[x] + by + C[c_off + x] + D[d_off + x]
                ci = int(v * 10.0 + 0.5) + half
                ci %= size
                chars[idx_row + x] = "█"
                fgs[idx_row + x] = palette[ci]
            idx_row += cols
