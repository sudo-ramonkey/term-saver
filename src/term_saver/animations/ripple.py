"""Centred ripple pool: damped 2D wave simulation fed by pulses from screen centre."""

from __future__ import annotations

from .base import Animation, lerp_color, rgb

RAMP = " .·:-=+*#%@"
SIM_HZ = 30.0
SIM_DT = 1.0 / SIM_HZ
KX = 0.42
# Vertical coupling compensates for terminal cell shape: one simulation row is
# about 2.6x taller than one column, and each simulation column spans two
# terminal columns, so KY = KX * (2*cell_w/cell_h)^2 gives round rings on screen.
KY = 0.245
DAMP = 0.978
SPLASH_LIFE = 0.2
PULSE_INTERVAL = 1.9
PULSE_STRENGTH = 2.6


class RippleAnimation(Animation):
    name = "ripple"
    description = "Single ripple spreading from the centre of a dark pool, rendered in glowing ASCII"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        self.scols = max(2, (cols + 1) // 2)
        self.srows = max(2, rows)
        self.center_x = max(0, min(self.scols - 1, self.scols // 2))
        self.center_y = max(0, min(self.srows - 1, self.srows // 2))
        stride = self.scols + 2
        self.stride = stride
        size = (self.srows + 2) * stride
        self.u = [0.0] * size
        self.v = [0.0] * size
        self.w = [0.0] * size
        self.sim_acc = 0.0
        self.pulse_acc = 0.0
        self.splash_ttl = 0.0
        # precomputed quantised colour tables (21 levels) for crests and troughs
        pos_lo = rgb(24, 82, 182)
        pos_hi = rgb(78, 214, 255)
        pos_tip = rgb(235, 252, 255)
        neg_lo = rgb(10, 26, 66)
        neg_hi = rgb(32, 92, 188)
        pos_tab = []
        neg_tab = []
        for i in range(21):
            t = i / 20.0
            p = lerp_color(pos_lo, pos_hi, min(1.0, t * 1.55))
            if t > 0.72:
                p = lerp_color(p, pos_tip, min(1.0, (t - 0.72) / 0.28 * 0.9))
            pos_tab.append(p)
            neg_tab.append(lerp_color(neg_lo, neg_hi, t))
        self._pos_tab = pos_tab
        self._neg_tab = neg_tab
        # start with one pulse from the exact centre so the pool is alive immediately
        self._add_centered_pulse(PULSE_STRENGTH)

    def _add_centered_pulse(self, strength: float) -> None:
        sx, sy = self.center_x, self.center_y
        stride = self.stride
        u = self.u
        i = (sy + 1) * stride + (sx + 1)
        u[i] += strength
        s = strength * 0.42
        u[i - 1] += s
        u[i + 1] += s
        u[i - stride] += s
        u[i + stride] += s
        d = strength * 0.16
        u[i - stride - 1] += d
        u[i - stride + 1] += d
        u[i + stride - 1] += d
        u[i + stride + 1] += d
        self.splash_ttl = SPLASH_LIFE

    def _sim_step(self) -> None:
        scols, srows, stride = self.scols, self.srows, self.stride
        u, v, w = self.u, self.v, self.w
        kx, ky, damp = KX, KY, DAMP
        two_kx = 2.0 * kx
        two_ky = 2.0 * ky
        rng = range
        for y in rng(1, srows + 1):
            base = y * stride
            for i in rng(base + 1, base + scols + 1):
                ui = u[i]
                w[i] = (
                    2.0 * ui - v[i]
                    + kx * (u[i - 1] + u[i + 1]) - two_kx * ui
                    + ky * (u[i - stride] + u[i + stride]) - two_ky * ui
                ) * damp
        # sponge layer near the borders so waves are absorbed instead of piling up
        last_row = srows * stride
        prev_row = (srows - 1) * stride
        for x in rng(1, scols + 1):
            w[stride + x] *= 0.88
            w[2 * stride + x] *= 0.95
            w[last_row + x] *= 0.88
            w[prev_row + x] *= 0.95
        for y in rng(1, srows + 1):
            base = y * stride
            w[base + 1] *= 0.88
            w[base + scols] *= 0.88
            if scols > 3:
                w[base + 2] *= 0.95
                w[base + scols - 1] *= 0.95
        self.u, self.v, self.w = w, u, v

    def step(self, dt: float) -> None:
        super().step(dt)
        self.pulse_acc += dt
        while self.pulse_acc >= PULSE_INTERVAL:
            self.pulse_acc -= PULSE_INTERVAL
            self._add_centered_pulse(PULSE_STRENGTH)
        self.sim_acc += dt
        steps = 0
        while self.sim_acc >= SIM_DT and steps < 3:
            self.sim_acc -= SIM_DT
            steps += 1
            self._sim_step()
        if self.sim_acc > SIM_DT:
            self.sim_acc = 0.0
        if self.splash_ttl > 0.0:
            self.splash_ttl = max(0.0, self.splash_ttl - dt)
        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols = self.cols
        scols, srows, stride = self.scols, self.srows, self.stride
        u = self.u
        chars = g.chars
        fgs = g.fg
        ramp = RAMP
        pos_tab = self._pos_tab
        neg_tab = self._neg_tab
        for sy in range(min(srows, self.rows)):
            base = (sy + 1) * stride + 1
            out = sy * cols
            for sx in range(scols):
                outx = sx * 2
                if outx >= cols:
                    break
                v0 = u[base + sx]
                if sx + 1 < scols:
                    v1 = 0.5 * (v0 + u[base + sx + 1])
                else:
                    v1 = v0

                # left sample
                a = v0 if v0 >= 0.0 else -v0
                if a >= 0.035:
                    s = a * 3.8
                    if s > 1.0:
                        s = 1.0
                    level = int(s * 10.0 + 0.5)
                    if level > 10:
                        level = 10
                    if level < 1:
                        level = 1
                    t_idx = int(s * 20.0 + 0.5)
                    if t_idx > 20:
                        t_idx = 20
                    i = out + outx
                    chars[i] = ramp[level]
                    fgs[i] = pos_tab[t_idx] if v0 > 0.0 else neg_tab[t_idx]

                # right sample
                if outx + 1 < cols:
                    b = v1 if v1 >= 0.0 else -v1
                    if b >= 0.035:
                        s = b * 3.8
                        if s > 1.0:
                            s = 1.0
                        level = int(s * 10.0 + 0.5)
                        if level > 10:
                            level = 10
                        if level < 1:
                            level = 1
                        t_idx = int(s * 20.0 + 0.5)
                        if t_idx > 20:
                            t_idx = 20
                        i = out + outx + 1
                        chars[i] = ramp[level]
                        fgs[i] = pos_tab[t_idx] if v1 > 0.0 else neg_tab[t_idx]

        # impact flash, only at the centre
        if self.splash_ttl > 0.0:
            k = max(0.0, self.splash_ttl / SPLASH_LIFE)
            color = lerp_color(rgb(120, 190, 255), rgb(255, 255, 255), k)
            x0 = self.center_x * 2
            sy = self.center_y
            for dx in (0, 1):
                x = x0 + dx
                if 0 <= x < cols and 0 <= sy < self.rows:
                    i = sy * cols + x
                    chars[i] = "•"
                    fgs[i] = color
