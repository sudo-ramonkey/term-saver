"""3D warp starfield."""

from __future__ import annotations

from .base import Animation, hsv, lerp_color, rgb, scale_color

Z_MIN = 0.12
Z_FAR = 2.5
TRAIL_DEPTH = 0.22


class StarfieldAnimation(Animation):
    name = "starfield"
    description = "3D warp starfield: streaking stars rush past a vanishing point in blue-white light"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        n = max(420, min(1500, (cols * rows) // 7))
        rng = self.rng
        self.cx = cols * 0.5 - 0.5
        self.cy = rows * 0.5 - 0.5
        self.sy = rows * 0.5
        self.sx = rows * 1.0
        # star = [x, y, z, speed, base_colour]
        stars = []
        for _ in range(n):
            stars.append(self._new_star(random_z=True))
        self.stars = stars

    def _new_star(self, random_z: bool = False) -> list:
        rng = self.rng
        x = (rng.random() * 2.0 - 1.0) * 1.15
        y = (rng.random() * 2.0 - 1.0) * 1.15
        if random_z:
            z = Z_MIN + 0.08 + rng.random() * (Z_FAR - Z_MIN - 0.08)
        else:
            z = Z_FAR + rng.random() * 0.35
        speed = 0.48 + rng.random() * 0.36
        r = rng.random()
        if r < 0.62:
            color = hsv(205.0 + rng.random() * 25.0, 0.22 + rng.random() * 0.2, 1.0)
        elif r < 0.80:
            color = hsv(190.0, 0.65, 1.0)
        elif r < 0.93:
            color = hsv(35.0 + rng.random() * 15.0, 0.45, 1.0)
        else:
            color = hsv(320.0 + rng.random() * 25.0, 0.5, 1.0)
        return [x, y, z, speed, color]

    def step(self, dt: float) -> None:
        super().step(dt)
        if dt > 0.1:
            dt = 0.1
        cols, rows = self.cols, self.rows
        width, height = cols, rows
        cx, cy, sx, sy = self.cx, self.cy, self.sx, self.sy
        rng = self.rng
        stars = self.stars
        g = self.grid
        g.reset()
        chars = g.chars
        fgs = g.fg

        for idx in range(len(stars)):
            star = stars[idx]
            x, y, z, speed, base = star
            z_new = z - speed * dt
            if z_new <= Z_MIN:
                stars[idx] = self._new_star(random_z=False)
                continue
            star[2] = z_new
            inv = 1.0 / z_new
            hx_f = cx + x * inv * sx
            hy_f = cy + y * inv * sy
            hx = int(hx_f)
            hy = int(hy_f)
            if hx < -2 or hx > width + 1 or hy < -2 or hy > height + 1:
                # drifted well off screen; recycle once it is also close to the camera
                if z_new < 0.45:
                    stars[idx] = self._new_star(random_z=False)
                continue

            # brightness falls with distance; near stars are brightest
            k = 1.42 - z_new * 0.48
            if k < 0.42:
                k = 0.42
            elif k > 1.0:
                k = 1.0
            head_color = scale_color(base, k)
            if z_new < 0.72:
                head_color = lerp_color(head_color, rgb(255, 255, 255), (0.72 - z_new) / 0.60 * 0.75)
            if z_new < 0.45:
                head_ch = "*"
            elif z_new < 1.25:
                head_ch = "+"
            else:
                head_ch = "·"

            z_tail = z_new + TRAIL_DEPTH
            tx_f = cx + x / z_tail * sx
            ty_f = cy + y / z_tail * sy
            dx = hx_f - tx_f
            dy = hy_f - ty_f
            if z_new < 2.05:
                steps = int(max(abs(dx), abs(dy)))
                if steps > 64:
                    steps = 64
                if steps >= 1:
                    tail_color = scale_color(base, k * 0.62)
                    step_x = dx / steps
                    step_y = dy / steps
                    px = tx_f
                    py = ty_f
                    for st in range(steps):
                        ix = int(px)
                        iy = int(py)
                        if 0 <= ix < width and 0 <= iy < height:
                            ci = iy * width + ix
                            chars[ci] = "·"
                            fgs[ci] = tail_color
                        px += step_x
                        py += step_y

            if 0 <= hx < width and 0 <= hy < height:
                ci = hy * width + hx
                chars[ci] = head_ch
                fgs[ci] = head_color
