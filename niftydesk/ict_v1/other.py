"""Two distinct, one-sided research hypotheses. Neither inherits the raid event order."""

from __future__ import annotations

from .bars import Bar, Gap, force, fvg, swing
from .config import V1
from .events import Machine


class Afternoon(Machine):
    evidence = ("E05.sweep", "E05.levels", "E05.opposite", "IN.afternoon", "IN.bias", "IN.session")

    def on_bar(self, b: Bar) -> None:
        self.side = 1
        if self.m < V1.pm_start:
            return
        if self.m == V1.pm_start:
            if self.context.bias != 1:
                self.finish("NO_BULLISH_BIAS")
                return
            a, c = self.frames[15][-2:]
            self.level("session_open", self.frames[1][0].o, known=1)
            self.level("boundary_close", c.c)
            if c.c <= self.levels["session_open"] or max(a.l, c.l) > min(a.h, c.h):
                self.finish("NO_ADVANCING_PAUSE")
                return
            self.emit("FIRST_LOW", "AFTERNOON_CONTEXT")
        if self.state == "FIRST_LOW" and self.m % 5 == 0:
            triple = self.frames[5][-3:]
            if triple[1].start >= V1.pm_start and swing(*triple, -1):
                self.level("liquidity", triple[1].l)
                self.facts["low_start"] = self.time(triple[1].start)
                self.emit("UNDERCUT", "FIRST_LOW_CONFIRMED")
        elif self.state == "UNDERCUT" and b.l < self.levels["liquidity"]:
            self.level("protection", b.l)
            target = self.book.draw(1, self.frames[1][-2].c, kinds=("prior", "swing"))
            if target is None:
                self.finish("NO_TARGET")
                return
            self.reference("target", target)
            if not self.invalid(b):
                self.finish("DIRECT_SWEEP", signal=True)


class Opening(Machine):
    evidence = (
        "E15.shift",
        "E15.wait",
        "E15.reclaim",
        "E15.objective",
        "E15.bounds",
        "IN.bias",
        "IN.session",
        "IN.open",
        "IN.overhead",
        "ENG.force",
        "ENG.gap",
    )
    gap: Gap

    def on_bar(self, b: Bar) -> None:
        self.side = 1
        if self.context.bias != 1:
            self.finish("NO_BULLISH_BIAS")
            return
        if self.m > V1.opening_minutes or self.m > self.until:
            self.finish(
                {"WATCH": "OPEN_WINDOW_END", "SWEEP": "NO_SWEEP", "RECLAIM": "NO_RECLAIM"}[self.state]
            )
            return
        if self.state == "WATCH":
            self.watch()
        elif self.state == "SWEEP":
            if b.h >= self.levels["target"]:
                self.finish("TARGET_FIRST")
            elif b.l < self.levels["liquidity"]:
                self.level("protection", b.l)
                high = max(self.context.prior.high, max(x.h for x in self.frames[1]))
                self.level("range_high", high)
                self.level("midpoint", (high + b.l) / 2)
                if self.levels["target"] <= self.levels["midpoint"]:
                    self.finish("TARGET_NOT_PREMIUM")
                    return
                self.until = min(self.last, V1.opening_minutes, self.m + V1.reclaim_minutes)
                self.facts["sweep_at"] = self.time(self.m)
                self.emit("RECLAIM", "LATER_LOW_RUN")
            elif self.gap.overlaps(b) and not self.facts.get("first_touch"):
                self.facts["first_touch"] = self.time(self.m)
                self.emit("SWEEP", "EARLY_TOUCH_IGNORED")
        elif (
            not self.invalid(b)
            and self.gap.overlaps(b)
            and self.gap.low <= b.c < self.levels["midpoint"]
        ):
            self.finish("OPENING_RECLAIM", signal=True)

    def watch(self) -> None:
        bars = self.frames[1]
        self.until = min(self.last, V1.opening_minutes)
        if len(bars) < V1.energy_lookback + 2:
            return
        a, middle, c = bars[-3:]
        gap = fvg(a, middle, c)
        if not gap or gap.direction != 1 or not swing(a, middle, c, -1):
            return
        pivot = self.book.latest(1, 1, before=middle.start)
        if not pivot or c.h <= pivot.price:
            return
        energetic, baseline = force(bars, 1, offset=1)
        if not energetic:
            return
        self.facts.update(shift_at=self.time(self.m), body=middle.c - middle.o, median_body=baseline)
        self.reference("pivot", pivot)
        self.level("liquidity", middle.l)
        self.level("shift_high", c.h)
        self.gap = gap
        self.zone(gap)
        target = self.book.draw(1, c.h, kinds=("gap",))
        if target is None:
            # One qualifying shift is the session's attempt, even if no objective is available.
            self.finish("NO_OVERHEAD_GAP")
            return
        self.reference("target", target)
        self.until = min(self.last, V1.opening_minutes, self.m + V1.sweep_minutes)
        self.emit("SWEEP", "SHIFT_AND_GAP")
