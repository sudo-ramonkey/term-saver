"""Digital rain."""

from __future__ import annotations

import math

from .base import Animation, lerp_color, rgb

CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ$+-*/=%\"'#&_(),.;:?!\\|{}<>[]^~αβγδεζηθλμπστφχψω"
GLYPHS = tuple(CHARSET)
LEVELS = 32


class _Column:
    __slots__ = ("head", "speed", "length", "glyphs")

    def __init__(self, head: float, speed: float, length: int, glyphs: list[str]) -> None:
        self.head = head
        self.speed = speed
        self.length = length
        self.glyphs = glyphs


class MatrixAnimation(Animation):
    name = "matrix"
    description = "Digital rain: cascades of glowing green glyphs with bright white-hot heads"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        rng = self.rng
        glyphs = GLYPHS
        columns = []
        for _ in range(cols):
            length = rng.randrange(max(6, rows // 3), max(8, int(rows * 0.85)))
            head = rng.uniform(-length, rows)
            speed = 7.0 + rng.random() * 15.0
            col_glyphs = [glyphs[rng.randrange(len(glyphs))] for _ in range(rows)]
            columns.append(_Column(head, speed, length, col_glyphs))
        self.columns = columns
        self.lut = [lerp_color(rgb(0, 34, 10), rgb(58, 236, 104), (i / (LEVELS - 1)) ** 1.35) for i in range(LEVELS)]
        self.head_color = rgb(224, 255, 232)
        self.head_dim = rgb(150, 255, 180)

    def step(self, dt: float) -> None:
        super().step(dt)
        cols, rows = self.cols, self.rows
        rng = self.rng
        glyphs = GLYPHS
        n_glyphs = len(glyphs)
        if dt > 0.12:
            dt = 0.12
        # mutate a few glyphs every frame for the shimmering-text effect
        mutations = max(8, cols * 2)
        for _ in range(mutations):
            col = self.columns[rng.randrange(cols)]
            row = rng.randrange(rows)
            col.glyphs[row] = glyphs[rng.randrange(n_glyphs)]

        g = self.grid
        g.reset()
        chars = g.chars
        fgs = g.fg
        lut = self.lut
        head_color = self.head_color
        head_dim = self.head_dim

        for cx in range(cols):
            col = self.columns[cx]
            head = col.head + col.speed * dt
            length = col.length
            if int(head) - length >= rows:
                # cascade fully left the screen: restart above the top
                length = rng.randrange(max(6, rows // 3), max(8, int(rows * 0.85)))
                col.length = length
                col.head = -rng.random() * 2.0
                col.speed = 7.0 + rng.random() * 15.0
                head = col.head
            else:
                col.head = head
            h = int(math.floor(head))
            glyphs_col = col.glyphs
            length = col.length
            inv_len = 1.0 / length
            for k in range(length):
                r = h - k
                if r < 0:
                    break
                if r >= rows:
                    continue
                i = r * cols + cx
                chars[i] = glyphs_col[r]
                if k == 0:
                    fgs[i] = head_color
                elif k == 1:
                    fgs[i] = head_dim
                else:
                    t = 1.0 - k * inv_len
                    level = int(t * (LEVELS - 1))
                    fgs[i] = lut[level]
