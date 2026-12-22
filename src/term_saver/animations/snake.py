"""Classic arcade Snake on a square-cell neon-framed playfield."""

from __future__ import annotations

import math
from collections import deque

from .base import BLACK, Animation, lerp_color, rgb, scale_color

DIRS = ((0, -1), (1, 0), (0, 1), (-1, 0))

COL_TAIL = rgb(24, 134, 214)
COL_MID = rgb(36, 224, 162)
COL_HEAD = rgb(148, 255, 206)
COL_HEAD_BG = rgb(218, 255, 232)
COL_HEAD_EYE = rgb(8, 52, 54)
COL_FOOD_A = rgb(255, 68, 52)
COL_FOOD_B = rgb(255, 194, 68)
COL_BONUS_A = rgb(255, 224, 82)
COL_BONUS_B = rgb(255, 252, 212)
COL_BORDER = rgb(26, 98, 134)
COL_BORDER_BRIGHT = rgb(86, 206, 232)
COL_TITLE_A = rgb(104, 248, 186)
COL_TITLE_B = rgb(84, 206, 255)
COL_LABEL = rgb(78, 148, 178)
COL_VALUE = rgb(154, 255, 194)
COL_DOT = rgb(12, 32, 48)
COL_HALO_HEAD = rgb(44, 172, 158)
COL_HALO_FOOD = rgb(156, 56, 36)
COL_HALO_BONUS = rgb(186, 148, 42)
SPARK_PALETTE = (
    rgb(255, 236, 156),
    rgb(255, 176, 68),
    rgb(255, 102, 56),
    rgb(255, 248, 224),
)
BONUS_SPARK_PALETTE = (
    rgb(255, 246, 178),
    rgb(255, 214, 74),
    rgb(140, 255, 218),
    rgb(255, 255, 240),
)

FLASH_TIME = 1.25
GAP_TIME = 0.45
MAX_FOODS = 28
GROW_PER_FOOD = 3
BASE_SPEED = 10.5
MAX_SPEED = 16.0
BONUS_TTL = 7.5


class SnakeAnimation(Animation):
    name = "snake"
    description = (
        "Classic arcade Snake in a centred neon frame: square-cell gradient snake, "
        "pulsing fruit, golden bonus stars, SCORE/HI header and sparkle bursts"
    )

    # ------------------------------------------------------------------ setup
    def reset(self) -> None:
        self.hi = 0
        self.sparks: list[list] = []
        self._compute_layout()
        self._start_round()

    def _compute_layout(self) -> None:
        cols, rows = self.cols, self.rows
        # Each logical board cell spans 2 terminal columns x 1 row (~1:1 square).
        framed = cols >= 30 and rows >= 11
        if framed:
            max_bw = max(6, (cols - 8) // 2)
            max_bh = max(5, rows - 6)
            bw = min(48, max_bw)
            bh = min(28, max_bh)
            # Keep balanced arcade proportions so the playfield never feels like an empty strip
            bw = min(bw, max(12, int(bh * 1.85)))
            frame_w = bw * 2 + 2
            frame_h = bh + 2
            top = max(0, (rows - (frame_h + 1)) // 2)
            self.header_y: int | None = top
            self.frame_x = max(0, (cols - frame_w) // 2)
            self.frame_y = top + 1
            self.board_x = self.frame_x + 1
            self.board_y = self.frame_y + 1
        else:
            bw = max(1, cols // 2)
            bh = max(1, rows)
            self.header_y = None
            self.frame_x = self.frame_y = None
            self.board_x = max(0, (cols - bw * 2) // 2)
            self.board_y = 0
        self.framed = framed
        self.bw = bw
        self.bh = bh
        self.bcells = bw * bh
        self.dots = [(x, y) for y in range(2, bh, 3) for x in range(2, bw, 3)]
        if self.bcells >= 240:
            self.max_foods = MAX_FOODS
            self.grow_per_food = GROW_PER_FOOD
        else:
            self.max_foods = max(3, min(MAX_FOODS, self.bcells // 9))
            grow_budget = max(2, self.bcells // 2 - 4)
            self.grow_per_food = max(1, min(GROW_PER_FOOD, grow_budget // max(1, self.max_foods)))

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
        self.bonus: tuple[int, int] | None = None
        self.bonus_ttl = 0.0
        bw, bh = self.bw, self.bh
        init_len = min(8, max(2, bw // 3))
        hx = min(bw - 2, max(bw // 2, init_len))
        hy = bh // 2
        self.body: deque[tuple[int, int]] = deque((hx - k, hy) for k in range(init_len - 1, -1, -1))
        self.heading = (1, 0)
        self.food = self._place_item(first=True)
        if self.food is None:
            self._end_round("PERFECT!")

    # ------------------------------------------------------------------ gameplay
    def _place_item(self, first: bool = False, avoid: tuple[int, int] | None = None) -> tuple[int, int] | None:
        bw, bh = self.bw, self.bh
        occupied = set(self.body)
        if avoid is not None:
            occupied.add(avoid)
        empty = [(x, y) for y in range(bh) for x in range(bw) if (x, y) not in occupied]
        if not empty:
            return None
        head = self.body[-1]
        max_possible = (bw - 1) + (bh - 1)
        longest = max(bw, bh)
        if first:
            min_d = min(max_possible, max(3, min(6, longest // 6)))
            max_d = min(max_possible, max(min_d + 3, min(14, longest // 2)))
        else:
            min_d = min(max_possible, max(4, min(10, longest // 5)))
            max_d = min(max_possible, max(min_d + 4, min(22, (longest * 2) // 3)))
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

    def _spawn_sparks(self, fx: int, fy: int, bonus: bool = False) -> None:
        rng = self.rng
        cx, cy = fx * 2.0 + 1.0, fy + 0.5
        palette = BONUS_SPARK_PALETTE if bonus else SPARK_PALETTE
        count = 18 if bonus else 12
        for _ in range(count):
            angle = rng.random() * math.tau
            speed = (6.0 if bonus else 4.5) + rng.random() * 11.0
            ttl = 0.28 + rng.random() * 0.30
            self.sparks.append(
                [cx, cy, math.cos(angle) * speed * 1.8, math.sin(angle) * speed, ttl, ttl, palette[rng.randrange(4)]]
            )

    def _bfs_distances(self, target_idx: int, blocked: bytearray, stop_at: int = -1) -> list[int]:
        bw, bh, cells = self.bw, self.bh, self.bcells
        dist = [-1] * cells
        dist[target_idx] = 0
        queue = deque([target_idx])
        while queue:
            cur = queue.popleft()
            if cur == stop_at:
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
        return dist

    def _safe_after(self, start: tuple[int, int], new_body: list[tuple[int, int]]) -> bool:
        """Check whether the snake can still reach its tail after taking a move."""
        if len(new_body) >= self.bcells:
            return True
        bx, by = new_body[0]
        sx, sy = start
        if bx == sx and by == sy:
            return True
        bw, bh, cells = self.bw, self.bh, self.bcells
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
        head_x, head_y = body[-1]
        head_idx = head_y * bw + head_x
        # Prefer bonus star if it is close enough to grab before expiring
        target = self.food
        if self.bonus is not None:
            bd = abs(self.bonus[0] - head_x) + abs(self.bonus[1] - head_y)
            fd = abs(self.food[0] - head_x) + abs(self.food[1] - head_y)
            if bd <= fd + 6 and bd < self.bonus_ttl * BASE_SPEED * 0.8:
                target = self.bonus
        tx, ty = target
        target_idx = ty * bw + tx
        food_idx = self.food[1] * bw + self.food[0]
        bonus_idx = self.bonus[1] * bw + self.bonus[0] if self.bonus is not None else -1
        growing = self.grow_pending > 0

        blocked = bytearray(cells)
        for (x, y) in body:
            blocked[y * bw + x] = 1
        if not growing and n > 0:
            tail_x, tail_y = body[0]
            blocked[tail_y * bw + tail_x] = 0
        blocked[head_idx] = 0

        dist = self._bfs_distances(target_idx, blocked, stop_at=head_idx)
        base_body = list(body)
        chosen = None

        # 1. Try shortest safe path to the target (food or bonus)
        if dist[head_idx] >= 0:
            candidates = []
            for dx, dy in DIRS:
                nx, ny = head_x + dx, head_y + dy
                if 0 <= nx < bw and 0 <= ny < bh:
                    ni = ny * bw + nx
                    if not blocked[ni] and dist[ni] >= 0:
                        # Prefer keeping straight heading on ties for smoother arcade lines
                        turn_pen = 0 if (dx, dy) == self.heading else 1
                        candidates.append((dist[ni], turn_pen, ni, nx, ny))
            candidates.sort()
            for _, _, ni, nx, ny in candidates:
                eating_food = ni == food_idx
                eating_bonus = ni == bonus_idx
                new_body = base_body + [(nx, ny)]
                if not (growing or eating_food):
                    new_body.pop(0)
                if self._safe_after((nx, ny), new_body):
                    chosen = (ni, nx, ny, new_body, eating_food, eating_bonus)
                    break

        # 2. If chasing target isn't safe, gracefully stall by chasing our tail
        if chosen is None:
            tail_x, tail_y = body[0]
            tail_idx = tail_y * bw + tail_x
            tail_dist = self._bfs_distances(tail_idx, blocked)
            stall_cands = []
            for dx, dy in DIRS:
                nx, ny = head_x + dx, head_y + dy
                if 0 <= nx < bw and 0 <= ny < bh:
                    ni = ny * bw + nx
                    if not blocked[ni]:
                        eating_food = ni == food_idx
                        eating_bonus = ni == bonus_idx
                        new_body = base_body + [(nx, ny)]
                        if not (growing or eating_food):
                            new_body.pop(0)
                        if self._safe_after((nx, ny), new_body):
                            # Prefer moves that keep open room (longer distance to tail)
                            d_score = tail_dist[ni] if tail_dist[ni] >= 0 else 0
                            stall_cands.append((-d_score, ni, nx, ny, new_body, eating_food, eating_bonus))
            if stall_cands:
                stall_cands.sort()
                _, ni, nx, ny, new_body, eating_food, eating_bonus = stall_cands[0]
                chosen = (ni, nx, ny, new_body, eating_food, eating_bonus)

        # 3. Last resort: any legal adjacent cell
        if chosen is None:
            for dx, dy in DIRS:
                nx, ny = head_x + dx, head_y + dy
                if 0 <= nx < bw and 0 <= ny < bh:
                    ni = ny * bw + nx
                    if not blocked[ni]:
                        eating_food = ni == food_idx
                        eating_bonus = ni == bonus_idx
                        new_body = base_body + [(nx, ny)]
                        if not (growing or eating_food):
                            new_body.pop(0)
                        chosen = (ni, nx, ny, new_body, eating_food, eating_bonus)
                        break

        if chosen is None:
            self._end_round("GAME OVER")
            return

        ni, nx, ny, new_body, eating_food, eating_bonus = chosen
        self.heading = (nx - head_x, ny - head_y)
        self.body = deque(new_body)

        if eating_bonus:
            bx, by = self.bonus
            self.score += 50
            if self.score > self.hi:
                self.hi = self.score
            self._spawn_sparks(bx, by, bonus=True)
            self.bonus = None
            self.bonus_ttl = 0.0

        if eating_food:
            fx, fy = self.food
            self.food_eaten += 1
            self.score += 10
            if self.score > self.hi:
                self.hi = self.score
            self.grow_pending += self.grow_per_food - 1
            self._spawn_sparks(fx, fy, bonus=False)
            self.food = self._place_item(avoid=self.bonus)
            if self.bonus is None and self.food is not None and self.food_eaten % 5 == 0:
                self.bonus = self._place_item(avoid=self.food)
                self.bonus_ttl = BONUS_TTL
        elif self.grow_pending > 0:
            self.grow_pending -= 1

    # ------------------------------------------------------------------ update
    def _update_sparks(self, dt: float) -> None:
        if not self.sparks:
            return
        alive = []
        for s in self.sparks:
            s[4] -= dt
            if s[4] > 0.0:
                s[0] += s[2] * dt
                s[1] += s[3] * dt
                s[3] += 13.0 * dt
                alive.append(s)
        self.sparks = alive

    def step(self, dt: float) -> None:
        super().step(dt)
        self._update_sparks(dt)
        if self.phase == "run":
            if self.bonus is not None:
                self.bonus_ttl -= dt
                if self.bonus_ttl <= 0.0:
                    self.bonus = None
                    self.bonus_ttl = 0.0
            speed = min(MAX_SPEED, BASE_SPEED + max(0, len(self.body) - 8) * 0.065)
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
    def _put_cell(self, g, x: int, y: int, ch_l: str, ch_r: str, fg: int, bg: int = BLACK) -> None:
        px = self.board_x + x * 2
        py = self.board_y + y
        g.put(px, py, ch_l, fg, bg)
        g.put(px + 1, py, ch_r, fg, bg)

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        cols = self.cols
        bx0, by0 = self.board_x, self.board_y
        bw, bh = self.bw, self.bh
        t = self.time

        # Subtle dot matrix inside the playfield
        for (x, y) in self.dots:
            px = bx0 + x * 2
            py = by0 + y
            g.put(px, py, "·", COL_DOT, BLACK)

        if self.phase != "gap":
            body = self.body
            n = len(body)
            occupied = set(body)
            food = self.food
            bonus = self.bonus

            # Soft food halo
            if food is not None:
                fx, fy = food
                for dx, dy in DIRS:
                    hx, hy = fx + dx, fy + dy
                    if 0 <= hx < bw and 0 <= hy < bh and (hx, hy) not in occupied and (hx, hy) != bonus:
                        g.put(bx0 + hx * 2 + (1 if dx < 0 else 0), by0 + hy, "·", COL_HALO_FOOD, BLACK)

            # Bonus golden star halo + icon
            if bonus is not None:
                gx, gy = bonus
                for dx, dy in DIRS:
                    hx, hy = gx + dx, gy + dy
                    if 0 <= hx < bw and 0 <= hy < bh and (hx, hy) not in occupied and (hx, hy) != food:
                        g.put(bx0 + hx * 2 + (1 if dx < 0 else 0), by0 + hy, "·", COL_HALO_BONUS, BLACK)
                blink = 1.0 if self.bonus_ttl > 2.0 else (0.45 + 0.55 * (0.5 + 0.5 * math.sin(t * 22.0)))
                pulse = 0.5 + 0.5 * math.sin(t * 9.0)
                col = scale_color(lerp_color(COL_BONUS_A, COL_BONUS_B, pulse), blink)
                self._put_cell(g, gx, gy, "★", " ", col, BLACK)

            # Square-cell seamless gradient snake (2 columns x 1 row per segment)
            inv = 1.0 / (n - 1) if n > 1 else 1.0
            for j, (x, y) in enumerate(body):
                u = j * inv if n > 1 else 1.0
                if u < 0.55:
                    color = lerp_color(COL_TAIL, COL_MID, u / 0.55)
                else:
                    color = lerp_color(COL_MID, COL_HEAD, (u - 0.55) / 0.45)
                if j == n - 1:
                    # Directional twin eyes on a bright luminous head
                    dx, dy = self.heading
                    if dx > 0:
                        el, er = " ", "▪"
                    elif dx < 0:
                        el, er = "▪", " "
                    else:
                        el, er = "▪", "▪"
                    self._put_cell(g, x, y, el, er, COL_HEAD_EYE, COL_HEAD_BG)
                elif j == 0 and n >= 5:
                    # Smooth tapered tail tip: dimmed solid block so it never detaches
                    sheen = 0.88 + 0.12 * math.sin(t * 5.0)
                    bg = scale_color(color, 0.52 * sheen)
                    self._put_cell(g, x, y, " ", " ", bg, bg)
                elif j == 1 and n >= 6:
                    sheen = 0.90 + 0.10 * math.sin(t * 5.0 - 0.6)
                    bg = scale_color(color, 0.78 * sheen)
                    self._put_cell(g, x, y, " ", " ", bg, bg)
                else:
                    sheen = 0.93 + 0.07 * math.sin(t * 5.2 - j * 0.45)
                    bg = scale_color(color, sheen)
                    self._put_cell(g, x, y, " ", " ", bg, bg)

            # Soft glow ahead of the snake head
            head_x, head_y = body[-1]
            hx, hy = head_x + self.heading[0], head_y + self.heading[1]
            if 0 <= hx < bw and 0 <= hy < bh and (hx, hy) not in occupied and (hx, hy) != food and (hx, hy) != bonus:
                g.put(bx0 + hx * 2 + (0 if self.heading[0] >= 0 else 1), by0 + hy, "·", COL_HALO_HEAD, BLACK)

            # Pulsing ruby-gold arcade fruit
            if food is not None:
                fx, fy = food
                pulse = 0.5 + 0.5 * math.sin(t * 6.8)
                color = lerp_color(COL_FOOD_A, COL_FOOD_B, pulse)
                self._put_cell(g, fx, fy, "●", " ", color, BLACK)

            # Sparkle burst particles (in terminal column space inside the board)
            board_cols = bw * 2
            for s in self.sparks:
                frac = s[4] / s[5]
                sx = int(s[0])
                sy = int(s[1])
                if 0 <= sx < board_cols and 0 <= sy < bh:
                    ch = "*" if frac > 0.65 else ("+" if frac > 0.32 else "·")
                    i = (by0 + sy) * cols + (bx0 + sx)
                    g.chars[i] = ch
                    g.fg[i] = scale_color(s[6], 0.4 + 0.6 * frac)
                    g.bg[i] = BLACK

            if self.phase == "flash":
                self._draw_flash(g)

        if self.framed:
            self._draw_frame(g)
            self._draw_header(g)

    def _draw_frame(self, g) -> None:
        fx, fy = self.frame_x, self.frame_y
        inner_w = self.bw * 2
        bh = self.bh
        t = self.time
        base = COL_BORDER
        bright = COL_BORDER_BRIGHT
        for x in range(inner_w + 2):
            px = fx + x
            if x == 0:
                top_ch, bot_ch = "╭", "╰"
            elif x == inner_w + 1:
                top_ch, bot_ch = "╮", "╯"
            else:
                top_ch = bot_ch = "─"
            k = 0.5 + 0.5 * math.sin(t * 1.7 + x * 0.14)
            color = lerp_color(base, bright, 0.35 * k)
            g.put(px, fy, top_ch, color, BLACK)
            g.put(px, fy + bh + 1, bot_ch, color, BLACK)
        for y in range(1, bh + 1):
            py = fy + y
            k = 0.5 + 0.5 * math.sin(t * 1.4 + y * 0.32)
            color = lerp_color(base, bright, 0.30 * k)
            g.put(fx, py, "│", color, BLACK)
            g.put(fx + inner_w + 1, py, "│", color, BLACK)

    def _draw_header(self, g) -> None:
        hy = self.header_y
        if hy is None or hy < 0 or hy >= self.rows:
            return
        inner_w = self.bw * 2
        frame_w = inner_w + 2
        right = self.frame_x + inner_w + 1
        title = "◆  SNAKE"
        score_text = f"LEN {len(self.body):02d}   SCORE {self.score:04d}   HI {self.hi:04d}"
        short_score = f"SCORE {self.score:04d}  HI {self.hi:04d}"
        t = self.time
        if frame_w >= len(title) + len(score_text) + 4:
            self._draw_title(g, self.frame_x + 1, hy, title, t)
            self._draw_score(g, right - len(score_text), hy, score_text, t)
        elif frame_w >= len(title) + len(short_score) + 4:
            self._draw_title(g, self.frame_x + 1, hy, title, t)
            self._draw_score(g, right - len(short_score), hy, short_score, t)
        elif frame_w >= len(short_score) + 2:
            self._draw_score(g, right - len(short_score), hy, short_score, t)

    def _draw_title(self, g, x: int, y: int, title: str, t: float) -> None:
        for i, ch in enumerate(title):
            w = 0.5 + 0.5 * math.sin(t * 2.2 - i * 0.65)
            color = lerp_color(COL_TITLE_B, COL_TITLE_A, w)
            color = scale_color(color, 0.85 + 0.15 * math.sin(t * 1.6 + i * 0.5))
            g.put(x + i, y, ch, color, BLACK)

    def _draw_score(self, g, x: int, y: int, text: str, t: float) -> None:
        for i, ch in enumerate(text):
            if "0" <= ch <= "9":
                pulse = 0.86 + 0.14 * math.sin(t * 2.4 + i * 0.55)
                color = scale_color(COL_VALUE, pulse)
            else:
                color = COL_LABEL
            g.put(x + i, y, ch, color, BLACK)

    def _draw_flash(self, g) -> None:
        kind = self.flash_kind
        inner_w = self.bw * 2
        if inner_w >= len(kind) + 8:
            line = f"═══ {kind} ═══"
        else:
            line = kind[: max(1, inner_w)]
        x = self.board_x + max(0, (inner_w - len(line)) // 2)
        y = self.board_y + self.bh // 2
        pulse = 0.84 + 0.16 * (0.5 + 0.5 * math.sin(self.time * 11.0))
        if kind == "PERFECT!":
            base = lerp_color(rgb(120, 236, 255), rgb(180, 255, 200), 0.5 + 0.5 * math.sin(self.time * 7.0))
        else:
            base = lerp_color(rgb(255, 120, 70), rgb(255, 194, 92), 0.5 + 0.5 * math.sin(self.time * 7.0))
        g.text(x, y, line, scale_color(base, pulse), BLACK)
