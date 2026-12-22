"""Doom-style fire with truecolour palette."""

from __future__ import annotations

import math

from .base import Animation, lerp_color, rgb

MAX_HEAT = 30
TICK_HZ = 24.0
STOPS = (
    (0, rgb(0, 0, 0)),
    (6, rgb(96, 14, 6)),
    (12, rgb(196, 40, 8)),
    (18, rgb(248, 104, 16)),
    (24, rgb(255, 176, 44)),
    (28, rgb(255, 226, 118)),
    (MAX_HEAT, rgb(255, 248, 214)),
)


def _build_palette() -> list[int]:
    pal = [0] * (MAX_HEAT + 1)
    for h in range(MAX_HEAT + 1):
        for k in range(len(STOPS) - 1):
            h0, c0 = STOPS[k]
            h1, c1 = STOPS[k + 1]
            if h0 <= h <= h1:
                t = (h - h0) / (h1 - h0) if h1 > h0 else 0.0
                pal[h] = lerp_color(c0, c1, t)
                break
    return pal


PALETTE = _build_palette()


class FireAnimation(Animation):
    name = "fire"
    description = "Roaring Doom-style fire flickering up from the bottom of the screen in red, orange and gold"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        self.stride = cols + 2
        self.heat = [0] * (rows * self.stride)
        self.acc = 0.0
        self.wind = 0.0
        # prime the fire so it starts ablaze rather than empty
        for _ in range(14):
            self._tick()

    def _tick(self) -> None:
        cols, rows, stride = self.cols, self.rows, self.stride
        heat = self.heat
        rng = self.rng
        rnd = rng.random
        self.wind = math.sin(self.time * 0.45) * 1.0 + math.sin(self.time * 1.13) * 0.35
        wind = self.wind
        bottom = (rows - 1) * stride
        for x in range(1, cols + 1):
            r = rnd()
            if r < 0.14:
                heat[bottom + x] = 0
            else:
                heat[bottom + x] = MAX_HEAT - int(rnd() * 6.0)
        for y in range(rows - 2, -1, -1):
            row = y * stride
            below = row + stride
            for x in range(1, cols + 1):
                r = rnd()
                if r < 0.24:
                    off = 1 if wind >= 0.0 else -1
                elif r < 0.48:
                    off = -1 if wind >= 0.0 else 1
                elif r < 0.88:
                    off = 0
                else:
                    off = 1 if rnd() < 0.5 else -1
                src = heat[below + x + off]
                if src <= 0:
                    heat[row + x] = 0
                    continue
                if rnd() < 0.54:
                    src -= 1
                if src > 0 and rnd() < 0.10:
                    src -= 1
                heat[row + x] = src if src > 0 else 0

    def step(self, dt: float) -> None:
        super().step(dt)
        self.acc += dt
        tick = 1.0 / TICK_HZ
        ticks = 0
        while self.acc >= tick and ticks < 4:
            self.acc -= tick
            ticks += 1
            self._tick()
        if self.acc > tick:
            self.acc = 0.0
        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols, rows, stride = self.cols, self.rows, self.stride
        heat = self.heat
        chars = g.chars
        fgs = g.fg
        palette = PALETTE
        for y in range(rows):
            hrow = y * stride + 1
            out = y * cols
            for x in range(cols):
                h = heat[hrow + x]
                if h <= 0:
                    continue
                if h >= 22:
                    ch = "█"
                elif h >= 14:
                    ch = "▓"
                elif h >= 7:
                    ch = "▒"
                else:
                    ch = "░"
                i = out + x
                chars[i] = ch
                fgs[i] = palette[h]
