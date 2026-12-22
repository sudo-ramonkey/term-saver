"""Fireworks show in truecolour ASCII."""

from __future__ import annotations

import math

from .base import Animation, hsv, lerp_color, rgb, scale_color

ASPECT = 2.0  # character cells are about twice as tall as wide
PALETTE_HUES = (46.0, 190.0, 305.0, 110.0, 24.0, 212.0, 345.0, 58.0)


class FireworksAnimation(Animation):
    name = "fireworks"
    description = "Rockets arc up from the bottom and burst into glittering truecolour fireworks"

    def reset(self) -> None:
        rows = self.rows
        self.g = rows * 0.95
        self.particle_g = rows * 0.36
        self.rockets: list[dict] = []
        self.particles: list[dict] = []
        self.launch_acc = 0.0
        self.next_launch = 0.30 + self.rng.random() * 0.30
        self._launch_rocket()
        self._launch_rocket(delay_frac=0.45)
        self._launch_rocket(delay_frac=0.72)

    def _hue_color(self) -> tuple[int, float]:
        rng = self.rng
        if rng.random() < 0.12:
            hue = 50.0
            return rgb(255, 244, 214), hue
        hue = PALETTE_HUES[rng.randrange(len(PALETTE_HUES))] + (rng.random() * 16.0 - 8.0)
        return hsv(hue, 0.72 + rng.random() * 0.2, 1.0), hue

    def _launch_rocket(self, delay_frac: float = 0.0) -> None:
        rng = self.rng
        cols, rows = self.cols, self.rows
        x = cols * (0.10 + rng.random() * 0.80)
        target_y = rows * (0.10 + rng.random() * 0.32)
        start_y = rows - 1.0
        g = self.g
        if delay_frac > 0.0:
            # start part-way up its arc (used only to stagger the opening salvo)
            y = start_y - (start_y - target_y) * delay_frac
            vy = -math.sqrt(max(1.0, 2.0 * g * (start_y - target_y))) * (1.0 - delay_frac)
        else:
            y = start_y
            vy = -math.sqrt(max(1.0, 2.0 * g * (start_y - target_y)))
        vx = (rng.random() * 2.0 - 1.0) * cols * 0.012
        color, hue = self._hue_color()
        self.rockets.append(
            {
                "x": x,
                "y": y,
                "vx": vx,
                "vy": vy,
                "target_y": target_y,
                "color": color,
                "hue": hue,
                "giant": rng.random() < 0.16,
                "trail": [],
            }
        )

    def _explode(self, rocket: dict) -> None:
        rng = self.rng
        rows = self.rows
        base_speed = rows * (0.74 if rocket["giant"] else 0.56)
        n = rng.randrange(220, 300) if rocket["giant"] else rng.randrange(150, 205)
        hue = rocket["hue"]
        second = (hue + 28.0) % 360.0
        ox = rocket["x"]
        oy = rocket["y"]
        pg = self.particle_g
        for i in range(n):
            angle = rng.random() * math.tau
            if i % 5 == 0:
                # a few slower inner sparks fill the burst
                speed = base_speed * (0.15 + 0.28 * rng.random())
            elif i % 3 == 0:
                speed = base_speed * (0.86 + 0.18 * rng.random())
            else:
                speed = base_speed * (0.45 + 0.45 * rng.random())
            vy = math.sin(angle) * speed
            vx = math.cos(angle) * speed * ASPECT
            life = 1.15 + rng.random() * 1.25
            if rocket["giant"]:
                life *= 1.18
            if rng.random() < 0.24:
                color = hsv(second, 0.72, 1.0)
            else:
                color = hsv(hue + (rng.random() * 14.0 - 7.0), 0.74 + rng.random() * 0.2, 1.0)
            self.particles.append(
                {
                    "x": ox,
                    "y": oy,
                    "vx": vx,
                    "vy": vy,
                    "life": life,
                    "max_life": life,
                    "color": color,
                    "g": pg,
                    "drag": 0.85 + rng.random() * 0.4,
                }
            )

    def step(self, dt: float) -> None:
        super().step(dt)
        if dt > 0.08:
            dt = 0.08
        cols, rows = self.cols, self.rows
        rng = self.rng
        g = self.g

        # launch schedule
        self.launch_acc += dt
        while self.launch_acc >= self.next_launch:
            self.launch_acc -= self.next_launch
            self.next_launch = 0.30 + rng.random() * 0.35
            if len(self.rockets) < 5:
                self._launch_rocket()

        # rockets
        rockets = self.rockets
        alive_rockets = []
        for r in rockets:
            trail = r["trail"]
            trail.append((r["x"], r["y"]))
            if len(trail) > 7:
                del trail[0]
            r["x"] += r["vx"] * dt
            r["y"] += r["vy"] * dt
            r["vy"] += g * dt
            if r["vy"] >= 0.0 or r["y"] <= r["target_y"] or r["y"] < 0.0:
                self._explode(r)
            else:
                alive_rockets.append(r)
        self.rockets = alive_rockets

        # particles
        particles = self.particles
        alive_particles = []
        for p in particles:
            p["life"] -= dt
            if p["life"] <= 0.0:
                continue
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["vy"] += p["g"] * dt
            drag = 1.0 - p["drag"] * dt
            p["vx"] *= drag
            p["vy"] *= drag
            if -2.0 <= p["x"] <= cols + 2.0 and -2.0 <= p["y"] <= rows + 2.0:
                alive_particles.append(p)
        self.particles = alive_particles
        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols, rows = self.cols, self.rows
        chars = g.chars
        fgs = g.fg
        white = rgb(245, 245, 235)

        for p in self.particles:
            frac = p["life"] / p["max_life"]
            if frac > 0.88:
                color = lerp_color(p["color"], white, (frac - 0.88) / 0.12 * 0.8)
            elif frac > 0.55:
                color = p["color"]
            else:
                color = scale_color(p["color"], 0.42 + 0.58 * (frac / 0.55) ** 1.1)
            if frac > 0.66:
                ch = "*"
            elif frac > 0.36:
                ch = "+"
            elif frac > 0.14:
                ch = "·"
            else:
                continue
            x = int(p["x"] + 0.5)
            y = int(p["y"] + 0.5)
            if 0 <= x < cols and 0 <= y < rows:
                i = y * cols + x
                chars[i] = ch
                fgs[i] = color

        for r in self.rockets:
            trail = r["trail"]
            base = r["color"]
            nt = len(trail)
            for k, (tx, ty) in enumerate(trail):
                frac = (k + 1) / (nt + 1)
                color = scale_color(base, 0.32 + 0.55 * frac * frac)
                ch = "·" if frac < 0.55 else "+"
                x = int(tx + 0.5)
                y = int(ty + 0.5)
                if 0 <= x < cols and 0 <= y < rows:
                    i = y * cols + x
                    chars[i] = ch
                    fgs[i] = color
            x = int(r["x"] + 0.5)
            y = int(r["y"] + 0.5)
            if 0 <= x < cols and 0 <= y < rows:
                i = y * cols + x
                chars[i] = "|"
                fgs[i] = lerp_color(base, white, 0.8)
