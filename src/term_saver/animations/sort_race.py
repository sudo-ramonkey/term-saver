"""2x2 sorting-algorithm race on one shared shuffle, including rotating matchups and Bogo Sort."""

from __future__ import annotations

import math

from .base import BLACK, Animation, lerp_color, rgb, scale_color
from .sorting import (
    COMPARE_WHITE,
    DIVIDER_DIM,
    HL_MIN_HOLD,
    LABEL_DIM,
    PHASE_DNF,
    PHASE_DONE,
    PHASE_SHUFFLE,
    PHASE_SORT,
    PIVOT_MAGENTA,
    RACE_ROUNDS,
    SORTED_GREEN,
    SWAP_AMBER,
    SWEEP_TINT,
    TITLE_A,
    TRACK_DIM,
    TRACK_FILL,
    VALUE_BRIGHT,
    SortLane,
    draw_bar,
    is_sorted,
    make_shuffle,
    rainbow_table,
    shimmer_title_color,
)

SHUFFLE_TIME = 1.0
HOLD_TIME = 2.4
SWEEP_TIME = 1.15
SWEEP_HALF_WIDTH = 5.5
TARGET_SECONDS = 12.0
BOGO_EXTRA_FLAIL = 1.8
ORDINALS = ("★ 1ST", "● 2ND", "● 3RD", "● 4TH")
BADGE_COLORS = (
    rgb(255, 224, 96),
    rgb(206, 232, 255),
    rgb(242, 162, 96),
    rgb(122, 236, 188),
)
DIVIDER_HI = rgb(44, 108, 146)
WINNER_GOLD = rgb(255, 218, 92)


class SortRaceAnimation(Animation):
    name = "sort-race"
    description = (
        "2x2 sorting race across rotating matchups of 17 algorithms (including Bogo Sort!) "
        "with pointer rails, live progress bars, victory sweeps and podium badges"
    )

    # ------------------------------------------------------------------ setup
    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        self.safe_x0 = 2
        self.safe_x1 = cols - 3
        self.safe_y0 = 1
        self.safe_y1 = rows - 2
        safe_w = self.safe_x1 - self.safe_x0 + 1
        safe_h = self.safe_y1 - self.safe_y0 + 1
        self.quad = cols >= 92 and rows >= 26 and safe_w >= 40 and safe_h >= 20
        self.title_y: int | None = None
        self.rule_y: int | None = None
        self.divider_x: int | None = None
        self.divider_y: int | None = None
        if self.quad:
            self.drawable = True
            self.title_y = self.safe_y0
            self.rule_y = self.safe_y0 + 1
            avail_w = safe_w - 1
            left_w = avail_w // 2
            right_w = avail_w - left_w
            left_x = self.safe_x0
            self.divider_x = left_x + left_w
            right_x = self.divider_x + 1

            qy0 = self.rule_y + 1
            qy1 = self.safe_y1
            qh = qy1 - qy0 + 1
            avail_h = qh - 1
            top_h = avail_h // 2
            top_start = qy0
            top_end = top_start + top_h - 1
            self.divider_y = top_end + 1
            bottom_start = self.divider_y + 1
            bottom_end = qy1

            min_w = min(left_w, right_w)
            self.n = max(6, min(40, (min_w - 6) // 2))
            span = 2 * self.n - 1

            def geom(lx: int, lw: int, q_top: int, q_bot: int):
                hdr = q_top
                cnt = q_top + 1
                lane_h = q_bot - q_top + 1
                if lane_h >= 10:
                    ptr = q_top + 2
                    btop = q_top + 3
                    bbot = q_bot - 1
                    prog = q_bot
                elif lane_h >= 7:
                    ptr = None
                    btop = q_top + 2
                    bbot = q_bot - 1
                    prog = q_bot
                else:
                    ptr = None
                    btop = q_top + 2
                    bbot = q_bot
                    prog = None
                bx0 = lx + max(0, (lw - span) // 2)
                return (lx, lw, hdr, cnt, ptr, btop, bbot, prog, bx0)

            self.lane_geoms = [
                geom(left_x, left_w, top_start, top_end),
                geom(right_x, right_w, top_start, top_end),
                geom(left_x, left_w, bottom_start, bottom_end),
                geom(right_x, right_w, bottom_start, bottom_end),
            ]
            self.span = span
        else:
            self.drawable = safe_w >= 1 and safe_h >= 1
            if not self.drawable:
                self.n = 1
                self.span = 1
                g = (0, 0, None, None, None, 0, -1, None, 0)
                self.lane_geoms = [g, g, g, g]
            else:
                max_n = max(1, (safe_w + 1) // 2)
                self.n = max(1, min(40, max_n))
                self.span = 2 * self.n - 1
                if safe_h >= 6:
                    hdr, cnt, ptr = self.safe_y0, self.safe_y0 + 1, self.safe_y0 + 2
                    btop, bbot, prog = self.safe_y0 + 3, self.safe_y1 - 1, self.safe_y1
                elif safe_h >= 4:
                    hdr, cnt, ptr = self.safe_y0, self.safe_y0 + 1, None
                    btop, bbot, prog = self.safe_y0 + 2, self.safe_y1, None
                elif safe_h >= 2:
                    hdr, cnt, ptr = self.safe_y0, None, None
                    btop, bbot, prog = self.safe_y0 + 1, self.safe_y1, None
                else:
                    hdr = cnt = ptr = prog = None
                    btop, bbot = self.safe_y0, self.safe_y1
                bx0 = self.safe_x0 + max(0, (safe_w - self.span) // 2)
                g = (self.safe_x0, safe_w, hdr, cnt, ptr, btop, bbot, prog, bx0)
                self.lane_geoms = [g, g, g, g]

        self.rainbow = rainbow_table(self.n)
        self.round_no = 0
        self.place_counter = 0
        self.finish_order: list[int] = []
        self.lanes: list[SortLane] = []
        self.bogo_grace = 0.0
        self._start_round()

    def _start_round(self) -> None:
        self.round_no += 1
        keys = RACE_ROUNDS[(self.round_no - 1) % len(RACE_ROUNDS)]
        shuffle_ops, shuffled = make_shuffle(self.n, self.rng)
        self.shuffle_ops = shuffle_ops
        self.shuffled_arr = shuffled
        self.shuffle_arr = list(range(self.n))
        self.shuffle_pc = 0
        self.shuffle_acc = 0.0
        self.shuffle_hl: tuple[int, ...] | None = None
        self.shuffle_win: tuple[int, ...] | None = None
        self.shuffle_hl_t = -1.0
        self.lanes = [SortLane(key, shuffled, self.rainbow, rng=self.rng) for key in keys]
        # Pace the race by the slowest REAL (non-bogo) lane so Bogo never drags everyone down
        real_prims = [lane.prim_count for lane in self.lanes if lane.key != "bogo"]
        max_prim = max(real_prims) if real_prims else max((lane.prim_count for lane in self.lanes), default=0)
        self.race_rate = max(2.0, max_prim / TARGET_SECONDS) if max_prim > 0 else 0.0
        self.race_acc = 0.0
        self.race_time = 0.0
        self.bogo_grace = 0.0
        self.phase = "shuffle"
        self.phase_t = 0.0
        self.place_counter = 0
        self.finish_order = []

    # ------------------------------------------------------------------ update
    def step(self, dt: float) -> None:
        super().step(dt)
        self.phase_t += dt
        if self.phase == "shuffle":
            ops = self.shuffle_ops
            if ops:
                self.shuffle_acc += dt * len(ops) / SHUFFLE_TIME
                steps = int(self.shuffle_acc)
                self.shuffle_acc -= steps
                remaining = len(ops) - self.shuffle_pc
                if steps > remaining:
                    steps = remaining
                for _ in range(max(0, steps)):
                    i, j = ops[self.shuffle_pc]
                    self.shuffle_pc += 1
                    self.shuffle_arr[i], self.shuffle_arr[j] = self.shuffle_arr[j], self.shuffle_arr[i]
                    self.shuffle_win = (i, j)
            if self.phase_t - self.shuffle_hl_t >= HL_MIN_HOLD and self.shuffle_win is not None:
                self.shuffle_hl = self.shuffle_win
                self.shuffle_win = None
                self.shuffle_hl_t = self.phase_t
            if self.phase_t >= SHUFFLE_TIME:
                while self.shuffle_pc < len(ops):
                    i, j = ops[self.shuffle_pc]
                    self.shuffle_pc += 1
                    self.shuffle_arr[i], self.shuffle_arr[j] = self.shuffle_arr[j], self.shuffle_arr[i]
                self.shuffle_hl = None
                for lane in self.lanes:
                    lane.arr = list(self.shuffled_arr)
                    lane.hl_commit_t = -1.0
                    lane.clear_highlights()
                self.phase = "race"
                self.phase_t = 0.0
                self.race_time = 0.0
                self.race_acc = 0.0
                self.bogo_grace = 0.0
                self.place_counter = 0
                self.finish_order = []
        elif self.phase == "race":
            self.race_time += dt
            real_lanes = [lane for lane in self.lanes if lane.key != "bogo"]
            real_done = all(lane.finished for lane in real_lanes)
            finished_count = sum(1 for lane in self.lanes if lane.finished)
            boost = 1.85 if (finished_count >= 3 and not real_done) else 1.0
            if self.race_rate > 0.0:
                self.race_acc += self.race_rate * boost * dt
                k = int(self.race_acc)
                self.race_acc -= k
            else:
                k = 0
            if k > 64:
                k = 64
            for idx, lane in enumerate(self.lanes):
                if lane.finished:
                    continue
                # Let Bogo scramble slightly faster for extra comedic energy
                lane_k = min(64, int(k * 1.4)) if lane.key == "bogo" else k
                lane.apply_budget(lane_k, self.race_time)
                if lane.pc >= lane.total_ops:
                    lane.finished = True
                    lane.gave_up = not is_sorted(lane.arr)
                if lane.finished and lane.finish_place == 0:
                    if not lane.gave_up:
                        self.place_counter += 1
                        lane.finish_place = self.place_counter
                    else:
                        lane.finish_place = -1
                    lane.finished_at = self.time
                    lane.clear_highlights()
                    self.finish_order.append(idx)

            # Once all real algorithms finish, let Bogo flail briefly then call DNF
            if real_done:
                self.bogo_grace += dt
                if self.bogo_grace >= BOGO_EXTRA_FLAIL:
                    for idx, lane in enumerate(self.lanes):
                        if not lane.finished:
                            lane.finished = True
                            lane.gave_up = not is_sorted(lane.arr)
                            lane.finish_place = -1 if lane.gave_up else (self.place_counter + 1)
                            lane.finished_at = self.time
                            lane.clear_highlights()
                            self.finish_order.append(idx)

            if all(lane.finished for lane in self.lanes):
                self.phase = "hold"
                self.phase_t = 0.0
        elif self.phase == "hold":
            if self.phase_t >= HOLD_TIME:
                self._start_round()
        self._draw()

    # ------------------------------------------------------------------ drawing
    def _phase_label(self) -> tuple[str, int]:
        if self.phase == "shuffle":
            return "SHUFFLE", PHASE_SHUFFLE
        if self.phase == "race":
            return "RACING", PHASE_SORT
        return "FINISHED", PHASE_DONE

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        if not self.drawable:
            return
        if self.quad:
            self._draw_title(g)
            self._draw_dividers(g)
        for idx, lane in enumerate(self.lanes):
            if not self.quad and idx != 0:
                continue
            self._draw_lane(g, lane, idx, self.lane_geoms[idx])

    def _draw_title(self, g) -> None:
        y = self.title_y
        if y is None or not (self.safe_y0 <= y <= self.safe_y1):
            return
        title = "◆ SORT RACE"
        x = self.safe_x0
        for k, ch in enumerate(title):
            px = x + k
            if px > self.safe_x1:
                break
            color = TITLE_A if k == 0 else shimmer_title_color(self.time, k)
            g.put(px, y, ch, color, BLACK)
        phase_text, phase_col = self._phase_label()
        prefix = f"n={self.n}   ROUND {self.round_no}   "
        total = len(prefix) + len(phase_text)
        start = self.safe_x1 - total + 1
        if start >= self.safe_x0 and start > x + len(title) + 2 and start + total - 1 <= self.safe_x1:
            for k, ch in enumerate(prefix):
                g.put(start + k, y, ch, LABEL_DIM, BLACK)
            pulse = 0.84 + 0.16 * math.sin(self.time * 4.0)
            col = scale_color(phase_col, pulse)
            for k, ch in enumerate(phase_text):
                g.put(start + len(prefix) + k, y, ch, col, BLACK)

    def _draw_dividers(self, g) -> None:
        split = self.divider_x
        dy = self.divider_y
        ry = self.rule_y
        if split is None or dy is None or ry is None:
            return
        for xx in range(self.safe_x0, self.safe_x1 + 1):
            ch = "┬" if xx == split else "─"
            g.put(xx, ry, ch, DIVIDER_HI if xx == split else DIVIDER_DIM, BLACK)
        for yy in range(ry + 1, self.safe_y1 + 1):
            if yy == dy:
                continue
            g.put(split, yy, "│", DIVIDER_DIM, BLACK)
        for xx in range(self.safe_x0, self.safe_x1 + 1):
            g.put(xx, dy, "─", DIVIDER_DIM, BLACK)
        g.put(split, dy, "┼", DIVIDER_HI, BLACK)

    def _draw_compact_counts(self, g, x: int, y: int, lane: SortLane, limit_x: int) -> None:
        items = (
            ("cmp", lane.comparisons),
            ("swp", lane.swaps),
            ("wri", lane.writes),
        )
        cx = x
        for name, val in items:
            text = f"{name} {val}"
            if cx + len(text) > limit_x:
                break
            for k, ch in enumerate(text):
                is_digit = "0" <= ch <= "9"
                g.put(cx + k, y, ch, VALUE_BRIGHT if is_digit else LABEL_DIM, BLACK)
            cx += len(text) + 3

    def _draw_lane(self, g, lane: SortLane, lane_idx: int, geom) -> None:
        lx, lw, hdr_y, cnt_y, ptr_y, btop, bbot, prog_y, bx0 = geom
        clip_x0 = max(self.safe_x0, lx)
        clip_x1 = min(self.safe_x1, lx + lw - 1)
        if clip_x0 > clip_x1:
            return
        cols = self.cols
        tx = bx0 if self.quad else clip_x0
        bar_end = min(clip_x1, bx0 + self.span - 1)

        # Lane header: algorithm name + podium / DNF badge (or live %)
        if hdr_y is not None and self.safe_y0 <= hdr_y <= self.safe_y1:
            is_winner = lane.finished and lane.finish_place == 1
            is_dnf = lane.finished and lane.gave_up
            for k, ch in enumerate(lane.name):
                px = tx + k
                if px > bar_end:
                    break
                if is_winner:
                    pulse = 0.88 + 0.12 * math.sin(self.time * 3.6 + k * 0.4)
                    col = scale_color(WINNER_GOLD, pulse)
                elif is_dnf:
                    col = PHASE_DNF
                else:
                    col = shimmer_title_color(self.time, k + lane_idx * 3)
                g.put(px, hdr_y, ch, col, BLACK)

            if is_dnf:
                badge = "✗ DNF (LOL)"
                bx = bar_end - len(badge) + 1
                if bx >= tx + len(lane.name) + 2 and bx >= clip_x0:
                    pulse = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(self.time * 9.0))
                    color = scale_color(PHASE_DNF, pulse)
                    for k, ch in enumerate(badge):
                        g.put(bx + k, hdr_y, ch, color, BLACK)
            elif lane.finished and lane.finish_place > 0:
                place = min(4, lane.finish_place) - 1
                badge = ORDINALS[place]
                bx = bar_end - len(badge) + 1
                if bx >= tx + len(lane.name) + 2 and bx >= clip_x0:
                    age = self.time - lane.finished_at
                    if age < 0.8:
                        pulse = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(age * 22.0))
                    else:
                        pulse = 0.90 + 0.10 * math.sin(self.time * 2.6 + lane_idx * 0.9)
                    color = scale_color(BADGE_COLORS[place], pulse)
                    for k, ch in enumerate(badge):
                        g.put(bx + k, hdr_y, ch, color, BLACK)
            elif self.phase == "race":
                if lane.key == "bogo":
                    pct_text = "???%"
                    pct_col = PHASE_SHUFFLE
                else:
                    pct = int(round(100.0 * lane.pc / max(1, lane.total_ops)))
                    pct_text = f"{pct:3d}%"
                    pct_col = LABEL_DIM
                bx = bar_end - len(pct_text) + 1
                if bx >= tx + len(lane.name) + 2 and bx >= clip_x0:
                    for k, ch in enumerate(pct_text):
                        g.put(bx + k, hdr_y, ch, pct_col, BLACK)

        # Compact live counters + complexity hint on the right
        if cnt_y is not None and self.safe_y0 <= cnt_y <= self.safe_y1:
            comp = lane.complexity
            cx_comp = bar_end - len(comp) + 1
            count_limit = cx_comp - 2 if cx_comp > tx + 24 else bar_end + 1
            self._draw_compact_counts(g, tx, cnt_y, lane, limit_x=count_limit)
            if cx_comp > tx + 24 and cx_comp >= clip_x0:
                for k, ch in enumerate(comp):
                    g.put(cx_comp + k, cnt_y, ch, LABEL_DIM, BLACK)

        # Active pointer rail above bars
        if ptr_y is not None and self.phase == "race" and not lane.finished:
            if lane.hl_cmp is not None:
                for idx in set(lane.hl_cmp):
                    if 0 <= idx < self.n:
                        x = bx0 + 2 * idx
                        if clip_x0 <= x <= clip_x1:
                            g.put(x, ptr_y, "▼", COMPARE_WHITE, BLACK)
            if 0 <= lane.hl_pivot < self.n:
                x = bx0 + 2 * lane.hl_pivot
                if clip_x0 <= x <= clip_x1:
                    g.put(x, ptr_y, "◆", PIVOT_MAGENTA, BLACK)

        # Bars
        phase = self.phase
        n = self.n
        sweep_age = (self.time - lane.finished_at) if (lane.finished and not lane.gave_up) else -1.0
        sweeping = lane.finished and not lane.gave_up and 0.0 <= sweep_age < SWEEP_TIME
        sweep_x = (sweep_age / SWEEP_TIME) * max(1, n - 1) if sweeping else -100.0

        for i in range(n):
            x = bx0 + 2 * i
            if x < clip_x0 or x > clip_x1 or x >= cols:
                continue
            if phase == "shuffle":
                value = self.shuffle_arr[i]
                color = SWAP_AMBER if (self.shuffle_hl is not None and i in self.shuffle_hl) else self.rainbow[value]
                pulse = 1.0
            elif lane.finished:
                value = lane.arr[i]
                color = self.rainbow[value]
                if lane.gave_up:
                    pulse = 0.62
                elif sweeping:
                    pulse = 1.0
                    d = abs(i - sweep_x)
                    if d < SWEEP_HALF_WIDTH:
                        f = 1.0 - d / SWEEP_HALF_WIDTH
                        f = f * f * (3.0 - 2.0 * f)
                        color = lerp_color(color, SWEEP_TINT, f * 0.90)
                else:
                    pulse = 0.94 + 0.06 * math.sin(self.time * 3.0 + lane_idx * 1.1 + i * 0.14)
            else:
                value = lane.arr[i]
                if lane.hl_swap is not None and i in lane.hl_swap:
                    color = SWAP_AMBER
                elif lane.hl_pivot == i:
                    color = PIVOT_MAGENTA
                elif lane.hl_cmp is not None and i in lane.hl_cmp:
                    color = COMPARE_WHITE
                elif lane.confirmed[i]:
                    color = lerp_color(self.rainbow[value], SORTED_GREEN, 0.34)
                else:
                    color = self.rainbow[value]
                pulse = 1.0
            draw_bar(g, x, btop, bbot, value, n, color, pulse)

        # Slim per-lane progress bar below the bars
        if prog_y is not None and self.safe_y0 <= prog_y <= self.safe_y1:
            pwidth = bar_end - bx0 + 1
            if pwidth > 0:
                if phase == "shuffle":
                    progress = 0.0
                elif lane.finished:
                    progress = 1.0
                elif lane.key == "bogo":
                    # Erratic jittering progress bar for bogosort!
                    progress = 0.06 + 0.14 * (0.5 + 0.5 * math.sin(self.time * 7.5))
                else:
                    progress = lane.pc / max(1, lane.total_ops)
                filled = int(round(max(0.0, min(1.0, progress)) * pwidth))
                if lane.finished and lane.gave_up:
                    fill_col = PHASE_DNF
                elif lane.finished and lane.finish_place == 1:
                    fill_col = WINNER_GOLD
                elif lane.key == "bogo":
                    fill_col = PHASE_SHUFFLE
                else:
                    fill_col = TRACK_FILL
                for k in range(pwidth):
                    x = bx0 + k
                    if x > clip_x1:
                        break
                    if k < filled:
                        g.put(x, prog_y, "━", fill_col, BLACK)
                    else:
                        g.put(x, prog_y, "─", TRACK_DIM, BLACK)
