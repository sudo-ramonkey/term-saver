"""Conway's Game of Life with cycling colours and afterglow."""

from __future__ import annotations

from .base import Animation, hsv, lerp_color, rgb, scale_color

GEN_SECONDS = 0.16
PATTERNS = (
    ((1, 0), (2, 1), (0, 2), (1, 2), (2, 2)),  # glider
    ((0, 0), (1, 0), (2, 0), (3, 0), (0, 1), (0, 2), (1, 3), (2, 3)),  # lightweight spaceship-ish
    ((0, 1), (1, 0), (1, 1), (1, 2), (2, 1)),  # R-pentomino
    ((0, 0), (1, 0), (0, 1), (1, 1), (2, 2), (3, 2), (2, 3), (3, 3)),  # beacon
)


class LifeAnimation(Animation):
    name = "life"
    description = "Colour-cycling Conway's Game of Life with bright newborns and fading afterglow"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        n = cols * rows
        nbrs: list[tuple[int, ...]] = []
        for y in range(rows):
            for x in range(cols):
                s = set()
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        s.add(((y + dy) % rows) * cols + ((x + dx) % cols))
                nbrs.append(tuple(s))
        self.nbrs = nbrs
        self.live: set[int] = set()
        self.prev_live: set[int] = set()
        self.acc = 0.0
        self.gen = 0
        self.pause = 0.0
        self.base_hue = self.rng.random() * 360.0
        self.cell_off = [int((((i % cols) * 7 + (i // cols) * 13 + (i * 5) % 9 * 11) * 1.0) % 360) for i in range(n)]
        self.hue_lut = [hsv(h, 0.82, 0.92) for h in range(360)]
        self.flash_lut = [lerp_color(rgb(235, 255, 250), self.hue_lut[h], 0.35) for h in range(360)]
        self.trail_lut = [scale_color(self.hue_lut[h], 0.32) for h in range(360)]
        self._seed_soup()

    def _seed_soup(self) -> None:
        cols, rows = self.cols, self.rows
        rng = self.rng
        live: set[int] = set()
        density = 0.24 + rng.random() * 0.05
        threshold = int(density * 1000)
        for i in range(cols * rows):
            if rng.randrange(1000) < threshold:
                live.add(i)
        # inject a few recognisable patterns
        for _ in range(3):
            pat = PATTERNS[rng.randrange(len(PATTERNS))]
            ox = rng.randrange(cols)
            oy = rng.randrange(rows)
            for px, py in pat:
                live.add(((oy + py) % rows) * cols + ((ox + px) % cols))
        self.live = live
        self.prev_live = set()
        self.gen = 0
        self.acc = 0.0
        self.base_hue = (self.base_hue + 67.0) % 360.0

    def _begin_reseed(self) -> None:
        self.live = set()
        self.prev_live = set()
        self.pause = 0.32

    def _generation(self) -> None:
        n = self.cols * self.rows
        live = self.live
        nbrs = self.nbrs
        counts = bytearray(n)
        touched: list[int] = []
        for i in live:
            for j in nbrs[i]:
                c = counts[j]
                if c == 0:
                    touched.append(j)
                counts[j] = c + 1
        new_live: set[int] = set()
        add = new_live.add
        for j in touched:
            c = counts[j]
            if c == 3 or (c == 2 and j in live):
                add(j)
        self.prev_live = live
        self.live = new_live
        self.gen += 1
        count = len(new_live)
        if count < 4 or new_live == live or self.gen >= 240 or count > n * 0.52:
            self._begin_reseed()

    def step(self, dt: float) -> None:
        super().step(dt)
        if self.pause > 0.0:
            self.pause -= dt
            if self.pause <= 0.0:
                self._seed_soup()
        else:
            self.acc += dt
            ticks = 0
            while self.acc >= GEN_SECONDS and ticks < 2 and self.pause <= 0.0:
                self.acc -= GEN_SECONDS
                ticks += 1
                self._generation()
            if self.acc > GEN_SECONDS:
                self.acc = 0.0
        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        if not self.live and not self.prev_live:
            return
        chars = g.chars
        fgs = g.fg
        cell_off = self.cell_off
        hue_lut = self.hue_lut
        flash_lut = self.flash_lut
        trail_lut = self.trail_lut
        live = self.live
        prev = self.prev_live
        gen_hue = int(self.base_hue + self.gen * 9.0)
        prev_hue = gen_hue - 9
        for i in prev:
            if i not in live:
                chars[i] = "·"
                fgs[i] = trail_lut[(prev_hue + cell_off[i]) % 360]
        for i in live:
            h = (gen_hue + cell_off[i]) % 360
            chars[i] = "█"
            fgs[i] = hue_lut[h] if i in prev else flash_lut[h]
