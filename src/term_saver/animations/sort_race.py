"""2x2 sorting-algorithm race on one shared shuffle."""

from __future__ import annotations

import math

from .base import BLACK, Animation, rgb, scale_color
from .sorting import (
    DIVIDER_DIM,
    HL_MIN_HOLD,
    LABEL_DIM,
    PHASE_DONE,
    PHASE_SHUFFLE,
    PHASE_SORT,
    RACE_KEYS,
    SWAP_AMBER,
    TITLE_A,
    SortLane,
    draw_bar,
    draw_labeled_counts,
    make_shuffle,
    rainbow_table,
    shimmer_title_color,
)

SHUFFLE_TIME = 1.1
HOLD_TIME = 2.0
TARGET_SECONDS = 18.0
ORDINALS = ("1st", "2nd", "3rd", "4th")
BADGE_COLORS = (
    rgb(255, 228, 120),
    rgb(214, 232, 250),
    rgb(236, 160, 96),
    rgb(120, 240, 190),
)


class SortRaceAnimation(Animation):
    name = "sort-race"
    description = (
        "2x2 sorting race: quicksort, mergesort, heapsort and insertion sort get the same "
        "shuffle and equal ops per tick, with live counters and 1st-4th finish badges"
    )

    # ------------------------------------------------------------------ setup
    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        # Pixel shift can clip up to 14 px from each edge: keep all glyphs one row
        # inside the top/bottom and two columns inside the left/right edges.
        self.safe_x0 = 2
        self.safe_x1 = cols - 3
        self.safe_y0 = 1
        self.safe_y1 = rows - 2
        safe_w = self.safe_x1 - self.safe_x0 + 1
        safe_h = self.safe_y1 - self.safe_y0 + 1
        self.quad = cols >= 90 and rows >= 24 and safe_w >= 20 and safe_h >= 16
        self.title_y: int | None = None
        self.divider_x: int | None = None
        self.divider_y: int | None = None
        if self.quad:
            self.drawable = True
            self.title_y = self.safe_y0
            avail_w = safe_w - 1
            left_w = avail_w // 2
            right_w = avail_w - left_w
            left_x = self.safe_x0
            self.divider_x = left_x + left_w
            right_x = self.divider_x + 1
            qy0 = self.safe_y0 + 1
            qy1 = self.safe_y1
            qh = qy1 - qy0 + 1
            avail_h = qh - 1
            top_h = avail_h // 2
            bottom_h = avail_h - top_h
            top_start = qy0
            top_end = top_start + top_h - 1
            self.divider_y = top_end + 1
            bottom_start = self.divider_y + 1
            bottom_end = qy1
            min_w = min(left_w, right_w)
            self.n = max(1, min(44, max(6, (min_w - 6) // 2)))
            span = 2 * self.n - 1

            def geom(lx: int, lw: int, hdr: int, cnt: int, btop: int, bbot: int):
                return (lx, lw, hdr, cnt, btop, bbot, lx + max(0, (lw - span) // 2))

            self.lane_geoms = [
                geom(left_x, left_w, top_start, top_start + 1, top_start + 2, top_end),
                geom(right_x, right_w, top_start, top_start + 1, top_start + 2, top_end),
                geom(left_x, left_w, bottom_start, bottom_start + 1, bottom_start + 2, bottom_end),
                geom(right_x, right_w, bottom_start, bottom_start + 1, bottom_start + 2, bottom_end),
            ]
            self.span = span
        else:
            self.drawable = safe_w >= 1 and safe_h >= 1
            if not self.drawable:
                self.n = 1
                self.span = 1
                g = (0, 0, None, None, 0, -1, 0)
                self.lane_geoms = [g, g, g, g]
            else:
                max_n = max(1, (safe_w + 1) // 2)
                self.n = max(1, min(44, max_n))
                self.span = 2 * self.n - 1
                if safe_h >= 4:
                    hdr, cnt = self.safe_y0, self.safe_y0 + 1
                    btop, bbot = self.safe_y0 + 2, self.safe_y1
                elif safe_h >= 2:
                    hdr, cnt = self.safe_y0, None
                    btop, bbot = self.safe_y0 + 1, self.safe_y1
                else:
                    hdr, cnt = None, None
                    btop, bbot = self.safe_y0, self.safe_y1
                bx0 = self.safe_x0 + max(0, (safe_w - self.span) // 2)
                g = (self.safe_x0, safe_w, hdr, cnt, btop, bbot, bx0)
                self.lane_geoms = [g, g, g, g]
        self.rainbow = rainbow_table(self.n)
        self.round_no = 0
        self.place_counter = 0
        self.finish_order: list[int] = []
        self.lanes: list[SortLane] = []
        self._start_round()

    def _start_round(self) -> None:
        self.round_no += 1
        shuffle_ops, shuffled = make_shuffle(self.n, self.rng)
        self.shuffle_ops = shuffle_ops
        self.shuffled_arr = shuffled
        self.shuffle_arr = list(range(self.n))
        self.shuffle_pc = 0
        self.shuffle_acc = 0.0
        self.shuffle_hl: tuple[int, ...] | None = None
        self.shuffle_win: tuple[int, ...] | None = None
        self.shuffle_hl_t = -1.0
        self.lanes = [SortLane(key, shuffled, self.rainbow) for key in RACE_KEYS]
        max_prim = max((lane.prim_count for lane in self.lanes), default=0)
        self.race_rate = max(2.0, max_prim / TARGET_SECONDS) if max_prim > 0 else 0.0
        self.race_acc = 0.0
        self.race_time = 0.0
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
                self.place_counter = 0
                self.finish_order = []
        elif self.phase == "race":
            self.race_time += dt
            if self.race_rate > 0.0:
                self.race_acc += self.race_rate * dt
                k = int(self.race_acc)
                self.race_acc -= k
            else:
                k = 0
            if k > 64:
                k = 64
            for idx, lane in enumerate(self.lanes):
                if lane.finished:
                    continue
                lane.apply_budget(k, self.race_time)
                if lane.pc >= lane.total_ops:
                    lane.finished = True
                if lane.finished and lane.finish_place == 0:
                    self.place_counter += 1
                    lane.finish_place = self.place_counter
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
        prefix = f"n={self.n}  ROUND {self.round_no}  "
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
        if split is None or dy is None:
            return
        top = self.safe_y0 + 1
        for yy in range(top, self.safe_y1 + 1):
            if yy == dy:
                continue
            g.put(split, yy, "│", DIVIDER_DIM, BLACK)
        for xx in range(self.safe_x0, self.safe_x1 + 1):
            g.put(xx, dy, "─", DIVIDER_DIM, BLACK)
        g.put(split, dy, "┼", DIVIDER_DIM, BLACK)

    def _draw_lane(self, g, lane: SortLane, lane_idx: int, geom) -> None:
        lx, lw, hdr_y, cnt_y, btop, bbot, bx0 = geom
        clip_x0 = max(self.safe_x0, lx)
        clip_x1 = min(self.safe_x1, lx + lw - 1)
        if clip_x0 > clip_x1:
            return
        rows = self.rows
        cols = self.cols
        tx = lx + 2 if self.quad else clip_x0

        if hdr_y is not None and self.safe_y0 <= hdr_y <= self.safe_y1:
            for k, ch in enumerate(lane.name):
                px = tx + k
                if px > clip_x1:
                    break
                g.put(px, hdr_y, ch, shimmer_title_color(self.time, k + lane_idx * 3), BLACK)
            if lane.finished and lane.finish_place > 0:
                place = min(4, lane.finish_place) - 1
                badge = f"✓ {ORDINALS[place]}"
                bx = clip_x1 - len(badge) - 1
                if bx >= tx + len(lane.name) + 1 and bx >= clip_x0 and bx + len(badge) - 1 <= clip_x1:
                    age = self.time - lane.finished_at
                    if age < 0.7:
                        pulse = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(age * 24.0))
                    else:
                        pulse = 0.92 + 0.08 * math.sin(self.time * 2.5 + lane_idx * 0.9)
                    color = scale_color(BADGE_COLORS[place], pulse)
                    for k, ch in enumerate(badge):
                        g.put(bx + k, hdr_y, ch, color, BLACK)

        if cnt_y is not None and self.safe_y0 <= cnt_y <= self.safe_y1:
            items = [
                ("cmp", lane.comparisons),
                ("swp", lane.swaps),
                ("wri", lane.writes),
                ("stp", lane.steps),
            ]
            draw_labeled_counts(g, tx, cnt_y, items, limit_x=clip_x1 + 1)

        phase = self.phase
        n = self.n
        for i in range(n):
            x = bx0 + 2 * i
            if x < clip_x0 or x > clip_x1 or x >= cols:
                continue
            if phase == "shuffle":
                value = self.shuffle_arr[i]
                if self.shuffle_hl is not None and i in self.shuffle_hl:
                    color = SWAP_AMBER
                else:
                    color = self.rainbow[value]
                pulse = 1.0
            elif lane.finished:
                value = lane.arr[i]
                color = self.rainbow[value]
                pulse = 0.93 + 0.07 * math.sin(self.time * 3.0 + lane_idx * 1.1 + i * 0.04)
            else:
                value = lane.arr[i]
                color, pulse, _ = lane.bar_style(i, self.time)
            draw_bar(g, x, btop, bbot, value, n, color, pulse)
