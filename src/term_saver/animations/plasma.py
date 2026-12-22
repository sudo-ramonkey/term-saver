"""Luminous fluid aurora plasma rendered with OLED-friendly density glyphs."""

from __future__ import annotations

import math

from .base import Animation, hsv, lerp_color, rgb

RAMP = " .·:-=+*#%@"
RAMP_MAX = len(RAMP) - 1
PALETTE_HUES = 96
PALETTE_LEVELS = 24

# Curated vibrant aurora / nebula stops (avoid muddy olive/brown midtones)
AURORA_ANCHORS = (
    190.0,  # electric cyan
    225.0,  # deep cobalt
    275.0,  # luminous violet
    320.0,  # neon magenta
    155.0,  # emerald aurora
)


class PlasmaAnimation(Animation):
    name = "plasma"
    description = "Fluid truecolour aurora plasma of orbiting interference waves rendered in glowing ASCII"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        # Aspect-corrected normalised coordinates (cell aspect ~2:1)
        scale_y = 2.0 / max(1, rows)
        scale_x = scale_y * 0.5
        cx = (cols - 1) * 0.5
        cy = (rows - 1) * 0.5
        self.nx = [(x - cx) * scale_x for x in range(cols)]
        self.ny = [(y - cy) * scale_y for y in range(rows)]
        self.r_center = [
            [math.hypot(x, y) for x in self.nx]
            for y in self.ny
        ]
        # Start on a rich cyan/violet/magenta aurora band
        self.hue_seed = AURORA_ANCHORS[self.rng.randrange(len(AURORA_ANCHORS))]
        white = rgb(246, 252, 255)
        lut: list[int] = []
        for hi in range(PALETTE_HUES):
            hue = hi * (360.0 / PALETTE_HUES)
            for li in range(PALETTE_LEVELS):
                u = li / (PALETTE_LEVELS - 1)
                sat = 0.90 - 0.24 * max(0.0, (u - 0.62) / 0.38)
                val = 0.24 + 0.76 * (u ** 0.72)
                col = hsv(hue, sat, val)
                if u > 0.74:
                    col = lerp_color(col, white, ((u - 0.74) / 0.26) * 0.58)
                lut.append(col)
        self.lut = lut

    def step(self, dt: float) -> None:
        super().step(dt)
        t = self.time
        cols, rows = self.cols, self.rows
        nx = self.nx
        ny = self.ny
        r_center = self.r_center
        sin = math.sin
        cos = math.cos
        sqrt = math.sqrt

        # Two smoothly orbiting radial wave sources
        sx1 = 0.92 * cos(t * 0.41)
        sy1 = 0.64 * sin(t * 0.55)
        sx2 = -0.86 * sin(t * 0.35 + 1.2)
        sy2 = 0.60 * cos(t * 0.47 + 0.7)

        kx_a = [sin(x * 3.0 + t * 0.92) for x in nx]
        kx_b = [cos(x * 2.1 - t * 0.68) for x in nx]
        ky_a = [cos(y * 3.2 - t * 0.78) for y in ny]
        ky_b = [sin(y * 2.4 + t * 0.64) for y in ny]

        # Slowly drift through luminous hues
        base_hue_idx = ((self.hue_seed + t * 14.0) % 360.0) * (PALETTE_HUES / 360.0)
        hue_span = PALETTE_HUES * 0.40

        t_rad1 = t * 1.48
        t_rad2 = t * 1.18
        t_cent = t * 1.02
        lut = self.lut
        ramp = RAMP
        ramp_max = RAMP_MAX
        n_hues = PALETTE_HUES
        n_lvls = PALETTE_LEVELS
        lvl_scale = n_lvls - 1

        g = self.grid
        g.reset()
        chars = g.chars
        fgs = g.fg

        for y in range(rows):
            py = ny[y]
            dy1 = py - sy1
            dy1_sq = dy1 * dy1
            dy2 = py - sy2
            dy2_sq = dy2 * dy2
            ya = ky_a[y]
            yb = ky_b[y]
            rc_row = r_center[y]
            row_off = y * cols

            for x in range(cols):
                px = nx[x]
                dx1 = px - sx1
                dx2 = px - sx2
                r1 = sqrt(dx1 * dx1 + dy1_sq)
                r2 = sqrt(dx2 * dx2 + dy2_sq)

                w1 = sin(r1 * 5.0 - t_rad1)
                w2 = sin(r2 * 4.3 + t_rad2 + 0.48 * ya)
                w3 = sin((px * 2.3 + py * 2.0) + 0.52 * (kx_a[x] + yb) - t * 0.75)
                w4 = cos(rc_row[x] * 3.4 - t_cent + 0.42 * kx_b[x])

                # Boost combined wave gain so crests genuinely reach luminous peak glyphs
                v = (0.31 * w1 + 0.29 * w2 + 0.23 * w3 + 0.17 * w4) * 1.55
                if v > 1.0:
                    v = 1.0
                elif v < -1.0:
                    v = -1.0

                # Dual-lobe energy: bright positive crests + delicate secondary harmonic ribbons,
                # while zero-crossings carve deep pure-black channels between aurora streams.
                av = v if v >= 0.0 else -v
                if av < 0.26:
                    continue

                norm = (av - 0.26) / 0.74
                # Smooth S-curve gives plush bright cores and crisp dark edges
                shaped = norm * norm * (3.0 - 2.0 * norm)
                # Slightly differentiate positive vs negative wave lobes in brightness
                if v < 0.0:
                    shaped *= 0.86

                glyph_idx = int(shaped * ramp_max + 0.5)
                if glyph_idx < 1:
                    continue

                # Smooth hue shift across lobes and spatial waves
                hue_phase = 0.5 + 0.5 * (0.48 * w1 - 0.34 * w3 + (0.28 if v >= 0.0 else -0.28))
                hi = int(base_hue_idx + hue_phase * hue_span) % n_hues
                li = int(shaped * lvl_scale + 0.5)
                if li >= n_lvls:
                    li = lvl_scale

                i = row_off + x
                chars[i] = ramp[glyph_idx]
                fgs[i] = lut[hi * n_lvls + li]
