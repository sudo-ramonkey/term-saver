"""Windows 95 style 3D pipes growing on a grid."""

from __future__ import annotations

import math

from .base import BLACK, Animation, hsv, lerp_color, rgb, scale_color

N, E, S, W = 1, 2, 4, 8
# direction index 0=N, 1=E, 2=S, 3=W -> (dx, dy, bit, opposite bit)
DIRS = ((0, -1, N, S), (1, 0, E, W), (0, 1, S, N), (-1, 0, W, E))

BOX_CHARS = [
    " ",  # 0
    "╵",  # 1  N
    "╶",  # 2  E
    "╚",  # 3  N+E
    "╷",  # 4  S
    "║",  # 5  N+S
    "╔",  # 6  E+S
    "╠",  # 7  N+E+S
    "╴",  # 8  W
    "╝",  # 9  N+W
    "═",  # 10 E+W
    "╩",  # 11 N+E+W
    "╗",  # 12 S+W
    "╣",  # 13 N+S+W
    "╦",  # 14 E+S+W
    "╬",  # 15 N+E+S+W
]
BITCOUNT = [bin(m).count("1") for m in range(16)]


class _Piece:
    __slots__ = ("x", "y", "dir", "started", "done", "speed", "acc", "color", "length")

    def __init__(self, x: int, y: int, direction: int, speed: float, color: int) -> None:
        self.x = x
        self.y = y
        self.dir = direction
        self.started = False
        self.done = False
        self.speed = speed
        self.acc = 0.0
        self.color = color
        self.length = 0


class PipesAnimation(Animation):
    name = "pipes"
    description = "3D pipes grow, branch and join across the screen with glowing teal highlights, then fade and rebuild"

    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        n = cols * rows
        self.masks = [0] * n
        self.colors = [0] * n
        self.reserved: set[int] = set()
        self.filled = 0
        self.target = int(n * 0.62)
        self.pieces: list[_Piece] = []
        self.phase = "grow"
        self.grow_time = 0.0
        self.fade_t = 0.0
        self.gap_left = 0.0
        self.spawn_acc = 0.0
        self.max_active = max(5, min(18, n // 550 + 6))
        self.fade_total = 1.8
        self.max_grow_time = 26.0
        for _ in range(5):
            self._spawn_piece()

    def _spawn_piece(self) -> None:
        cols, rows, masks = self.cols, self.rows, self.masks
        reserved = self.reserved
        for _ in range(80):
            idx = self.rng.randrange(len(masks))
            if masks[idx] != 0 or idx in reserved:
                continue
            x = idx % cols
            y = idx // cols
            direction = self.rng.randrange(4)
            speed = 32.0 + self.rng.random() * 20.0
            hue = 168.0 + self.rng.random() * 30.0
            color = hsv(hue, 0.72 + self.rng.random() * 0.16, 0.9 + self.rng.random() * 0.1)
            reserved.add(idx)
            self.pieces.append(_Piece(x, y, direction, speed, color))
            return

    def _step_piece(self, p: _Piece) -> None:
        cols, rows, masks, colors = self.cols, self.rows, self.masks, self.colors
        reserved = self.reserved
        head = p.y * cols + p.x
        if not p.started:
            reserved.discard(head)
            first = p.dir
            for d in (first, (first + 1) % 4, (first + 3) % 4, (first + 2) % 4):
                dx, dy, bit, opp = DIRS[d]
                nx = p.x + dx
                ny = p.y + dy
                if not (0 <= nx < cols and 0 <= ny < rows):
                    continue
                ni = ny * cols + nx
                if masks[ni] == 15 or ni in reserved:
                    continue
                if masks[head] == 0:
                    self.filled += 1
                masks[head] |= bit
                colors[head] = p.color
                if masks[ni] == 0:
                    self.filled += 1
                    masks[ni] = opp
                    colors[ni] = p.color
                    p.x, p.y, p.dir = nx, ny, d
                    p.started = True
                    p.length = 1
                else:
                    masks[ni] |= opp
                    p.done = True
                return
            p.done = True
            return

        straight = p.dir
        left = (p.dir + 3) % 4
        right = (p.dir + 1) % 4
        if self.rng.random() < 0.88:
            choices = (straight, left, right)
        else:
            choices = (left, right, straight)
        for d in choices:
            dx, dy, bit, opp = DIRS[d]
            nx = p.x + dx
            ny = p.y + dy
            if not (0 <= nx < cols and 0 <= ny < rows):
                continue
            ni = ny * cols + nx
            if masks[ni] == 15 or (masks[ni] == 0 and ni in reserved):
                continue
            if masks[ni] == 0:
                masks[head] |= bit
                self.filled += 1
                masks[ni] = opp
                colors[ni] = p.color
                p.x, p.y, p.dir = nx, ny, d
                p.length += 1
                # occasionally stop while still open (leaves a pipe cap)
                if p.length > 8 and self.rng.random() < 0.012:
                    p.done = True
                return
            # hit an existing pipe: join it, creating elbows, tees or crosses
            masks[head] |= bit
            masks[ni] |= opp
            p.done = True
            return
        p.done = True

    def step(self, dt: float) -> None:
        super().step(dt)
        if self.phase == "grow":
            self.grow_time += dt
            self.spawn_acc += dt
            while self.spawn_acc >= 0.03:
                self.spawn_acc -= 0.03
                if self.filled < self.target and len(self.pieces) < self.max_active:
                    self._spawn_piece()
            for p in self.pieces:
                p.acc += dt * p.speed
                steps = int(p.acc)
                if steps > 12:
                    steps = 12
                    p.acc = 0.0
                else:
                    p.acc -= steps
                for _ in range(steps):
                    if p.done:
                        break
                    self._step_piece(p)
            if self.pieces:
                self.pieces = [p for p in self.pieces if not p.done]
            if self.filled >= self.target or self.grow_time >= self.max_grow_time:
                self.phase = "fade"
                self.fade_t = 0.0
                self.pieces.clear()
        elif self.phase == "fade":
            self.fade_t += dt
            if self.fade_t >= self.fade_total:
                self.phase = "gap"
                self.gap_left = 0.3
        elif self.phase == "gap":
            self.gap_left -= dt
            if self.gap_left <= 0.0:
                self.reset()

        self._draw()

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        if self.phase == "gap":
            return
        cols = self.cols
        masks = self.masks
        colors = self.colors
        chars = g.chars
        fgs = g.fg
        t = self.time
        fade_k = 1.0
        if self.phase == "fade":
            fade_k = max(0.0, 1.0 - self.fade_t / self.fade_total)
            fade_k = fade_k * fade_k * (3.0 - 2.0 * fade_k)
        sin = math.sin
        for idx in range(len(masks)):
            m = masks[idx]
            if not m:
                continue
            base = colors[idx]
            x = idx % cols
            y = idx // cols
            horiz = (m & (E | W)) != 0
            vert = (m & (N | S)) != 0
            if horiz and vert:
                orient = 0.96
            elif horiz:
                orient = 1.0
            else:
                orient = 0.82
            bc = BITCOUNT[m]
            if bc >= 3:
                orient += 0.16
            elif bc == 1:
                orient *= 0.90
            shine = 0.5 + 0.5 * sin(t * 2.1 + x * 0.52 + y * 0.71)
            bright = (0.62 + 0.48 * shine) * orient
            fgcol = scale_color(base, bright)
            if shine > 0.74:
                fgcol = lerp_color(fgcol, rgb(225, 255, 255), (shine - 0.74) / 0.26 * 0.55)
            if fade_k < 1.0:
                fgcol = scale_color(fgcol, fade_k)
            chars[idx] = BOX_CHARS[m]
            fgs[idx] = fgcol
