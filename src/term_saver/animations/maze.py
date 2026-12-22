"""Windows 95 style 3D Maze raycaster with procedural textures and autonomous walker."""

from __future__ import annotations

import math
from collections import deque

from .base import BLACK, Animation, lerp_color, rgb, scale_color

RAMP = " .·:-=+*#%@"
RAMP_MAX = len(RAMP) - 1

# Directions: 0=N, 1=E, 2=S, 3=W -> (dx, dy, angle_rad)
CARDINALS = (
    (0, -1, -math.pi * 0.5),
    (1, 0, 0.0),
    (0, 1, math.pi * 0.5),
    (-1, 0, math.pi),
)
DIR_ARROWS = ("▲", "►", "▼", "◄")

# Classic Win95 Maze rotating wall/floor themes:
# (name, wall_a, wall_b, mortar, floor_a, floor_b, ceil_col, accent)
THEMES = (
    (
        "BRICK",
        rgb(228, 86, 52),
        rgb(186, 58, 36),
        rgb(78, 38, 30),
        rgb(52, 74, 118),
        rgb(24, 34, 58),
        rgb(44, 52, 72),
        rgb(76, 224, 255),
    ),
    (
        "STONE",
        rgb(154, 178, 212),
        rgb(112, 134, 168),
        rgb(48, 58, 76),
        rgb(42, 92, 76),
        rgb(20, 44, 38),
        rgb(38, 48, 66),
        rgb(255, 206, 84),
    ),
    (
        "WOOD",
        rgb(218, 148, 68),
        rgb(174, 106, 42),
        rgb(76, 42, 18),
        rgb(86, 72, 118),
        rgb(36, 30, 54),
        rgb(62, 44, 32),
        rgb(112, 248, 176),
    ),
    (
        "CYBER",
        rgb(46, 218, 242),
        rgb(138, 82, 248),
        rgb(18, 52, 86),
        rgb(34, 118, 148),
        rgb(16, 44, 68),
        rgb(52, 28, 96),
        rgb(255, 112, 204),
    ),
)

GOLD_BRIGHT = rgb(255, 244, 152)
GOLD_MID = rgb(255, 192, 46)
GOLD_DARK = rgb(196, 112, 18)


def _angle_diff(target: float, current: float) -> float:
    d = (target - current + math.pi) % math.tau - math.pi
    return d


class MazeAnimation(Animation):
    name = "maze"
    description = "Windows 95 style 3D Maze raycaster: textured brick/stone corridors, glowing trophy goal and live minimap"

    def reset(self) -> None:
        self.theme_idx = 0
        self.maze_size = 15  # odd dimensions: 15x15 cells
        self.zbuf = [99.0] * max(1, self.cols)
        self._build_maze()

    def _build_maze(self) -> None:
        size = self.maze_size
        rng = self.rng
        # 1 = normal wall, 2 = framed poster wall, 0 = corridor
        grid = [[1] * size for _ in range(size)]
        start_x, start_y = 1, 1
        grid[start_y][start_x] = 0
        stack = [(start_x, start_y)]
        while stack:
            cx, cy = stack[-1]
            nbrs = []
            for dx, dy, _ in CARDINALS:
                nx, ny = cx + dx * 2, cy + dy * 2
                if 1 <= nx < size - 1 and 1 <= ny < size - 1 and grid[ny][nx] == 1:
                    nbrs.append((nx, ny, cx + dx, cy + dy))
            if nbrs:
                nx, ny, mx, my = nbrs[rng.randrange(len(nbrs))]
                grid[my][mx] = 0
                grid[ny][nx] = 0
                stack.append((nx, ny))
            else:
                stack.pop()

        # Decorate a few corridor-facing walls with iconic Win95 framed emblems
        for y in range(1, size - 1):
            for x in range(1, size - 1):
                if grid[y][x] == 1 and rng.random() < 0.14:
                    if (
                        grid[y - 1][x] == 0
                        or grid[y + 1][x] == 0
                        or grid[y][x - 1] == 0
                        or grid[y][x + 1] == 0
                    ):
                        grid[y][x] = 2

        # Place the goal trophy at the farthest corridor cell from start (via BFS)
        dist = [[-1] * size for _ in range(size)]
        dist[start_y][start_x] = 0
        q = deque([(start_x, start_y)])
        far_x, far_y, far_d = start_x, start_y, 0
        while q:
            cx, cy = q.popleft()
            d = dist[cy][cx]
            if d > far_d:
                far_x, far_y, far_d = cx, cy, d
            for dx, dy, _ in CARDINALS:
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < size and 0 <= ny < size and grid[ny][nx] == 0 and dist[ny][nx] == -1:
                    dist[ny][nx] = d + 1
                    q.append((nx, ny))

        self.maze = grid
        self.goal = (far_x, far_y)
        self.visited = [[False] * size for _ in range(size)]
        self.visited[start_y][start_x] = True

        # Choose an open initial heading
        init_dir = 1
        for d_idx, (dx, dy, _) in enumerate(CARDINALS):
            if grid[start_y + dy][start_x + dx] == 0:
                init_dir = d_idx
                break

        self.cx = start_x
        self.cy = start_y
        self.dir_idx = init_dir
        self.px = start_x + 0.5
        self.py = start_y + 0.5
        self.angle = CARDINALS[init_dir][2]

        # Walker state machine: "move", "turn", "celebrate", "fade"
        self.walk_state = "decide"
        self.move_from = (self.px, self.py)
        self.move_to = (self.px, self.py)
        self.move_t = 0.0
        self.move_dur = 0.48
        self.turn_from = self.angle
        self.turn_delta = 0.0
        self.turn_t = 0.0
        self.turn_dur = 0.36
        self.bob_phase = 0.0
        self.celebrate_t = 0.0
        self.fade = 1.0
        self.steps_taken = 0

    def _choose_next_action(self) -> None:
        if (self.cx, self.cy) == self.goal:
            self.walk_state = "celebrate"
            self.celebrate_t = 0.0
            return
        # Classic Win95 3D Maze right-hand wall-follower: right -> straight -> left -> back
        grid = self.maze
        for turn in (1, 0, 3, 2):
            nd = (self.dir_idx + turn) % 4
            dx, dy, target_ang = CARDINALS[nd]
            nx, ny = self.cx + dx, self.cy + dy
            if grid[ny][nx] == 0:
                if turn == 0:
                    self.move_from = (self.px, self.py)
                    self.cx, self.cy = nx, ny
                    self.visited[ny][nx] = True
                    self.move_to = (nx + 0.5, ny + 0.5)
                    self.move_t = 0.0
                    self.move_dur = 0.46
                    self.walk_state = "move"
                    self.steps_taken += 1
                else:
                    self.dir_idx = nd
                    self.turn_from = self.angle
                    self.turn_delta = _angle_diff(target_ang, self.angle)
                    self.turn_t = 0.0
                    self.turn_dur = 0.34 if abs(self.turn_delta) < 2.0 else 0.56
                    self.walk_state = "turn"
                return

    def step(self, dt: float) -> None:
        super().step(dt)
        if dt > 0.10:
            dt = 0.10

        if self.walk_state == "decide":
            self._choose_next_action()

        if self.walk_state == "move":
            self.move_t += dt
            self.bob_phase += dt * 11.0
            u = min(1.0, self.move_t / self.move_dur)
            self.px = self.move_from[0] + (self.move_to[0] - self.move_from[0]) * u
            self.py = self.move_from[1] + (self.move_to[1] - self.move_from[1]) * u
            if u >= 1.0:
                self.px, self.py = self.move_to
                self.walk_state = "decide"
                # Immediately advance decision so straight corridors glide seamlessly
                self._choose_next_action()
        elif self.walk_state == "turn":
            self.turn_t += dt
            u = min(1.0, self.turn_t / self.turn_dur)
            # Smooth cubic ease-in-out
            e = u * u * (3.0 - 2.0 * u)
            self.angle = self.turn_from + self.turn_delta * e
            if u >= 1.0:
                self.angle = CARDINALS[self.dir_idx][2]
                # Step straight into the corridor we just turned toward
                dx, dy, _ = CARDINALS[self.dir_idx]
                nx, ny = self.cx + dx, self.cy + dy
                if self.maze[ny][nx] == 0:
                    self.move_from = (self.px, self.py)
                    self.cx, self.cy = nx, ny
                    self.visited[ny][nx] = True
                    self.move_to = (nx + 0.5, ny + 0.5)
                    self.move_t = 0.0
                    self.move_dur = 0.46
                    self.walk_state = "move"
                else:
                    self.walk_state = "decide"
        elif self.walk_state == "celebrate":
            self.celebrate_t += dt
            self.angle += dt * 2.8
            if self.celebrate_t >= 1.4:
                self.walk_state = "fade"
                self.celebrate_t = 0.0
        elif self.walk_state == "fade":
            self.celebrate_t += dt
            self.fade = max(0.0, 1.0 - self.celebrate_t / 0.85)
            if self.celebrate_t >= 1.0:
                self.theme_idx = (self.theme_idx + 1) % len(THEMES)
                self._build_maze()

        self._draw()

    # ------------------------------------------------------------------ rendering
    def _sample_wall(self, theme_id: int, wall_type: int, u: float, v: float,
                     wall_a: int, wall_b: int, mortar: int, accent: int) -> tuple[int, float]:
        """Return (colour, shade_mul) for procedural brick/stone/wood/cyber wall texture."""
        # Framed poster wall (Win95 OpenGL-style emblem!)
        if wall_type == 2 and 0.22 <= u <= 0.78 and 0.20 <= v <= 0.80:
            border = u < 0.27 or u > 0.73 or v < 0.26 or v > 0.74
            if border:
                return GOLD_MID, 1.05
            du = (u - 0.50) * 3.6
            dv = (v - 0.50) * 3.4
            rad = math.hypot(du, dv)
            if abs(rad - 0.55) < 0.13 or (abs(du) < 0.14 and abs(dv) < 0.55):
                return accent, 1.18
            return rgb(16, 28, 52), 0.55

        # Classic Win95 brick/stone/wood/cyber themes with vivid OLED contrast
        if theme_id == 0:
            # Classic Win95 red running-bond brick
            row_f = v * 6.0
            row_i = int(row_f)
            ry = row_f - row_i
            u_shift = (u * 3.0 + (0.5 if (row_i & 1) else 0.0)) % 1.0
            if ry < 0.12 or u_shift < 0.07:
                return mortar, 0.36
            brick_hash = ((row_i * 7 + int(u * 3.0 + (0.5 if (row_i & 1) else 0.0))) * 13) & 3
            col = wall_a if brick_hash != 0 else wall_b
            # Crisp top-edge brick bevel highlight
            bevel = 1.18 if ry < 0.22 else (0.96 + 0.12 * (brick_hash & 1))
            return col, bevel

        if theme_id == 1:
            # Chiseled castle stone blocks
            row_f = v * 4.0
            row_i = int(row_f)
            ry = row_f - row_i
            u_shift = (u * 2.0 + (0.5 if (row_i & 1) else 0.0)) % 1.0
            if ry < 0.10 or u_shift < 0.06:
                return mortar, 0.34
            bevel = 1.22 if (ry < 0.20 or u_shift < 0.12) else 0.96
            col = wall_a if ((row_i + int(u * 2.0)) & 1) == 0 else wall_b
            return col, bevel

        if theme_id == 2:
            # Vertical wood paneling with subtle plank seams & grain
            plank_f = u * 5.0
            plank_i = int(plank_f)
            px = plank_f - plank_i
            if px < 0.08 or v < 0.07 or v > 0.93:
                return mortar, 0.38
            grain = 0.92 + 0.18 * math.sin(v * 14.0 + plank_i * 2.1)
            col = wall_a if (plank_i & 1) == 0 else wall_b
            return col, grain

        # Theme 3: Neon cyber grid panels
        edge = u < 0.07 or u > 0.93 or v < 0.08 or v > 0.92
        if edge:
            return wall_a, 1.30
        mid = abs(v - 0.5) < 0.045 or abs(u - 0.5) < 0.045
        if mid:
            return wall_b, 1.08
        return mortar, 0.40

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols, rows = self.cols, self.rows
        if cols < 4 or rows < 4:
            return
        fade = self.fade
        if fade <= 0.01:
            return

        if len(self.zbuf) != cols:
            self.zbuf = [99.0] * cols
        zbuf = self.zbuf
        chars = g.chars
        fgs = g.fg
        ramp = RAMP
        ramp_max = RAMP_MAX

        theme_id = self.theme_idx
        _, wall_a, wall_b, mortar, floor_a, floor_b, ceil_col, accent = THEMES[theme_id]

        px, py = self.px, self.py
        ang = self.angle
        dir_x = math.cos(ang)
        dir_y = math.sin(ang)
        # Camera plane sized for crisp ~66° horizontal FOV
        fov_scale = 0.68
        plane_x = -dir_y * fov_scale
        plane_y = dir_x * fov_scale

        # Subtle vertical walk bob
        bob = math.sin(self.bob_phase) * 0.45 if self.walk_state == "move" else 0.0
        horizon = rows * 0.5 + bob
        # Compensate for ~2:1 monospace cell aspect so corridors look square, not stretched
        proj_h = rows * 0.96

        maze = self.maze
        msize = self.maze_size
        inv_cols = 2.0 / cols

        # 1. DDA Raycasting pass (walls + perspective floor/ceiling)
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

            hit = 0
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
                if 0 <= map_x < msize and 0 <= map_y < msize:
                    cell = maze[map_y][map_x]
                    if cell > 0:
                        hit = cell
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
            y1 = (rows - 1) if draw_end >= rows else draw_end

            # Distance fog fading smoothly into pure black down deep corridors
            fog = 1.18 / (1.0 + perp * perp * 0.085)
            if fog > 1.0:
                fog = 1.0
            side_mul = 1.0 if side == 0 else 0.78
            base_vis = fog * side_mul * fade
            corner_edge = wall_u < 0.025 or wall_u > 0.975

            # Wall column
            if base_vis >= 0.07 and line_h > 0.5:
                inv_lh = 1.0 / line_h
                for y in range(y0, y1 + 1):
                    v = (y - draw_start) * inv_lh
                    if v < 0.0:
                        v = 0.0
                    elif v > 0.999:
                        v = 0.999
                    base_col, tex_k = self._sample_wall(theme_id, hit, wall_u, v, wall_a, wall_b, mortar, accent)
                    if corner_edge:
                        tex_k *= 0.62
                    lum = base_vis * tex_k
                    if lum < 0.07:
                        continue
                    if lum > 1.0:
                        lum = 1.0
                    gi = int((lum ** 0.84) * ramp_max + 0.5)
                    if gi < 1:
                        continue
                    i = y * cols + x
                    chars[i] = ramp[gi]
                    fgs[i] = scale_color(base_col, 0.40 + 0.60 * lum)

            # Perspective checkerboard floor below wall (rapidly fades to black near horizon)
            for y in range(y1 + 1, rows):
                dy = (y - horizon)
                if dy <= 0.35:
                    continue
                row_dist = (proj_h * 0.5) / dy
                if row_dist > 6.2:
                    continue
                fx = px + ray_x * row_dist
                fy = py + ray_y * row_dist
                checker = (int(math.floor(fx * 2.0)) + int(math.floor(fy * 2.0))) & 1
                f_fog = (1.10 / (1.0 + row_dist * row_dist * 0.28)) * fade
                if f_fog < 0.09:
                    continue
                if f_fog > 1.0:
                    f_fog = 1.0
                col = floor_a if checker == 0 else floor_b
                lum = f_fog * (0.90 if checker == 0 else 0.54)
                gi = int(lum * 6.0 + 0.5)
                if gi < 1:
                    continue
                i = y * cols + x
                chars[i] = ramp[min(6, gi)]
                fgs[i] = scale_color(col, 0.45 + 0.55 * lum)

            # Subtle recessed ceiling grid above wall (very dim for OLED headroom)
            for y in range(0, y0):
                dy = (horizon - y)
                if dy <= 0.35:
                    continue
                row_dist = (proj_h * 0.5) / dy
                if row_dist > 4.2:
                    continue
                cx_w = px + ray_x * row_dist
                cy_w = py + ray_y * row_dist
                gx = cx_w - math.floor(cx_w)
                gy = cy_w - math.floor(cy_w)
                if gx < 0.08 or gy < 0.08:
                    c_fog = (1.0 / (1.0 + row_dist * row_dist * 0.45)) * fade * 0.62
                    if c_fog >= 0.08:
                        i = y * cols + x
                        chars[i] = "·" if c_fog < 0.28 else ":"
                        fgs[i] = scale_color(ceil_col, c_fog)

        # 2. Billboarded glowing spinning golden trophy at the maze exit
        self._draw_goal_trophy(g, px, py, dir_x, dir_y, plane_x, plane_y, horizon, proj_h, fade)

        # 3. Subtle explored minimap in the top-right corner
        if cols >= 68 and rows >= 22:
            self._draw_minimap(g, fade)

    def _draw_goal_trophy(
        self, g, px: float, py: float, dir_x: float, dir_y: float,
        plane_x: float, plane_y: float, horizon: float, proj_h: float, fade: float,
    ) -> None:
        gx = self.goal[0] + 0.5
        gy = self.goal[1] + 0.5
        sx = gx - px
        sy = gy - py
        inv_det = 1.0 / (plane_x * dir_y - dir_x * plane_y)
        tx = inv_det * (dir_y * sx - dir_x * sy)
        ty = inv_det * (-plane_y * sx + plane_x * sy)
        if ty <= 0.18:
            return

        cols, rows = self.cols, self.rows
        screen_x = int((cols * 0.5) * (1.0 + tx / ty))
        spr_h = max(3, int((proj_h * 0.55) / ty))
        spr_w = max(3, int(spr_h * 1.45))
        float_y = math.sin(self.time * 3.8) * (spr_h * 0.14)
        cy = int(horizon + float_y)

        x0 = max(0, screen_x - spr_w // 2)
        x1 = min(cols - 1, screen_x + spr_w // 2)
        y0 = max(0, cy - spr_h // 2)
        y1 = min(rows - 1, cy + spr_h // 2)

        zbuf = self.zbuf
        chars = g.chars
        fgs = g.fg
        t = self.time
        spin = math.cos(t * 2.6)
        # Spinning diamond/octahedron trophy silhouette
        for x in range(x0, x1 + 1):
            if ty >= zbuf[x]:
                continue
            nx = (x - screen_x) / max(1.0, spr_w * 0.5)
            for y in range(y0, y1 + 1):
                ny = (y - cy) / max(1.0, spr_h * 0.5)
                diamond = abs(nx) / max(0.35, 0.55 + 0.45 * abs(spin)) + abs(ny)
                if diamond > 1.0:
                    continue
                shade = 1.0 - diamond * 0.65
                spec = 0.5 + 0.5 * math.sin(t * 5.0 + nx * 3.0 - ny * 2.5)
                if diamond < 0.34:
                    ch = "@"
                    col = lerp_color(GOLD_MID, GOLD_BRIGHT, 0.55 + 0.45 * spec)
                elif diamond < 0.68:
                    ch = "#" if shade > 0.65 else "*"
                    col = lerp_color(GOLD_DARK, GOLD_BRIGHT, shade * 0.85)
                else:
                    ch = "+" if spec > 0.5 else "·"
                    col = GOLD_DARK
                if fade < 1.0:
                    col = scale_color(col, fade)
                i = y * cols + x
                chars[i] = ch
                fgs[i] = col

    def _draw_minimap(self, g, fade: float) -> None:
        size = self.maze_size
        cols, rows = self.cols, self.rows
        # Compact corner minimap (1 col per maze cell, padded from pixel-shift edges)
        ox = cols - size - 3
        oy = 1
        if ox < 2 or oy + size + 1 >= rows:
            return
        wall_col = scale_color(rgb(42, 82, 108), fade)
        path_col = scale_color(rgb(22, 46, 62), fade)
        player_col = scale_color(rgb(112, 255, 212), fade)
        goal_col = scale_color(GOLD_BRIGHT, fade * (0.75 + 0.25 * math.sin(self.time * 6.0)))
        frame_col = scale_color(rgb(34, 68, 92), fade)

        # Subtle frame around minimap
        g.put(ox - 1, oy, "╭", frame_col, BLACK)
        g.put(ox + size, oy, "╮", frame_col, BLACK)
        g.put(ox - 1, oy + size + 1, "╰", frame_col, BLACK)
        g.put(ox + size, oy + size + 1, "╯", frame_col, BLACK)
        for mx in range(size):
            g.put(ox + mx, oy, "─", frame_col, BLACK)
            g.put(ox + mx, oy + size + 1, "─", frame_col, BLACK)
        for my in range(size):
            g.put(ox - 1, oy + 1 + my, "│", frame_col, BLACK)
            g.put(ox + size, oy + 1 + my, "│", frame_col, BLACK)

        maze = self.maze
        visited = self.visited
        gx, gy = self.goal
        for my in range(size):
            for mx in range(size):
                px = ox + mx
                py = oy + 1 + my
                if mx == self.cx and my == self.cy:
                    g.put(px, py, DIR_ARROWS[self.dir_idx], player_col, BLACK)
                elif mx == gx and my == gy:
                    g.put(px, py, "★", goal_col, BLACK)
                elif maze[my][mx] > 0:
                    # Only reveal walls adjacent to visited cells (fog of war!)
                    seen = False
                    for dx, dy, _ in CARDINALS:
                        nx, ny = mx + dx, my + dy
                        if 0 <= nx < size and 0 <= ny < size and visited[ny][nx]:
                            seen = True
                            break
                    if seen:
                        g.put(px, py, "▪", wall_col, BLACK)
                    else:
                        g.put(px, py, " ", BLACK, BLACK)
                elif visited[my][mx]:
                    g.put(px, py, "·", path_col, BLACK)
                else:
                    g.put(px, py, " ", BLACK, BLACK)
