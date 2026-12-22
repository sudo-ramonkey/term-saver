"""3D Doom-style terminal raycaster: UAC techbase corridors, patrolling demons and plasma fire."""

from __future__ import annotations

import math

from .base import BLACK, Animation, lerp_color, rgb, scale_color

RAMP = " .·:-=+*#%@"
RAMP_MAX = len(RAMP) - 1

# Hand-crafted E1M1-inspired interconnected 18x18 techbase arena:
# 0 = open floor, 1 = UAC steel, 2 = hazard trim, 3 = hellstone pillar, 4 = UAC terminal wall, 9 = nukage floor
MAP_STR = (
    "111111221111221111",
    "100000000000000001",
    "103000044000000301",
    "100000000000000001",
    "100011000000110001",
    "200010099990010002",
    "200000099990000002",
    "104000099990000401",
    "104000000000000401",
    "100003000000300001",
    "100000000000000001",
    "101100012210001101",
    "101000000000000101",
    "200000000000000002",
    "200030004400030002",
    "100000000000000001",
    "100000000000000001",
    "111111221111221111",
)
MAP_H = len(MAP_STR)
MAP_W = len(MAP_STR[0])

# Smooth patrol waypoints looping through the techbase halls and around pillars
WAYPOINTS = (
    (2.5, 1.5),
    (8.5, 1.5),
    (15.5, 1.5),
    (15.5, 6.5),
    (13.5, 8.5),
    (15.5, 13.5),
    (15.5, 16.2),
    (9.0, 16.2),
    (2.5, 16.2),
    (2.5, 13.5),
    (5.5, 10.5),
    (2.5, 6.5),
)

# Palette colours
STEEL_A = rgb(148, 174, 198)
STEEL_B = rgb(104, 128, 152)
STEEL_SEAM = rgb(48, 64, 82)
HAZARD_YELLOW = rgb(255, 198, 42)
HAZARD_DARK = rgb(68, 58, 44)
HELL_RED = rgb(232, 62, 48)
HELL_GLOW = rgb(255, 148, 46)
HELL_DARK = rgb(92, 26, 24)
TERM_GREEN = rgb(72, 248, 146)
TERM_CYAN = rgb(86, 232, 255)
FLOOR_METAL = rgb(66, 78, 94)
FLOOR_NUKAGE = rgb(54, 238, 102)
CEIL_METAL = rgb(52, 62, 78)

CACO_RED = rgb(236, 48, 56)
CACO_DARK = rgb(148, 22, 34)
CACO_EYE = rgb(92, 255, 124)
CACO_HORN = rgb(228, 206, 168)
SOUL_ORANGE = rgb(255, 144, 32)
SOUL_GOLD = rgb(255, 232, 112)
PLASMA_CORE = rgb(224, 252, 255)
PLASMA_HALO = rgb(52, 212, 255)
FLASH_WHITE = rgb(255, 250, 236)

HUD_LABEL = rgb(128, 86, 72)
HUD_VALUE = rgb(255, 188, 76)
HUD_RED = rgb(242, 72, 64)
GUN_STEEL = rgb(134, 152, 174)
GUN_DARK = rgb(68, 82, 98)
GUN_COIL = rgb(58, 222, 255)


def _angle_diff(target: float, current: float) -> float:
    return (target - current + math.pi) % math.tau - math.pi


class _Demon:
    __slots__ = ("x", "y", "kind", "hp", "max_hp", "hit_flash", "phase", "speed", "strafe_dir")

    def __init__(self, x: float, y: float, kind: str, phase: float, speed: float, strafe_dir: float) -> None:
        self.x = x
        self.y = y
        self.kind = kind  # "caco" or "soul"
        self.max_hp = 3 if kind == "caco" else 2
        self.hp = self.max_hp
        self.hit_flash = 0.0
        self.phase = phase
        self.speed = speed
        self.strafe_dir = strafe_dir


class _Bolt:
    __slots__ = ("x", "y", "vx", "vy", "life", "friendly")

    def __init__(self, x: float, y: float, vx: float, vy: float, friendly: bool = True) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = 1.8
        self.friendly = friendly


class _Burst:
    __slots__ = ("x", "y", "z", "vx", "vy", "vz", "life", "max_life", "color")

    def __init__(self, x: float, y: float, z: float, vx: float, vy: float, vz: float, life: float, color: int) -> None:
        self.x = x
        self.y = y
        self.z = z
        self.vx = vx
        self.vy = vy
        self.vz = vz
        self.life = life
        self.max_life = life
        self.color = color


class DoomAnimation(Animation):
    name = "doom"
    description = "3D Doom-style terminal raycaster: UAC techbase corridors, floating demons, plasma fire and dynamic lighting"

    def reset(self) -> None:
        self.grid_map = [[int(ch) for ch in row] for row in MAP_STR]
        self.zbuf = [99.0] * max(1, self.cols)
        self.px = 2.5
        self.py = 1.5
        self.angle = 0.0
        self.wp_idx = 1
        self.bob_phase = 0.0
        self.recoil = 0.0
        self.muzzle_flash = 0.0
        self.fire_cd = 0.35
        self.kills = 0
        self.demons: list[_Demon] = []
        self.bolts: list[_Bolt] = []
        self.bursts: list[_Burst] = []
        # Populate the arena with roaming Cacodemons & Lost Souls
        for _ in range(6):
            self._spawn_demon(initial=True)

    def _is_wall(self, x: float, y: float) -> bool:
        mx, my = int(x), int(y)
        if mx < 0 or mx >= MAP_W or my < 0 or my >= MAP_H:
            return True
        c = self.grid_map[my][mx]
        return 1 <= c <= 4

    def _has_los(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        dx = x1 - x0
        dy = y1 - y0
        dist = math.hypot(dx, dy)
        if dist < 0.05:
            return True
        steps = max(2, int(dist * 5.0))
        inv = 1.0 / steps
        for k in range(1, steps):
            if self._is_wall(x0 + dx * (k * inv), y0 + dy * (k * inv)):
                return False
        return True

    def _spawn_demon(self, initial: bool = False) -> None:
        rng = self.rng
        for _ in range(80):
            gx = rng.randrange(1, MAP_W - 1)
            gy = rng.randrange(1, MAP_H - 1)
            if self.grid_map[gy][gx] not in (0, 9):
                continue
            cx, cy = gx + 0.5, gy + 0.5
            d_player = math.hypot(cx - self.px, cy - self.py)
            if initial:
                if d_player < 4.0:
                    continue
            else:
                if d_player < 5.5 or self._has_los(self.px, self.py, cx, cy):
                    continue
            if any(math.hypot(cx - d.x, cy - d.y) < 1.8 for d in self.demons):
                continue
            kind = "caco" if rng.random() < 0.62 else "soul"
            speed = (0.85 if kind == "caco" else 1.25) + rng.random() * 0.35
            strafe = 1.0 if rng.random() < 0.5 else -1.0
            self.demons.append(_Demon(cx, cy, kind, rng.random() * math.tau, speed, strafe))
            return

    def _spawn_burst(self, x: float, y: float, kind: str) -> None:
        rng = self.rng
        colors = (CACO_RED, HELL_GLOW, CACO_EYE, FLASH_WHITE) if kind == "caco" else (SOUL_ORANGE, SOUL_GOLD, HELL_RED, FLASH_WHITE)
        for _ in range(16):
            ang = rng.random() * math.tau
            spd = 1.2 + rng.random() * 2.6
            vz = (rng.random() * 2.0 - 0.8) * 1.4
            life = 0.35 + rng.random() * 0.45
            self.bursts.append(
                _Burst(x, y, 0.0, math.cos(ang) * spd, math.sin(ang) * spd, vz, life, colors[rng.randrange(4)])
            )

    def _move_with_slide(self, x: float, y: float, dx: float, dy: float, radius: float = 0.28) -> tuple[float, float]:
        nx = x + dx
        if not (
            self._is_wall(nx + radius, y + radius)
            or self._is_wall(nx + radius, y - radius)
            or self._is_wall(nx - radius, y + radius)
            or self._is_wall(nx - radius, y - radius)
        ):
            x = nx
        ny = y + dy
        if not (
            self._is_wall(x + radius, ny + radius)
            or self._is_wall(x + radius, ny - radius)
            or self._is_wall(x - radius, ny + radius)
            or self._is_wall(x - radius, ny - radius)
        ):
            y = ny
        return x, y

    def step(self, dt: float) -> None:
        super().step(dt)
        if dt > 0.08:
            dt = 0.08

        self.muzzle_flash = max(0.0, self.muzzle_flash - dt * 5.2)
        self.recoil = max(0.0, self.recoil - dt * 6.5)
        self.fire_cd = max(0.0, self.fire_cd - dt)

        # Find nearest visible demon in sight
        target: _Demon | None = None
        best_dist = 9.5
        for d in self.demons:
            dist = math.hypot(d.x - self.px, d.y - self.py)
            if dist < best_dist and self._has_los(self.px, self.py, d.x, d.y):
                best_dist = dist
                target = d

        # Navigation toward waypoint
        wx, wy = WAYPOINTS[self.wp_idx]
        w_dx = wx - self.px
        w_dy = wy - self.py
        w_dist = math.hypot(w_dx, w_dy)
        if w_dist < 0.75:
            self.wp_idx = (self.wp_idx + 1) % len(WAYPOINTS)
            wx, wy = WAYPOINTS[self.wp_idx]
            w_dx = wx - self.px
            w_dy = wy - self.py
            w_dist = max(0.01, math.hypot(w_dx, w_dy))

        move_speed = 2.05 if target is None else 1.25
        if target is not None:
            # Smoothly aim at the spotted demon and strafe slightly like Doomguy
            aim_ang = math.atan2(target.y - self.py, target.x - self.px)
            diff = _angle_diff(aim_ang, self.angle)
            max_turn = 3.8 * dt
            if abs(diff) <= max_turn:
                self.angle = aim_ang
            else:
                self.angle += max_turn if diff > 0.0 else -max_turn

            # Strafe perpendicular to target while keeping comfortable engagement distance
            ux = (target.x - self.px) / max(0.01, best_dist)
            uy = (target.y - self.py) / max(0.01, best_dist)
            strafe = math.sin(self.time * 1.4) * 0.9
            push = 0.55 if best_dist > 4.2 else (-0.65 if best_dist < 2.2 else 0.0)
            mx = (ux * push - uy * strafe) * move_speed * dt
            my = (uy * push + ux * strafe) * move_speed * dt
            self.px, self.py = self._move_with_slide(self.px, self.py, mx, my)
            self.bob_phase += dt * 7.5

            # Fire plasma burst when locked on!
            if abs(diff) < 0.14 and self.fire_cd <= 0.0:
                self.fire_cd = 0.26
                self.muzzle_flash = 1.0
                self.recoil = 1.0
                b_spd = 11.5
                ca, sa = math.cos(self.angle), math.sin(self.angle)
                self.bolts.append(_Bolt(self.px + ca * 0.35, self.py + sa * 0.35, ca * b_spd, sa * b_spd, True))
        else:
            # Smooth patrol glide along waypoints
            walk_ang = math.atan2(w_dy, w_dx)
            diff = _angle_diff(walk_ang, self.angle)
            max_turn = 2.6 * dt
            if abs(diff) <= max_turn:
                self.angle = walk_ang
            else:
                self.angle += max_turn if diff > 0.0 else -max_turn
            mx = (w_dx / w_dist) * move_speed * dt
            my = (w_dy / w_dist) * move_speed * dt
            self.px, self.py = self._move_with_slide(self.px, self.py, mx, my)
            self.bob_phase += dt * 10.5

        # Update demons (gentle hovering drift & combat circling)
        for d in self.demons:
            d.hit_flash = max(0.0, d.hit_flash - dt * 5.0)
            dx = self.px - d.x
            dy = self.py - d.y
            dist = math.hypot(dx, dy)
            if dist > 0.1 and dist < 9.5 and self._has_los(d.x, d.y, self.px, self.py):
                ux, uy = dx / dist, dy / dist
                pull = 0.55 if dist > 2.6 else -0.35
                sway = d.strafe_dir * 0.75 * math.cos(self.time * 1.1 + d.phase)
                d.x, d.y = self._move_with_slide(
                    d.x, d.y, (ux * pull - uy * sway) * d.speed * dt, (uy * pull + ux * sway) * d.speed * dt, 0.30
                )
            else:
                wander_a = self.time * 0.55 + d.phase
                d.x, d.y = self._move_with_slide(
                    d.x, d.y, math.cos(wander_a) * d.speed * 0.5 * dt, math.sin(wander_a) * d.speed * 0.5 * dt, 0.30
                )

        # Update plasma bolts & hit detection
        alive_bolts: list[_Bolt] = []
        for b in self.bolts:
            b.life -= dt
            if b.life <= 0.0:
                continue
            b.x += b.vx * dt
            b.y += b.vy * dt
            if self._is_wall(b.x, b.y):
                self._spawn_burst(b.x - b.vx * dt * 0.5, b.y - b.vy * dt * 0.5, "soul")
                continue
            hit_demon = None
            for d in self.demons:
                if math.hypot(b.x - d.x, b.y - d.y) < 0.48:
                    hit_demon = d
                    break
            if hit_demon is not None:
                hit_demon.hp -= 1
                hit_demon.hit_flash = 1.0
                if hit_demon.hp <= 0:
                    self._spawn_burst(hit_demon.x, hit_demon.y, hit_demon.kind)
                    self.demons.remove(hit_demon)
                    self.kills += 1
                    self._spawn_demon(initial=False)
                continue
            alive_bolts.append(b)
        self.bolts = alive_bolts

        while len(self.demons) < 6:
            self._spawn_demon(initial=False)

        # Update 3D explosion sparks
        alive_bursts: list[_Burst] = []
        for p in self.bursts:
            p.life -= dt
            if p.life <= 0.0:
                continue
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.z += p.vz * dt
            p.vz -= 2.8 * dt
            alive_bursts.append(p)
        self.bursts = alive_bursts

        self._draw()

    # ------------------------------------------------------------------ rendering
    def _sample_wall(self, wall_type: int, u: float, v: float) -> tuple[int, float]:
        if wall_type == 1:
            # UAC ribbed steel panels
            if v < 0.07 or v > 0.93 or u < 0.05 or u > 0.95:
                return STEEL_SEAM, 0.52
            if abs(v - 0.50) < 0.04:
                return STEEL_SEAM, 0.58
            rib = 1.04 if (int(u * 8.0) & 1) == 0 else 0.90
            return (STEEL_A if v < 0.50 else STEEL_B), rib

        if wall_type == 2:
            # Industrial steel with classic yellow-black caution hazard band
            if 0.72 <= v <= 0.88:
                stripe = int((u * 8.0 + v * 6.0)) & 1
                return (HAZARD_YELLOW, 1.12) if stripe == 0 else (HAZARD_DARK, 0.45)
            if v < 0.08 or u < 0.05 or u > 0.95:
                return STEEL_SEAM, 0.50
            return STEEL_A, 0.94

        if wall_type == 3:
            # Hellstone crimson pillar with glowing ember core seam
            if abs(u - 0.5) < 0.08 and 0.18 <= v <= 0.82:
                pulse = 0.95 + 0.25 * math.sin(self.time * 5.0 + v * 8.0)
                return HELL_GLOW, pulse
            row_i = int(v * 5.0)
            ry = (v * 5.0) - row_i
            if ry < 0.11:
                return HELL_DARK, 0.46
            return (HELL_RED if (row_i & 1) == 0 else HELL_DARK), 0.96

        # wall_type == 4: UAC glowing green/cyan tech terminal wall
        if 0.14 <= u <= 0.86 and 0.18 <= v <= 0.72:
            if u < 0.19 or u > 0.81 or v < 0.23 or v > 0.67:
                return STEEL_SEAM, 0.52
            scan = int(v * 14.0 + self.time * 2.5) & 3
            if scan == 0:
                return TERM_CYAN, 1.18
            if scan == 2:
                return TERM_GREEN, 1.05
            return rgb(16, 48, 36), 0.48
        return STEEL_B, 0.82

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols, rows = self.cols, self.rows
        if cols < 8 or rows < 6:
            return

        has_hud = cols >= 44 and rows >= 14
        view_h = rows - 3 if has_hud else rows

        if len(self.zbuf) != cols:
            self.zbuf = [99.0] * cols
        zbuf = self.zbuf
        chars = g.chars
        fgs = g.fg
        ramp = RAMP
        ramp_max = RAMP_MAX

        px, py = self.px, self.py
        ang = self.angle
        dir_x = math.cos(ang)
        dir_y = math.sin(ang)
        fov_scale = 0.72
        plane_x = -dir_y * fov_scale
        plane_y = dir_x * fov_scale

        bob = math.sin(self.bob_phase) * 0.42
        horizon = view_h * 0.5 + bob
        proj_h = view_h * 0.98
        flash = self.muzzle_flash

        gmap = self.grid_map
        inv_cols = 2.0 / cols

        # 1. Raycast walls, industrial floor/nukage, and dim ceiling
        for x in range(cols):
            cam_x = x * inv_cols - 1.0
            ray_x = dir_x + plane_x * cam_x
            ray_y = dir_y + plane_y * cam_x

            map_x = int(px)
            map_y = int(py)
            dd_x = abs(1.0 / ray_x) if ray_x != 0.0 else 1e30
            dd_y = abs(1.0 / ray_y) if ray_y != 0.0 else 1e30

            if ray_x < 0.0:
                step_x = -1
                sd_x = (px - map_x) * dd_x
            else:
                step_x = 1
                sd_x = (map_x + 1.0 - px) * dd_x

            if ray_y < 0.0:
                step_y = -1
                sd_y = (py - map_y) * dd_y
            else:
                step_y = 1
                sd_y = (map_y + 1.0 - py) * dd_y

            hit = 1
            side = 0
            for _ in range(36):
                if sd_x < sd_y:
                    sd_x += dd_x
                    map_x += step_x
                    side = 0
                else:
                    sd_y += dd_y
                    map_y += step_y
                    side = 1
                if 0 <= map_x < MAP_W and 0 <= map_y < MAP_H:
                    c = gmap[map_y][map_x]
                    if 1 <= c <= 4:
                        hit = c
                        break
                else:
                    hit = 1
                    break

            if side == 0:
                perp = sd_x - dd_x
                wall_u = py + perp * ray_y
            else:
                perp = sd_y - dd_y
                wall_u = px + perp * ray_x
            wall_u -= math.floor(wall_u)
            if perp < 0.08:
                perp = 0.08
            zbuf[x] = perp

            line_h = proj_h / perp
            draw_start = int(horizon - line_h * 0.5)
            draw_end = int(horizon + line_h * 0.5)
            y0 = 0 if draw_start < 0 else draw_start
            y1 = (view_h - 1) if draw_end >= view_h else draw_end

            # Distance fog + dynamic muzzle-flash lighting (vivid mid-range, pure black deep halls)
            fog = 1.24 / (1.0 + perp * perp * 0.055)
            if fog > 1.0:
                fog = 1.0
            flash_boost = flash * (0.60 / (1.0 + perp * 0.40))
            side_mul = 1.0 if side == 0 else 0.76
            base_vis = (fog + flash_boost) * side_mul
            corner_edge = wall_u < 0.025 or wall_u > 0.975

            if base_vis >= 0.065 and line_h > 0.5:
                inv_lh = 1.0 / line_h
                for y in range(y0, y1 + 1):
                    v = (y - draw_start) * inv_lh
                    if v < 0.0:
                        v = 0.0
                    elif v > 0.999:
                        v = 0.999
                    base_col, tex_k = self._sample_wall(hit, wall_u, v)
                    if corner_edge:
                        tex_k *= 0.58
                    if flash_boost > 0.08:
                        base_col = lerp_color(base_col, PLASMA_HALO, min(0.38, flash_boost * 0.65))
                    lum = base_vis * tex_k
                    if lum < 0.065:
                        continue
                    if lum > 1.0:
                        lum = 1.0
                    gi = int((lum ** 0.82) * ramp_max + 0.5)
                    if gi < 1:
                        continue
                    i = y * cols + x
                    chars[i] = ramp[gi]
                    fgs[i] = scale_color(base_col, 0.38 + 0.62 * lum)

            # Industrial floor & radioactive glowing green nukage pools
            for y in range(y1 + 1, view_h):
                dy = y - horizon
                if dy <= 0.35:
                    continue
                row_dist = (proj_h * 0.5) / dy
                if row_dist > 7.5:
                    continue
                fx = px + ray_x * row_dist
                fy = py + ray_y * row_dist
                mx = int(math.floor(fx))
                my = int(math.floor(fy))
                is_nukage = 0 <= mx < MAP_W and 0 <= my < MAP_H and gmap[my][mx] == 9
                f_fog = 1.10 / (1.0 + row_dist * row_dist * 0.24)
                if f_fog > 1.0:
                    f_fog = 1.0
                if is_nukage:
                    wave = 0.5 + 0.5 * math.sin(fx * 4.5 + fy * 4.5 - self.time * 4.0)
                    lum = f_fog * (0.72 + 0.28 * wave)
                    if lum >= 0.08:
                        i = y * cols + x
                        chars[i] = "~" if wave > 0.45 else "="
                        fgs[i] = scale_color(FLOOR_NUKAGE, min(1.0, lum * 1.15))
                else:
                    if f_fog < 0.10:
                        continue
                    gx = fx - mx
                    gy = fy - my
                    if gx < 0.07 or gy < 0.07:
                        i = y * cols + x
                        chars[i] = "·" if f_fog < 0.30 else ":"
                        fgs[i] = scale_color(FLOOR_METAL, 0.45 + 0.55 * f_fog)

            # Subtle ceiling ribs close to camera
            for y in range(0, y0):
                dy = horizon - y
                if dy <= 0.35:
                    continue
                row_dist = (proj_h * 0.5) / dy
                if row_dist > 4.0:
                    continue
                cx_w = px + ray_x * row_dist
                cy_w = py + ray_y * row_dist
                if (cx_w - math.floor(cx_w)) < 0.06:
                    c_fog = (1.0 / (1.0 + row_dist * row_dist * 0.48)) * 0.58
                    if c_fog >= 0.08:
                        i = y * cols + x
                        chars[i] = "·"
                        fgs[i] = scale_color(CEIL_METAL, c_fog)

        # 2. Depth-sorted 3D billboard sprites (demons, plasma bolts, explosion bursts)
        inv_det = 1.0 / (plane_x * dir_y - dir_x * plane_y)
        draw_list: list[tuple[float, str, object]] = []
        for d in self.demons:
            dist2 = (d.x - px) ** 2 + (d.y - py) ** 2
            draw_list.append((dist2, "demon", d))
        for b in self.bolts:
            dist2 = (b.x - px) ** 2 + (b.y - py) ** 2
            draw_list.append((dist2, "bolt", b))
        for p in self.bursts:
            dist2 = (p.x - px) ** 2 + (p.y - py) ** 2
            draw_list.append((dist2, "burst", p))
        draw_list.sort(key=lambda item: item[0], reverse=True)

        for _, kind, obj in draw_list:
            if kind == "demon":
                self._draw_demon(g, obj, px, py, dir_x, dir_y, plane_x, plane_y, inv_det, horizon, proj_h, view_h)
            elif kind == "bolt":
                self._draw_bolt(g, obj, px, py, dir_x, dir_y, plane_x, plane_y, inv_det, horizon, proj_h, view_h)
            else:
                self._draw_burst(g, obj, px, py, dir_x, dir_y, plane_x, plane_y, inv_det, horizon, proj_h, view_h)

        # 3. Subtle reticle + centred first-person plasma rifle + muzzle flare
        if cols >= 32 and view_h >= 12:
            rx, ry = cols // 2, view_h // 2
            ret_col = PLASMA_CORE if self.muzzle_flash > 0.2 else rgb(78, 128, 148)
            g.put(rx, ry, "+", ret_col, BLACK)
            self._draw_weapon(g, view_h)

        # 4. Minimal retro Doom telemetry footer
        if has_hud:
            self._draw_hud(g, rows - 2)

    def _draw_demon(
        self, g, d: _Demon, px: float, py: float, dir_x: float, dir_y: float,
        plane_x: float, plane_y: float, inv_det: float, horizon: float, proj_h: float, view_h: int,
    ) -> None:
        sx = d.x - px
        sy = d.y - py
        tx = inv_det * (dir_y * sx - dir_x * sy)
        ty = inv_det * (-plane_y * sx + plane_x * sy)
        if ty <= 0.20:
            return
        cols = self.cols
        screen_x = int((cols * 0.5) * (1.0 + tx / ty))
        scale = 0.68 if d.kind == "caco" else 0.48
        spr_h = max(3, int((proj_h * scale) / ty))
        spr_w = max(4, int(spr_h * 1.85))
        hover = math.sin(self.time * 3.4 + d.phase) * (spr_h * 0.14)
        cy = int(horizon - spr_h * 0.06 + hover)

        x0 = max(0, screen_x - spr_w // 2)
        x1 = min(cols - 1, screen_x + spr_w // 2)
        y0 = max(0, cy - spr_h // 2)
        y1 = min(view_h - 1, cy + spr_h // 2)

        fog = 1.0 / (1.0 + ty * ty * 0.08)
        zbuf = self.zbuf
        chars = g.chars
        fgs = g.fg
        flash = d.hit_flash

        for x in range(x0, x1 + 1):
            if ty >= zbuf[x]:
                continue
            nx = (x - screen_x) / max(1.0, spr_w * 0.5)
            for y in range(y0, y1 + 1):
                ny = (y - cy) / max(1.0, spr_h * 0.5)
                r2 = nx * nx + ny * ny

                if d.kind == "caco":
                    # Iconic Cacodemon: horned crimson sphere, bright green eye, wide fanged maw
                    horn = (ny < -0.58 and 0.35 < abs(nx) < 0.78 and abs(nx) - (-ny - 0.58) * 0.85 < 0.55)
                    if not horn and r2 > 1.0:
                        continue
                    if horn:
                        ch = "^" if ny < -0.78 else "#"
                        col = CACO_HORN
                    elif abs(nx) < 0.24 and -0.42 < ny < -0.04:
                        # Glowing cyclops emerald eye!
                        ch = "@" if (nx * nx + (ny + 0.23) ** 2) < 0.018 else "O"
                        col = CACO_EYE
                    elif abs(nx) < 0.52 and 0.18 < ny < 0.58:
                        # Snarling mouth with fangs
                        if ny < 0.30 and (int((nx + 0.5) * 8.0) & 1) == 0:
                            ch = "v"
                            col = CACO_HORN
                        else:
                            ch = "=" if ny > 0.44 else "·"
                            col = rgb(36, 10, 20)
                    else:
                        shade = max(0.2, 1.0 - r2 * 0.62 - nx * 0.18)
                        ch = "@" if shade > 0.78 else ("#" if shade > 0.55 else ("*" if shade > 0.35 else "+"))
                        col = lerp_color(CACO_DARK, CACO_RED, shade)
                else:
                    # Fiery Lost Soul: glowing skull wrapped in flickering orange-gold flames
                    flame_r = 1.0 + 0.22 * math.sin(self.time * 12.0 + nx * 5.0 - ny * 4.0)
                    if r2 > flame_r:
                        continue
                    if r2 < 0.58:
                        if 0.12 < abs(nx) < 0.38 and -0.25 < ny < 0.08:
                            ch = "@"
                            col = CACO_RED
                        elif abs(nx) < 0.30 and 0.20 < ny < 0.44:
                            ch = "w"
                            col = HELL_DARK
                        else:
                            ch = "#" if r2 < 0.35 else "*"
                            col = SOUL_GOLD
                    else:
                        ch = "^" if ny < 0.0 else "+"
                        col = lerp_color(HELL_RED, SOUL_ORANGE, max(0.0, 1.0 - (r2 - 0.58) / 0.6))

                if flash > 0.05:
                    col = lerp_color(col, FLASH_WHITE, min(1.0, flash * 0.85))
                col = scale_color(col, min(1.0, 0.25 + 0.75 * fog))
                i = y * cols + x
                chars[i] = ch
                fgs[i] = col

    def _draw_bolt(
        self, g, b: _Bolt, px: float, py: float, dir_x: float, dir_y: float,
        plane_x: float, plane_y: float, inv_det: float, horizon: float, proj_h: float, view_h: int,
    ) -> None:
        sx = b.x - px
        sy = b.y - py
        tx = inv_det * (dir_y * sx - dir_x * sy)
        ty = inv_det * (-plane_y * sx + plane_x * sy)
        if ty <= 0.16:
            return
        cols = self.cols
        screen_x = int((cols * 0.5) * (1.0 + tx / ty))
        rad_y = max(1, int((proj_h * 0.12) / ty))
        rad_x = max(1, int(rad_y * 1.8))
        cy = int(horizon + rad_y * 0.3)
        zbuf = self.zbuf
        chars = g.chars
        fgs = g.fg
        for x in range(max(0, screen_x - rad_x), min(cols, screen_x + rad_x + 1)):
            if ty >= zbuf[x]:
                continue
            nx = (x - screen_x) / max(1.0, float(rad_x))
            for y in range(max(0, cy - rad_y), min(view_h, cy + rad_y + 1)):
                ny = (y - cy) / max(1.0, float(rad_y))
                d2 = nx * nx + ny * ny
                if d2 > 1.0:
                    continue
                i = y * cols + x
                if d2 < 0.35:
                    chars[i] = "@"
                    fgs[i] = PLASMA_CORE
                else:
                    chars[i] = "*" if d2 < 0.7 else "+"
                    fgs[i] = PLASMA_HALO

    def _draw_burst(
        self, g, p: _Burst, px: float, py: float, dir_x: float, dir_y: float,
        plane_x: float, plane_y: float, inv_det: float, horizon: float, proj_h: float, view_h: int,
    ) -> None:
        sx = p.x - px
        sy = p.y - py
        tx = inv_det * (dir_y * sx - dir_x * sy)
        ty = inv_det * (-plane_y * sx + plane_x * sy)
        if ty <= 0.16:
            return
        cols = self.cols
        screen_x = int((cols * 0.5) * (1.0 + tx / ty))
        if not (0 <= screen_x < cols) or ty >= self.zbuf[screen_x]:
            return
        screen_y = int(horizon - (p.z * proj_h * 0.42) / ty)
        if not (0 <= screen_y < view_h):
            return
        frac = p.life / p.max_life
        ch = "*" if frac > 0.6 else ("+" if frac > 0.3 else "·")
        i = screen_y * cols + screen_x
        g.chars[i] = ch
        g.fg[i] = scale_color(p.color, 0.35 + 0.65 * frac)

    def _draw_weapon(self, g, view_h: int) -> None:
        """Draw a classic centred Doom-style plasma rifle barrel with bob & recoil."""
        cols = self.cols
        sway_x = int(round(math.cos(self.bob_phase * 0.5) * 1.5))
        sway_y = int(round(abs(math.sin(self.bob_phase * 0.5)) * 0.6 + self.recoil * 1.1))
        cx = cols // 2 + sway_x
        base_y = view_h - 1 + min(1, sway_y)

        # Compact sleek ASCII plasma rifle (6 rows tall)
        gun_art = (
            "    ╭═╦═╮    ",
            "   ╭╝░║░╚╮   ",
            "  ╭╝══╬══╚╮  ",
            " ╭╝▓▓▓╬▓▓▓╚╮ ",
            "╭╝░░░░╬░░░░╚╮",
            "║▓▓▓▓▓╬▓▓▓▓▓║",
        )
        # Muzzle flash bloom right above the barrel when firing!
        if self.muzzle_flash > 0.25:
            my = base_y - len(gun_art)
            flash_k = self.muzzle_flash
            flare = (
                "    *   *    ",
                "  * + @ + *  ",
                "    + @ +    ",
            )
            for r_idx, line in enumerate(flare):
                yy = my - len(flare) + 1 + r_idx
                if not (0 <= yy < view_h):
                    continue
                ox = cx - len(line) // 2
                for k, ch in enumerate(line):
                    if ch == " ":
                        continue
                    xx = ox + k
                    if 0 <= xx < cols:
                        col = PLASMA_CORE if ch == "@" else scale_color(PLASMA_HALO, flash_k)
                        g.put(xx, yy, ch, col, BLACK)

        coil_pulse = 0.72 + 0.28 * math.sin(self.time * 8.0)
        coil_col = lerp_color(GUN_COIL, PLASMA_CORE, self.muzzle_flash * 0.75)
        coil_col = scale_color(coil_col, coil_pulse)
        for r_idx, line in enumerate(gun_art):
            yy = base_y - len(gun_art) + 1 + r_idx
            if not (0 <= yy < view_h):
                continue
            ox = cx - len(line) // 2
            for k, ch in enumerate(line):
                if ch == " ":
                    continue
                xx = ox + k
                if not (0 <= xx < cols):
                    continue
                if ch in ("║", "╦", "╬", "░"):
                    col = coil_col if ch in ("║", "╦", "╬") else scale_color(GUN_COIL, 0.55)
                elif ch == "▓":
                    col = GUN_DARK
                else:
                    col = lerp_color(GUN_STEEL, PLASMA_HALO, self.muzzle_flash * 0.35)
                g.put(xx, yy, ch, col, BLACK)

    def _draw_hud(self, g, y: int) -> None:
        cols = self.cols
        x0 = 2
        x1 = cols - 3
        if y < 0 or y >= self.rows or x0 >= x1:
            return
        # Subtle separator rule above HUD
        rule_y = y - 1
        if rule_y >= 0:
            rule_col = rgb(58, 30, 32)
            for xx in range(x0, x1 + 1):
                g.put(xx, rule_y, "─", rule_col, BLACK)

        left = "◆ UAC E1M1"
        for k, ch in enumerate(left):
            if x0 + k <= x1:
                g.put(x0 + k, y, ch, HUD_RED if k == 0 else HUD_VALUE, BLACK)

        right_items = (
            ("HP ", "100", HUD_VALUE),
            ("  ARMOR ", "100", HUD_VALUE),
            ("  PLASMA ", "∞", GUN_COIL),
            ("  KILLS ", f"{self.kills:03d}", HUD_RED),
        )
        total_len = sum(len(a) + len(b) for a, b, _ in right_items)
        rx = x1 - total_len + 1
        if rx > x0 + len(left) + 2:
            cx = rx
            for lbl, val, vcol in right_items:
                for ch in lbl:
                    g.put(cx, y, ch, HUD_LABEL, BLACK)
                    cx += 1
                for ch in val:
                    g.put(cx, y, ch, vcol, BLACK)
                    cx += 1
