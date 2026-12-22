"""Full-screen sorting-algorithm visualizer."""

from __future__ import annotations

import math

from .base import BLACK, Animation, lerp_color, rgb, scale_color
from .sorting import (
    ALGORITHMS,
    COMPARE_WHITE,
    HL_MIN_HOLD,
    LABEL_DIM,
    PHASE_DNF,
    PHASE_DONE,
    PHASE_SHUFFLE,
    PHASE_SORT,
    PIVOT_MAGENTA,
    SORTED_GREEN,
    SWAP_AMBER,
    SWEEP_TINT,
    TRACK_DIM,
    TRACK_FILL,
    VALUE_BRIGHT,
    SortLane,
    draw_bar,
    draw_labeled_counts,
    make_shuffle,
    rainbow_table,
    shimmer_title_color,
)

SHUFFLE_TIME = 1.5
READY_TIME = 0.8
SWEEP_TIME = 1.5
HOLD_TIME = 0.9
SWEEP_HALF_WIDTH = 7.0


class SortAnimation(Animation):
    name = "sort"
    description = (
        "Sorting visualizer: rainbow bars cycle through 17 algorithms including quicksort, "
        "timsort, bitonic, comb, cycle, gnome and bogosort with live counters and pointer rail"
    )

    # ------------------------------------------------------------------ setup
    def reset(self) -> None:
        cols, rows = self.cols, self.rows
        # Pixel shift can clip up to 14 px from each edge, so keep all glyphs one
        # row inside the top/bottom and two columns inside the left/right edges.
        self.safe_x0 = 2
        self.safe_x1 = cols - 3
        self.safe_y0 = 1
        self.safe_y1 = rows - 2
        self.drawable = self.safe_x0 <= self.safe_x1 and self.safe_y0 <= self.safe_y1
        safe_w = self.safe_x1 - self.safe_x0 + 1 if self.drawable else 0
        if not self.drawable:
            self.full = False
            self.n = 1
            self.header_y = None
            self.counters_y = None
            self.pointer_y = None
            self.footer_y = None
            self.bar_top = 0
            self.bar_bottom = -1
            self.span = 1
            self.x0 = 0
            self.bar_end = -1
        else:
            max_n = max(1, (safe_w + 1) // 2)
            self.full = cols >= 44 and rows >= 12
            if self.full:
                self.n = max(8, min(96, max_n))
                self.header_y: int | None = 1
                self.counters_y: int | None = 2
                self.pointer_y: int | None = 3
                self.bar_top = 4
                self.bar_bottom = rows - 3
                self.footer_y: int | None = rows - 2
            else:
                self.n = max(1, min(96, max_n))
                self.header_y = None
                self.counters_y = None
                self.pointer_y = None
                self.bar_top = self.safe_y0
                self.bar_bottom = self.safe_y1
                self.footer_y = None
            if self.bar_bottom < self.bar_top:
                self.bar_bottom = self.bar_top
            self.span = 2 * self.n - 1
            self.x0 = self.safe_x0 + max(0, (safe_w - self.span) // 2)
            self.bar_end = self.x0 + self.span - 1
        self.rainbow = rainbow_table(self.n)
        self.algo_index = 0
        self._load_algorithm(0)

    def _load_algorithm(self, index: int) -> None:
        self.algo_index = index
        self.algo_key, self.algo_name, self.algo_complexity, self.algo_target = ALGORITHMS[index]
        shuffle_ops, shuffled = make_shuffle(self.n, self.rng)
        self.shuffle_ops = shuffle_ops
        self.shuffle_arr = list(range(self.n))
        self.shuffle_pc = 0
        self.shuffle_acc = 0.0
        self.shuffle_hl: tuple[int, ...] | None = None
        self.shuffle_win: tuple[int, ...] | None = None
        self.shuffle_hl_t = -1.0
        self.lane = SortLane(self.algo_key, shuffled, self.rainbow, rng=self.rng)
        self.phase = "shuffle"
        self.phase_t = 0.0
        self.op_acc = 0.0

    def _begin_sweep(self) -> None:
        self.phase = "sweep"
        self.phase_t = 0.0
        self.lane.clear_highlights()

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
                self.lane.arr = list(self.shuffle_arr)
                self.phase = "ready"
                self.phase_t = 0.0
        elif self.phase == "ready":
            if self.phase_t >= READY_TIME:
                self.phase = "sort"
                self.phase_t = 0.0
                self.op_acc = 0.0
                self.lane.hl_commit_t = -1.0
        elif self.phase == "sort":
            lane = self.lane
            prim = lane.prim_count
            if prim <= 0:
                lane.apply_budget(0, self.phase_t)
                if lane.pc >= lane.total_ops:
                    lane.finished = True
            else:
                rate = prim / max(0.1, self.algo_target)
                self.op_acc += dt * rate
                k = int(self.op_acc)
                self.op_acc -= k
                if k > 64:
                    k = 64
                lane.apply_budget(k, self.phase_t)
                if lane.pc >= lane.total_ops:
                    lane.apply_budget(0, self.phase_t)
                    lane.finished = True
            if lane.finished:
                if lane.gave_up:
                    self.lane.clear_highlights()
                    self.phase = "dnf"
                    self.phase_t = 0.0
                else:
                    self._begin_sweep()
        elif self.phase == "dnf":
            if self.phase_t >= 2.0:
                self._load_algorithm((self.algo_index + 1) % len(ALGORITHMS))
        elif self.phase == "sweep":
            if self.phase_t >= SWEEP_TIME:
                self.phase = "hold"
                self.phase_t = 0.0
        elif self.phase == "hold":
            if self.phase_t >= HOLD_TIME:
                self._load_algorithm((self.algo_index + 1) % len(ALGORITHMS))
        self._draw()

    # ------------------------------------------------------------------ drawing
    def _phase_label(self) -> tuple[str, int]:
        if self.phase in ("shuffle", "ready"):
            return "SHUFFLE", PHASE_SHUFFLE
        if self.phase == "sort":
            return "SORTING", PHASE_SORT
        if self.phase == "dnf":
            return "GAVE UP (n!)", PHASE_DNF
        return "SORTED!", PHASE_DONE

    def _draw(self) -> None:
        g = self.grid
        g.reset()
        if not self.drawable:
            return
        cols = self.cols
        phase = self.phase
        x0 = self.x0
        n = self.n
        top, bottom = self.bar_top, self.bar_bottom
        lane = self.lane

        if phase in ("shuffle", "ready"):
            arr = self.shuffle_arr
            hl_swap = self.shuffle_hl if phase == "shuffle" else None
            for i in range(n):
                x = x0 + 2 * i
                if x >= cols:
                    break
                value = arr[i]
                if hl_swap is not None and i in hl_swap:
                    color = SWAP_AMBER
                else:
                    color = self.rainbow[value]
                draw_bar(g, x, top, bottom, value, n, color)
        elif phase == "sort":
            arr = lane.arr
            for i in range(n):
                x = x0 + 2 * i
                if x >= cols:
                    break
                color, pulse, _ = lane.bar_style(i, self.time)
                draw_bar(g, x, top, bottom, arr[i], n, color, pulse)
        else:
            arr = lane.arr
            if phase == "sweep":
                sx = (min(1.0, self.phase_t / SWEEP_TIME)) * max(1, n - 1)
            else:
                sx = -100.0
            for i in range(n):
                x = x0 + 2 * i
                if x >= cols:
                    break
                value = arr[i]
                color = self.rainbow[value]
                pulse = 1.0
                if phase == "sweep":
                    d = abs(i - sx)
                    if d < SWEEP_HALF_WIDTH:
                        f = 1.0 - d / SWEEP_HALF_WIDTH
                        f = f * f * (3.0 - 2.0 * f)
                        color = lerp_color(color, SWEEP_TINT, f * 0.92)
                else:
                    pulse = 0.94 + 0.06 * math.sin(self.time * 3.2 + i * 0.18)
                draw_bar(g, x, top, bottom, value, n, color, pulse)

        if self.full:
            self._draw_header(g)
            self._draw_counters(g)
            self._draw_pointers(g)
            self._draw_footer(g)

    def _draw_header(self, g) -> None:
        y = self.header_y
        if y is None or not (0 <= y < self.rows):
            return
        x = self.x0
        for k, ch in enumerate(self.algo_name):
            g.put(x + k, y, ch, shimmer_title_color(self.time, k), BLACK)
        x += len(self.algo_name) + 3
        for k, ch in enumerate(self.algo_complexity):
            g.put(x + k, y, ch, LABEL_DIM, BLACK)
        ntext = f"n={self.n}"
        nx = self.bar_end - len(ntext) + 1
        if nx >= self.x0:
            for k, ch in enumerate(ntext):
                g.put(nx + k, y, ch, rgb(96, 150, 180), BLACK)

    def _draw_counters(self, g) -> None:
        y = self.counters_y
        if y is None or not (0 <= y < self.rows):
            return
        lane = self.lane
        items = [
            ("comparisons", lane.comparisons),
            ("swaps", lane.swaps),
            ("writes", lane.writes),
            ("step", lane.steps),
        ]
        end_x = draw_labeled_counts(g, self.x0, y, items, limit_x=self.bar_end + 1)
        phase_text, phase_col = self._phase_label()
        px = self.bar_end - len(phase_text) + 1
        if px > end_x + 1 and px >= 0:
            pulse = 0.84 + 0.16 * math.sin(self.time * 4.0)
            col = scale_color(phase_col, pulse)
            for k, ch in enumerate(phase_text):
                g.put(px + k, y, ch, col, BLACK)

    def _draw_pointers(self, g) -> None:
        y = self.pointer_y
        if y is None or not (0 <= y < self.rows):
            return
        if self.phase != "sort":
            return
        lane = self.lane
        if lane.hl_cmp is not None:
            for idx in set(lane.hl_cmp):
                if 0 <= idx < self.n:
                    x = self.x0 + 2 * idx
                    if 0 <= x < self.cols:
                        g.put(x, y, "▼", COMPARE_WHITE, BLACK)
        pivot = lane.hl_pivot
        if 0 <= pivot < self.n:
            x = self.x0 + 2 * pivot
            if 0 <= x < self.cols:
                g.put(x, y, "◆", PIVOT_MAGENTA, BLACK)

    def _draw_footer(self, g) -> None:
        y = self.footer_y
        if y is None or not (0 <= y < self.rows):
            return
        span = self.bar_end - self.x0 + 1
        if span <= 0:
            return
        if self.phase in ("shuffle", "ready"):
            progress = 0.0
        elif self.phase == "sort":
            progress = self.lane.pc / max(1, self.lane.total_ops)
        elif self.phase == "dnf":
            progress = 1.0
        else:
            progress = 1.0
        progress = max(0.0, min(1.0, progress))

        legend = [
            (COMPARE_WHITE, "▪ cmp"),
            (SWAP_AMBER, "▪ swap"),
            (PIVOT_MAGENTA, "▪ piv"),
            (SORTED_GREEN, "▪ sorted"),
        ]
        legend_len = sum(len(text) for _, text in legend) + (len(legend) - 1) * 2
        show_legend = span >= legend_len + 16
        pwidth = span - legend_len - 2 if show_legend else span
        fill_col = PHASE_DNF if self.phase == "dnf" else TRACK_FILL
        if pwidth > 0:
            filled = int(round(progress * pwidth))
            for k in range(pwidth):
                x = self.x0 + k
                if x >= self.cols:
                    break
                if k < filled:
                    g.put(x, y, "━", fill_col, BLACK)
                else:
                    g.put(x, y, "─", TRACK_DIM, BLACK)
        if show_legend:
            x = self.x0 + pwidth + 2
            for col, text in legend:
                for ch in text:
                    if x >= self.cols:
                        break
                    if ch == "▪":
                        g.put(x, y, ch, col, BLACK)
                    else:
                        g.put(x, y, ch, LABEL_DIM, BLACK)
                    x += 1
                if x >= self.cols:
                    break
                x += 2
