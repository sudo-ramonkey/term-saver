"""Classic arcade Snake in a centred neon-framed playfield."""

from __future__ import annotations

import math
from collections import deque

from .base import BLACK, Animation, lerp_color, rgb, scale_color

DIRS = ((0, -1), (1, 0), (0, 1), (-1, 0))

COL_TAIL = rgb(18, 152, 168)
COL_MID = rgb(40, 226, 146)
COL_HEAD = rgb(160, 255, 210)
COL_HEAD_BG = rgb(212, 255, 228)
COL_HEAD_FG = rgb(4, 68, 62)
COL_FOOD_A = rgb(255, 78, 38)
COL_FOOD_B = rgb(255, 198, 72)
COL_BORDER = rgb(24, 92, 122)
COL_BORDER_BRIGHT = rgb(64, 158, 188)
COL_TITLE_A = rgb(96, 246, 178)
COL_TITLE_B = rgb(78, 204, 250)
COL_LABEL = rgb(72, 164, 192)
COL_VALUE = rgb(150, 255, 186)
COL_DOT = rgb(9, 24, 38)
COL_HALO_HEAD = rgb(42, 170, 152)
COL_HALO_FOOD = rgb(150, 58, 28)
SPARK_PALETTE = (
    rgb(255, 232, 150),
    rgb(255, 172, 64),
    rgb(255, 108, 48),
    rgb(255, 244, 214),
)

FLASH_TIME = 1.2
GAP_TIME = 0.5
MAX_FOODS = 10
GROW_PER_FOOD = 5
BASE_SPEED = 9.5
MAX_SPEED = 13.5
TAPER_CHARS = ("░", "▒", "▓")


class SnakeAnimation(Animation):
    name = "snake"
    description = (
        "Classic arcade Snake in a centred neon frame: chunky gradient snake, "
        "pulsing food, SCORE/HI header and a sparkle burst when it eats"
    )

    # ------------------------------------------------------------------ setup
    def reset(self) -> None:
        self.hi = 0
        self.sparks: list[list] = []
        self._compute_layout()
        self._start_round()

    def _compute_layout(self) -> None:
        cols, rows = self.cols, self.rows
        framed = cols >= 24 and rows >= 9
        if framed:
            bw = max(8, min(104, cols - 6))
            bh = max(4, min(28, rows - 5))
            frame_w, frame_h = bw + 2, bh + 2
            top = max(0, (rows - (frame_h + 1)) // 2)
            self.header_y: int | None = top
            self.frame_x = max(0, (cols - frame_w) // 2)
            self.frame_y = top + 1
            self.board_x = self.frame_x + 1
            self.board_y = self.frame_y + 1
        else:
            bw, bh = cols, rows
            self.header_y = None
            self.frame_x = self.frame_y = None
            self.board_x = 0
            self.board_y = 0
        self.framed = framed
        self.bw = bw
        self.bh = bh
        self.bcells = bw * bh
        self.dots = [(x, y) for y in range(2, bh, 4) for x in range(2, bw, 4)]
        if self.bcells >= 120:
            self.max_foods = MAX_FOODS
            self.grow_per_food = GROW_PER_FOOD
        else:
            self.max_foods = max(2, min(MAX_FOODS, self.bcells // 8))
            grow_budget = max(1, self.bcells // 2 - 2)
            self.grow_per_food = max(
                1, min(GROW_PER_FOOD, max(1, grow_budget // max(1, self.max_foods)))
            )

    def _start_round(self) -> None:
        self.phase = "run"
        self.score = 0
        self.food_eaten = 0
        self.grow_pending = 0
        self.move_acc = 0.0
        self.flash_t = 0.0
        self.flash_kind = ""
        self.gap_t = 0.0
        self.sparks.clear()
        bw, bh = self.bw, self.bh
        init_len = min(12, max(1, bw - 1))
        hx = min(bw - 1, max(bw // 2, init_len - 1))
        hy = bh // 2
        self.body: deque[tuple[int, int]] = deque((hx - k, hy) for k in range(init_len - 1, -1, -1))
        self.food = self._place_food(first=True)
        if self.food is None:
            self._end_round("PERFECT!")

    # ------------------------------------------------------------------ gameplay
    def _place_food(self, first: bool = False) -> tuple[int, int] | None:
        bw, bh = self.bw, self.bh
        occupied = set(self.body)
        empty = [(x, y) for y in range(bh) for x in range(bw) if (x, y) not in occupied]
        if not empty:
            return None
        head = self.body[-1]
        max_possible = (bw - 1) + (bh - 1)
        longest = max(bw, bh)
        if first:
            min_d = min(max_possible, max(3, min(5, longest // 10)))
            max_d = min(max_possible, max(min_d + 3, min(12, longest // 4)))
        else:
            min_d = min(max_possible, max(4, min(14, longest // 7)))
            max_d = min(max_possible, max(min_d + 2, min(16, longest // 3)))
        mid = (min_d + max_d) // 2
        rng = self.rng
        best_cell = empty[0]
        best_err = 10**9
        for _ in range(120):
            cand = empty[rng.randrange(len(empty))]
            d = abs(cand[0] - head[0]) + abs(cand[1] - head[1])
            if min_d <= d <= max_d:
                return cand
            err = abs(d - mid)
            if err < best_err:
                best_err = err
                best_cell = cand
        return best_cell

    def _end_round(self, kind: str) -> None:
        self.phase = "flash"
        self.flash_kind = kind
        self.flash_t = 0.0

    def _spawn_sparks(self, fx: int, fy: int) -> None:
        rng = self.rng
        cx, cy = fx + 0.5, fy + 0.5
        for _ in range(11):
            angle = rng.random() * math.tau
            speed = 5.0 + rng.random() * 11.0
            ttl = 0.24 + rng.random() * 0.26
            # horizontal velocity is boosted for the 2:1 cell aspect so bursts look round
            self.sparks.append(
                [cx, cy, math.cos(angle) * speed * 1.6, math.sin(angle) * speed, ttl, ttl, SPARK_PALETTE[rng.randrange(4)]]
            )

    def _safe_after(self, start: tuple[int, int], new_body: list[tuple[int, int]]) -> bool:
        """Would the snake still be able to reach its own tail after this move?"""
        if len(new_body) >= self.bcells:
            return True
        bx, by = new_body[0]
        sx, sy = start
        if bx == sx and by == sy:
            return True
        bw, bh = self.bw, self.bh
        cells = self.bcells
        tail_idx = by * bw + bx
        start_idx = sy * bw + sx
        blocked = bytearray(cells)
        for (x, y) in new_body[1:]:
            blocked[y * bw + x] = 1
        seen = bytearray(cells)
        seen[start_idx] = 1
        queue = deque([start_idx])
        while queue:
            cur = queue.popleft()
            x = cur % bw
            y = cur // bw
            if y > 0:
                ni = cur - bw
                if ni == tail_idx:
                    return True
                if not blocked[ni] and not seen[ni]:
                    seen[ni] = 1
                    queue.append(ni)
            if x + 1 < bw:
                ni = cur + 1
                if ni == tail_idx:
                    return True
                if not blocked[ni] and not seen[ni]:
                    seen[ni] = 1
                    queue.append(ni)
            if y + 1 < bh:
                ni = cur + bw
                if ni == tail_idx:
                    return True
                if not blocked[ni] and not seen[ni]:
                    seen[ni] = 1
                    queue.append(ni)
            if x > 0:
                ni = cur - 1
                if ni == tail_idx:
                    return True
                if not blocked[ni] and not seen[ni]:
                    seen[ni] = 1
                    queue.append(ni)
        return False

    def _advance(self) -> None:
        if self.food_eaten >= self.max_foods and self.grow_pending == 0:
            self._end_round("PERFECT!")
            return
        if self.food is None:
            self._end_round("PERFECT!")
            return

        bw, bh, cells = self.bw, self.bh, self.bcells
        body = self.body
        n = len(body)
        head_x, head_y = head = body[-1]
        head_idx = head_y * bw + head_x
        food_x, food_y = food = self.food
        food_idx = food_y * bw + food_x
        growing = self.grow_pending > 0

        blocked = bytearray(cells)
        for (x, y) in body:
            blocked[y * bw + x] = 1
        if not growing and n > 0:
            # the tail vacates on a normal move, so it is a legal destination
            tx, ty = body[0]
            blocked[ty * bw + tx] = 0
        blocked[head_idx] = 0

        # Reverse BFS from the food: dist[cell] = shortest distance to food.
        dist = [-1] * cells
        dist[food_idx] = 0
        queue = deque([food_idx])
        while queue:
            cur = queue.popleft()
            if cur == head_idx:
                break
            nd = dist[cur] + 1
            x = cur % bw
            y = cur // bw
            if y > 0:
                ni = cur - bw
                if dist[ni] == -1 and not blocked[ni]:
                    dist[ni] = nd
                    queue.append(ni)
            if x + 1 < bw:
                ni = cur + 1
                if dist[ni] == -1 and not blocked[ni]:
                    dist[ni] = nd
                    queue.append(ni)
            if y + 1 < bh:
                ni = cur + bw
                if dist[ni] == -1 and not blocked[ni]:
                    dist[ni] = nd
                    queue.append(ni)
            if x > 0:
                ni = cur - 1
                if dist[ni] == -1 and not blocked[ni]:
                    dist[ni] = nd
                    queue.append(ni)

        if dist[head_idx] < 0:
            self._end_round("GAME OVER")
            return

        candidates = []
        for dx, dy in DIRS:
            nx, ny = head_x + dx, head_y + dy
            if 0 <= nx < bw and 0 <= ny < bh:
                ni = ny * bw + nx
                if not blocked[ni] and dist[ni] >= 0:
                    candidates.append((dist[ni], ni, nx, ny))
        if not candidates:
            self._end_round("GAME OVER")
            return
        candidates.sort()

        base_body = list(body)
        chosen = None
        fallback = None
        for _, ni, nx, ny in candidates:
            eating = ni == food_idx
            growing_after = growing or eating
            new_body = base_body + [(nx, ny)]
            if not growing_after:
                new_body.pop(0)
            if fallback is None:
                fallback = (ni, nx, ny, new_body)
            if self._safe_after((nx, ny), new_body):
                chosen = (ni, nx, ny, new_body, eating)
                break
        if chosen is None:
            fni, fnx, fny, fbody = fallback
            chosen = (fni, fnx, fny, fbody, fni == food_idx)

        ni, nx, ny, new_body, eating = chosen
        self.body = deque(new_body)
        if eating:
            self.food_eaten += 1
            self.score += 10
            if self.score > self.hi:
                self.hi = self.score
            self.grow_pending += self.grow_per_food - 1
            self._spawn_sparks(food_x, food_y)
            self.food = self._place_food()
        elif self.grow_pending > 0:
            self.grow_pending -= 1

    # ------------------------------------------------------------------ frame update
    def _update_sparks(self, dt: float) -> None:
        if not self.sparks:
            return
        alive = []
        for s in self.sparks:
            s[4] -= dt
            if s[4] > 0.0:
                s[0] += s[2] * dt
                s[1] += s[3] * dt
                s[3] += 14.0 * dt
                alive.append(s)
        self.sparks = alive

    def step(self, dt: float) -> None:
        super().step(dt)
        self._update_sparks(dt)
        if self.phase == "run":
            speed = min(MAX_SPEED, BASE_SPEED + max(0, len(self.body) - 12) * 0.08)
            self.move_acc += dt * speed
            steps = 0
            while self.move_acc >= 1.0 and self.phase == "run" and steps < 4:
                self.move_acc -= 1.0
                steps += 1
                self._advance()
        elif self.phase == "flash":
            self.flash_t += dt
            if self.flash_t >= FLASH_TIME:
                self.phase = "gap"
                self.gap_t = 0.0
                self.sparks.clear()
        elif self.phase == "gap":
            self.gap_t += dt
            if self.gap_t >= GAP_TIME:
                self._start_round()
        self._draw()

    # ------------------------------------------------------------------ drawing
    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols = self.cols
        rows = self.rows
        bx0, by0 = self.board_x, self.board_y
        bw, bh = self.bw, self.bh
        t = self.time

        # very dim sparse dot grid inside the playfield (OLED-friendly texture)
        for (x, y) in self.dots:
            i = (by0 + y) * cols + (bx0 + x)
            g.chars[i] = "·"
            g.fg[i] = COL_DOT

        if self.phase != "gap":
            body = self.body
            n = len(body)
            occupied = set(body)
            food = self.food

            # food glow halo
            if food is not None:
                fx, fy = food
                for dx, dy in DIRS:
                    hx, hy = fx + dx, fy + dy
                    if 0 <= hx < bw and 0 <= hy < bh and (hx, hy) not in occupied:
                        i = (by0 + hy) * cols + (bx0 + hx)
                        g.chars[i] = "·"
                        g.fg[i] = COL_HALO_FOOD

            # Snake body (tail -> head): bright gradient, tapered tail glyphs on
            # black, and solid full-cell background blocks for the main body so
            # neighbouring cells tile seamlessly. Only snake cells use bg colour.
            inv = 1.0 / (n - 1) if n > 1 else 1.0
            taper = min(len(TAPER_CHARS), max(0, n - 2))
            for j, (x, y) in enumerate(body):
                u = j * inv if n > 1 else 1.0
                if u < 0.58:
                    color = lerp_color(COL_TAIL, COL_MID, u / 0.58)
                else:
                    color = lerp_color(COL_MID, COL_HEAD, (u - 0.58) / 0.42)
                px = bx0 + x
                py = by0 + y
                if j == n - 1:
                    # Head: bright mint-white solid block with a dark eye glyph.
                    g.put(px, py, "●", COL_HEAD_FG, COL_HEAD_BG)
                elif j < taper:
                    sheen = 0.94 + 0.06 * math.sin(t * 5.5 - j * 0.65)
                    g.put(px, py, TAPER_CHARS[j], scale_color(color, sheen), BLACK)
                else:
                    sheen = 0.94 + 0.08 * math.sin(t * 5.5 - j * 0.65)
                    bg = scale_color(color, sheen)
                    g.put(px, py, " ", color, bg)

            # soft halo around the head
            head_x, head_y = body[-1]
            for dx, dy in DIRS:
                hx, hy = head_x + dx, head_y + dy
                if 0 <= hx < bw and 0 <= hy < bh and (hx, hy) not in occupied and (hx, hy) != food:
                    i = (by0 + hy) * cols + (bx0 + hx)
                    g.chars[i] = "·"
                    g.fg[i] = COL_HALO_HEAD

            # pulsing food
            if food is not None:
                fx, fy = food
                pulse = 0.5 + 0.5 * math.sin(t * 6.5)
                color = lerp_color(COL_FOOD_A, COL_FOOD_B, pulse)
                i = (by0 + fy) * cols + (bx0 + fx)
                g.chars[i] = "●"
                g.fg[i] = color

            # sparkle burst when food is eaten
            for s in self.sparks:
                frac = s[4] / s[5]
                sx = int(s[0])
                sy = int(s[1])
                if 0 <= sx < bw and 0 <= sy < bh:
                    ch = "*" if frac > 0.65 else ("+" if frac > 0.33 else "·")
                    i = (by0 + sy) * cols + (bx0 + sx)
                    g.chars[i] = ch
                    g.fg[i] = scale_color(s[6], 0.4 + 0.6 * frac)

            if self.phase == "flash":
                self._draw_flash(g)

        if self.framed:
            self._draw_frame(g)
            self._draw_header(g)

    def _draw_frame(self, g) -> None:
        fx, fy = self.frame_x, self.frame_y
        bw, bh = self.bw, self.bh
        t = self.time
        base = COL_BORDER
        bright = COL_BORDER_BRIGHT
        # top / bottom edges
        for x in range(bw + 2):
            px = fx + x
            if x == 0:
                top_ch, bot_ch = "╭", "╰"
            elif x == bw + 1:
                top_ch, bot_ch = "╮", "╯"
            else:
                top_ch = bot_ch = "─"
            k = 0.78 + 0.22 * math.sin(t * 1.7 + x * 0.16)
            color = lerp_color(base, bright, 0.25 * k)
            g.put(px, fy, top_ch, color, BLACK)
            g.put(px, fy + bh + 1, bot_ch, color, BLACK)
        # left / right edges
        for y in range(1, bh + 1):
            py = fy + y
            k = 0.78 + 0.22 * math.sin(t * 1.4 + y * 0.35)
            color = lerp_color(base, bright, 0.22 * k)
            g.put(fx, py, "│", color, BLACK)
            g.put(fx + bw + 1, py, "│", color, BLACK)

    def _draw_header(self, g) -> None:
        hy = self.header_y
        if hy is None or hy < 0 or hy >= self.rows:
            return
        frame_w = self.bw + 2
        right = self.frame_x + self.bw + 1
        title = "SNAKE"
        score_text = f"SCORE {self.score:04d}  HI {self.hi:04d}"
        t = self.time
        if frame_w >= len(title) + len(score_text) + 4:
            self._draw_title(g, self.frame_x + 1, hy, title, t)
            self._draw_score(g, right - len(score_text) + 1, hy, score_text, t)
        elif frame_w >= len(score_text) + 2:
            self._draw_score(g, right - len(score_text) + 1, hy, score_text, t)
        elif frame_w >= len(title) + 2:
            self._draw_title(g, self.frame_x + 1, hy, title, t)

    def _draw_title(self, g, x: int, y: int, title: str, t: float) -> None:
        for i, ch in enumerate(title):
            w = 0.5 + 0.5 * math.sin(t * 2.2 - i * 0.7)
            color = lerp_color(COL_TITLE_B, COL_TITLE_A, w)
            color = scale_color(color, 0.82 + 0.18 * math.sin(t * 1.6 + i * 0.5))
            g.put(x + i, y, ch, color, BLACK)

    def _draw_score(self, g, x: int, y: int, text: str, t: float) -> None:
        for i, ch in enumerate(text):
            if "0" <= ch <= "9":
                pulse = 0.82 + 0.18 * math.sin(t * 2.6 + i * 0.6)
                color = scale_color(COL_VALUE, pulse)
            else:
                color = COL_LABEL
            g.put(x + i, y, ch, color, BLACK)

    def _draw_flash(self, g) -> None:
        kind = self.flash_kind
        bw = self.bw
        if bw >= len(kind) + 6:
            line = f"═══ {kind} ═══"
        else:
            line = kind[: max(1, bw)]
        x = self.board_x + max(0, (bw - len(line)) // 2)
        y = self.board_y + self.bh // 2
        pulse = 0.82 + 0.18 * (0.5 + 0.5 * math.sin(self.time * 11.0))
        if kind == "PERFECT!":
            base = lerp_color(rgb(120, 236, 255), rgb(180, 255, 200), 0.5 + 0.5 * math.sin(self.time * 7.0))
        else:
            base = lerp_color(rgb(255, 120, 70), rgb(255, 190, 90), 0.5 + 0.5 * math.sin(self.time * 7.0))
        g.text(x, y, line, scale_color(base, pulse), BLACK)
