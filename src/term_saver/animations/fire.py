"""Organic roaring fire with smooth licking flames and drifting glowing embers."""

from __future__ import annotations

import math

from .base import Animation, lerp_color, rgb, scale_color

SIM_HZ = 28.0
SIM_DT = 1.0 / SIM_HZ
# Vertical / spark-like density ramp without horizontal dashes (prevents flat stripe bands)
RAMP = " .·'^:*+x#%@"
RAMP_MAX = len(RAMP) - 1
PALETTE_SIZE = 64

STOPS = (
    (0.00, rgb(0, 0, 0)),
    (0.08, rgb(104, 14, 4)),
    (0.22, rgb(214, 38, 6)),
    (0.42, rgb(252, 102, 12)),
    (0.64, rgb(255, 178, 28)),
    (0.82, rgb(255, 232, 96)),
    (1.00, rgb(255, 254, 236)),
)


def _build_palette() -> list[int]:
    pal: list[int] = []
    for i in range(PALETTE_SIZE):
        u = i / (PALETTE_SIZE - 1)
        col = STOPS[-1][1]
        for k in range(len(STOPS) - 1):
            u0, c0 = STOPS[k]
            u1, c1 = STOPS[k + 1]
            if u0 <= u <= u1:
                t = (u - u0) / (u1 - u0) if u1 > u0 else 0.0
                col = lerp_color(c0, c1, t)
                break
        pal.append(col)
    return pal


PALETTE = _build_palette()
EMBER_HOT = rgb(255, 244, 168)
EMBER_MID = rgb(255, 148, 32)
EMBER_DIM = rgb(196, 44, 10)


class FireAnimation(Animation):
    name = "fire"
    description = "Organic roaring fire with smooth rising tongues of flame and drifting glowing embers"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        self.stride = cols + 2
        # Two hidden rows below the visible bottom smooth the coal bed
        self.sim_rows = rows + 2
        self.heat = [0.0] * (self.sim_rows * self.stride)
        self.buf = [0.0] * (self.sim_rows * self.stride)
        self.acc = 0.0
        self.sim_t = 0.0
        self.wind = 0.0
        self.embers: list[list[float]] = []
        self.max_embers = max(28, min(80, cols // 2))
        # Height-adaptive cooling keeps roaring golden cores tall and leaves dark sky for embers
        self.base_cool = 1.12 / max(12.0, float(rows))
        for _ in range(max(24, int(rows * 0.75))):
            self._sim_step()

    def _sim_step(self) -> None:
        cols = self.cols
        sim_rows = self.sim_rows
        stride = self.stride
        heat = self.heat
        buf = self.buf
        rng = self.rng
        rnd = rng.random
        sin = math.sin

        self.sim_t += SIM_DT
        t = self.sim_t
        wind = 0.45 * sin(t * 0.65) + 0.25 * sin(t * 1.52 + 0.8)
        self.wind = wind

        # Dynamic coal bed with distinct roaring hotspots and cooler valleys so
        # dramatic, sculpted tongues of flame dance across the screen.
        bottom = (sim_rows - 1) * stride
        inv_c = 1.0 / max(1, cols)
        for x in range(1, cols + 1):
            u = (x - 1) * inv_c
            w1 = 0.5 + 0.5 * sin(u * 17.0 + t * 2.1)
            w2 = 0.5 + 0.5 * sin(u * 29.0 - t * 3.2 + 1.1)
            w3 = 0.5 + 0.5 * sin(u * 9.5 + t * 0.9 - 0.7)
            # Strong contrast between roaring pillars and dipping troughs
            pillar = 0.38 + 0.42 * (w1 * 0.65 + w3 * 0.35) + 0.30 * (w1 * w2)
            val = pillar * (0.88 + 0.22 * rnd())
            if val > 1.0:
                val = 1.0
            buf[bottom + x] = val

        # Slight upward-biased diffusion kernel keeps flame cores hot and tall
        w_l = 0.19 + 0.08 * wind
        w_r = 0.19 - 0.08 * wind
        w_c = 0.42
        w_d = 0.20
        base_cool = self.base_cool

        for y in range(sim_rows - 2, -1, -1):
            row = y * stride
            below = row + stride
            below2 = below + stride if y + 2 < sim_rows else below
            height_frac = 1.0 - (y / max(1, sim_rows - 1))
            # Gentle cooling near the base (hot golden body), faster taper high up
            cool_hi = base_cool * (0.42 + 1.45 * (height_frac * height_frac))
            for x in range(1, cols + 1):
                h = (
                    w_l * heat[below + x - 1]
                    + w_c * heat[below + x]
                    + w_r * heat[below + x + 1]
                    + w_d * heat[below2 + x]
                )
                turb = 0.40 + 1.15 * rnd()
                # Occasional flame-lick updrafts keep rising tips lively
                if 0.25 < h < 0.85 and rnd() < 0.11:
                    turb *= 0.18
                nh = h - cool_hi * turb
                buf[row + x] = nh if nh > 0.0 else 0.0

        for y in range(sim_rows):
            row = y * stride
            buf[row] = 0.0
            buf[row + cols + 1] = 0.0

        self.heat, self.buf = buf, heat

    def _update_embers(self, dt: float) -> None:
        cols, rows = self.cols, self.rows
        rng = self.rng
        heat = self.heat
        stride = self.stride
        wind = self.wind

        spawn_tries = 3 if len(self.embers) < self.max_embers else 0
        for _ in range(spawn_tries):
            if rng.random() > 0.52:
                continue
            sx = rng.randrange(cols)
            spawn_y = -1
            for y in range(max(1, rows // 6), rows - 2):
                if heat[y * stride + sx + 1] >= 0.30:
                    spawn_y = y
                    break
            if spawn_y >= 1:
                life = 0.95 + rng.random() * 1.55
                vy = -(rows * (0.22 + rng.random() * 0.26))
                vx = wind * 9.0 + (rng.random() * 2.0 - 1.0) * 5.0
                phase = rng.random() * math.tau
                self.embers.append([float(sx), float(spawn_y), vx, vy, life, life, phase])

        alive: list[list[float]] = []
        t = self.time
        sin = math.sin
        for e in self.embers:
            e[4] -= dt
            if e[4] <= 0.0:
                continue
            swirl = sin(t * 4.4 + e[6]) * 5.0 + wind * 7.5
            e[0] += (e[2] + swirl) * dt
            e[1] += e[3] * dt
            e[3] *= 1.0 - 0.16 * dt
            if -1.0 <= e[0] <= cols and e[1] >= -1.0:
                alive.append(e)
        self.embers = alive

    def step(self, dt: float) -> None:
        super().step(dt)
        if dt > 0.10:
            dt = 0.10
        self.acc += dt
        ticks = 0
        while self.acc >= SIM_DT and ticks < 3:
            self.acc -= SIM_DT
            ticks += 1
            self._sim_step()
        if self.acc > SIM_DT:
            self.acc = 0.0
        self._update_embers(dt)
        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols, rows, stride = self.cols, self.rows, self.stride
        heat = self.heat
        chars = g.chars
        fgs = g.fg
        palette = PALETTE
        pal_max = PALETTE_SIZE - 1
        ramp = RAMP
        ramp_max = RAMP_MAX
        t = self.time
        sin = math.sin

        for y in range(rows):
            hrow = y * stride + 1
            out = y * cols
            for x in range(cols):
                h = heat[hrow + x]
                if h < 0.065:
                    continue
                shimmer = 0.035 * sin(t * 12.0 + x * 0.85 - y * 1.4)
                # Lift gamma slightly so mid-flames glow vivid orange-gold instead of dull brown
                v = (h + shimmer) ** 0.86
                if v < 0.065:
                    continue
                if v > 1.0:
                    v = 1.0
                gi = int(v * ramp_max + 0.5)
                if gi < 1:
                    continue
                pi = int(v * pal_max + 0.5)
                if pi > pal_max:
                    pi = pal_max
                i = out + x
                chars[i] = ramp[gi]
                fgs[i] = palette[pi]

        # Drifting embers floating high into the black upper sky
        for e in self.embers:
            ex = int(e[0] + 0.5)
            ey = int(e[1] + 0.5)
            if not (0 <= ex < cols and 0 <= ey < rows):
                continue
            frac = e[4] / e[5]
            twinkle = 0.74 + 0.26 * sin(t * 18.0 + e[6])
            if frac > 0.62:
                ch = "*" if twinkle > 0.84 else "+"
                col = lerp_color(EMBER_MID, EMBER_HOT, (frac - 0.62) / 0.38)
            elif frac > 0.28:
                ch = "+" if frac > 0.45 else "·"
                col = lerp_color(EMBER_DIM, EMBER_MID, (frac - 0.28) / 0.34)
            else:
                ch = "·"
                col = scale_color(EMBER_DIM, frac / 0.28)
            col = scale_color(col, twinkle)
            if heat[ey * stride + ex + 1] < 0.42:
                i = ey * cols + ex
                chars[i] = ch
                fgs[i] = col
