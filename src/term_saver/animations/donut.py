"""Rotating 3D torus rendered with truecolour ASCII shading."""

from __future__ import annotations

import math

from .base import Animation, hsv

RAMP = ".,-~:;=!*#$@"
LIGHT = (-0.30, -0.45, 0.84)
K2 = 5.2


class DonutAnimation(Animation):
    name = "donut"
    description = "Spinning 3D torus with rainbow surface shading and specular highlights"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        n = cols * rows
        self.angle_a = 0.35
        self.angle_b = 0.0
        # sampling density scales with terminal height so the surface has no holes
        nt = max(72, int(rows * 3.5))
        np_ = max(90, int(rows * 2.75))
        samples = []
        R1, R2 = 1.0, 2.0
        for i in range(nt):
            theta = 2.0 * math.pi * i / nt
            ct, st = math.cos(theta), math.sin(theta)
            rr = R2 + R1 * ct
            for j in range(np_):
                phi = 2.0 * math.pi * j / np_
                cp, sp = math.cos(phi), math.sin(phi)
                px = rr * cp
                py = R1 * st
                pz = rr * sp
                nx = ct * cp
                ny = st
                nz = ct * sp
                hue_idx = (j * 64 // np_) & 63
                samples.append((px, py, pz, nx, ny, nz, hue_idx))
        self.samples = samples
        # brightness / hue palette: 64 hues x 32 levels
        self.palette = []
        for h_i in range(64):
            hue = h_i * 360.0 / 64.0
            for lvl in range(32):
                t = lvl / 31.0
                sat = 0.9 * (1.0 - 0.85 * max(0.0, (t - 0.7) / 0.3))
                val = 0.16 + 0.84 * t
                self.palette.append(hsv(hue, sat, val))
        self.zbuf = [0.0] * n
        self.val_buf = [-1] * n
        self.touched: list[int] = []
        # projection scale: roughly preserves pixel aspect for ~0.5 cell width/height ratio
        self.scale = rows * 0.80
        self.cx = cols * 0.5 - 0.5
        self.cy = rows * 0.5 - 0.5

    def step(self, dt: float) -> None:
        super().step(dt)
        self.angle_a += dt * 0.68
        self.angle_b += dt * 0.42
        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols, rows = self.cols, self.rows
        zbuf, val_buf, touched = self.zbuf, self.val_buf, self.touched
        for i in touched:
            zbuf[i] = 0.0
            val_buf[i] = -1
        touched.clear()

        ca, sa = math.cos(self.angle_a), math.sin(self.angle_a)
        cb, sb = math.cos(self.angle_b), math.sin(self.angle_b)
        m00 = cb
        m01 = -sb * ca
        m02 = sb * sa
        m10 = sb
        m11 = cb * ca
        m12 = -cb * sa
        # m20 = 0, m21 = sa, m22 = ca
        lx, ly, lz = LIGHT
        lox = cb * lx + sb * ly
        loy = -sb * ca * lx + cb * ca * ly + sa * lz
        loz = sb * sa * lx - cb * sa * ly + ca * lz

        scale_x = self.scale * 2.0
        scale_y = self.scale
        cx = self.cx
        cy = self.cy
        width = cols
        height = rows
        hue_shift = int(self.time * 5.0) & 63

        for px, py, pz, nx, ny, nz, hue_idx in self.samples:
            X = m00 * px + m01 * py + m02 * pz
            Y = m10 * px + m11 * py + m12 * pz
            Z = sa * py + ca * pz
            inv = 1.0 / (K2 - Z)
            sx = int(cx + X * inv * scale_x)
            if sx < 0 or sx >= width:
                continue
            sy = int(cy + Y * inv * scale_y)
            if sy < 0 or sy >= height:
                continue
            i = sy * width + sx
            if inv <= zbuf[i]:
                continue
            if val_buf[i] == -1:
                touched.append(i)
            zbuf[i] = inv

            # diffuse + specular from the normal in object space against the rotated light
            dot = nx * lox + ny * loy + nz * loz
            if dot < 0.0:
                dot = 0.0
            bright = 0.14 + 0.86 * (0.45 * dot + 0.55 * dot * dot)
            if bright > 1.0:
                bright = 1.0
            lvl = int(bright * 31.0 + 0.5)
            if lvl > 31:
                lvl = 31
            h = (hue_idx + hue_shift) & 63
            val_buf[i] = (h << 5) | lvl

        chars = g.chars
        fgs = g.fg
        palette = self.palette
        ramp = RAMP
        for i in touched:
            v = val_buf[i]
            lvl = v & 31
            chars[i] = ramp[min(11, lvl * 12 // 32)]
            fgs[i] = palette[v]
