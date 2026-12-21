"""E02–07 reversal and the E10 research variant. All decisions use closed candles."""

from __future__ import annotations

from .bars import Bar, Gap, Level, force, fvg
from .config import V1
from .events import Machine


class Raid(Machine):
    repeat = True
    evidence = (
        "E02.pool",
        "E02.range",
        "E03.model",
        "E03.pivot",
        "E03.belong",
        "E04.no_gap",
        "E04.no_shift",
        "E04.es",
        "E04.nq",
        "E06.anchor",
        "E06.run",
        "E06.close",
        "E06.leg",
        "E06.rearm",
        "E06.bear",
        "E06.bull",
        "E06.limit",
        "E07.early",
        "E09.stop",
        "E19.bias",
        "IN.session",
        "IN.bias",
        "IN.anchor",
        "ENG.raid",
        "ENG.draw",
        "ENG.force",
        "ENG.gap",
        "ENG.link",
        "ENG.return",
        "ENG.expiry",
        "ENG.ambiguous",
    )
    anchor: Level
    extreme_minute: int
    shift: Bar
    gap: Gap

    def on_bar(self, b: Bar) -> None:
        if self.m > self.until:
            self.finish(
                {"SHIFT": "NO_SHIFT", "GAP": "NO_LINKED_GAP", "RETURN": "NO_RETURN"}[self.state]
            )
            return
        if self.state == "RETURN":
            self.return_to_gap(b)
            return
        if self.state == "GAP" and self.invalid(b):
            return
        if self.m % self.base:
            return
        frame = self.frames[self.base][-1]
        if self.state == "WATCH":
            # A ladder candle straddling cooldown could contain an old raid.
            if frame.start >= max(V1.higher_minutes, self.cool_through):
                self.watch(frame)
        elif self.state == "SHIFT":
            self.await_shift(frame)
        elif self.state == "GAP":
            self.search(final=True)

    def watch(self, b: Bar) -> None:
        candidates = []
        for side in (1, -1):
            pool = self.book.anchor(-side)
            if pool and b.hits(-side, pool.price, strict=True):
                candidates.append((side, pool))
        if len(candidates) > 1:
            for _, pool in candidates:
                self.reference("high" if pool.side == 1 else "low", pool)
            self.finish("BOTH_SIDES_RAIDED")
            return
        if not candidates:
            return
        self.side, self.anchor = candidates[0]
        self.reference("liquidity", self.anchor)
        if self.context.bias == -self.side:
            self.finish("BIAS_CONFLICT")
            return
        self.until = min(self.last, self.m + V1.shift_minutes)
        self.facts["raid_at"] = self.time(self.m)
        self.arm(b, renewed=False)

    def arm(self, b: Bar, *, renewed: bool) -> None:
        side = self.side
        if renewed:
            deadline, first = self.until, self.facts["raid_at"]
            self.clear()
            self.side, self.until = side, deadline
            self.facts["raid_at"] = first
            self.reference("liquidity", self.anchor)
        extreme = b.extreme(-side)
        self.extreme_minute = max(
            x.start for x in self.frames[1][b.start : b.end] if x.extreme(-side) == extreme
        )
        self.facts["extreme_bar"] = self.time(self.extreme_minute)
        self.level("protection", extreme)
        pivot = self.book.latest(side, self.base)
        if pivot is None:
            self.finish("NO_PIVOT")
            return
        self.reference("pivot", pivot)
        if b.hits(side, pivot.price, strict=True):
            self.finish("AMBIGUOUS_RAID_SHIFT")
            return
        origin = self.book.anchor(side)
        if origin is None:
            self.finish("NO_ORIGIN")
            return
        self.reference("origin", origin)
        middle = (extreme + origin.price) / 2
        self.level("midpoint", middle)
        goal = self.book.draw(side, middle)
        if goal is None:
            self.finish("NO_TARGET")
            return
        self.reference("target", goal)
        if b.hits(side, goal.price):
            self.finish("TARGET_FIRST")
            return
        self.emit("SHIFT", "NEW_EXTREME" if renewed else "LIQUIDITY_RAID")

    def await_shift(self, b: Bar) -> None:
        side = self.side
        pivot = self.levels["pivot"]
        if b.hits(side, self.levels["target"]):
            self.finish("TARGET_FIRST")
            return
        if b.hits(-side, self.levels["protection"], strict=True):
            if b.hits(side, pivot, strict=True):
                self.finish("AMBIGUOUS_RAID_SHIFT")
                return
            self.arm(b, renewed=True)
            return
        if side * (b.c - pivot) <= 0:
            if b.hits(side, pivot, strict=True):
                self.emit("SHIFT", "WICK_ONLY")
            return
        energetic, median_body = force(self.frames[self.base], side)
        self.facts.update(body=abs(b.c - b.o), median_body=median_body)
        if not energetic:
            self.finish("WEAK_SHIFT")
            return
        self.shift = b
        self.facts["shift_at"] = self.time(self.m)
        self.level("shift_close", b.c)
        self.level("shift_extreme", b.extreme(side))
        self.until = min(self.last, self.m + self.base)
        self.emit("GAP", "DISPLACED_THROUGH_PIVOT")
        self.search(final=False)

    def linked(self, g: Gap) -> bool:
        # C1 must contain or follow the last minute of the extreme. C2 belongs to
        # the repricing, even when the break itself supplies C3 or comes later.
        if g.direction != self.side or not (self.extreme_minute < g.start + g.width < self.shift.end):
            return False
        lower, upper = sorted((self.levels["protection"], self.levels["shift_extreme"]))
        if not (lower <= g.low < g.high <= upper):
            return False
        if self.side * (g.near - self.levels["midpoint"]) >= 0:
            return False
        # An earlier return after C3 cannot be repurposed into a later entry.
        return not any(b.hits(-self.side, g.near, strict=True) for b in self.frames[1][g.known :])

    def search(self, *, final: bool) -> None:
        checked = []
        widths = V1.ladder if self.base == 5 else (1,)
        for w in widths:
            checked.append(w)
            bars = self.frames[w]
            choices = []
            for i in range(self.extreme_minute // w, len(bars) - 2):
                g = fvg(*bars[i : i + 3])
                if g is not None and self.linked(g):
                    choices.append(g)
            if choices:
                self.gap = min(choices, key=lambda g: (-self.side * g.near, g.known))
                self.zone(self.gap)
                self.facts.update(armed_at=self.time(self.m), searched=tuple(checked))
                self.until = min(self.last, self.m + V1.return_minutes)
                self.emit("RETURN", "LINKED_GAP")
                return
        self.facts["searched"] = tuple(checked)
        if final:
            self.finish("NO_LINKED_GAP")
        else:
            self.emit("GAP", "WAIT_FOR_C3")

    def return_to_gap(self, b: Bar) -> None:
        if self.invalid(b):
            return
        if not self.gap.body_holds(b):
            self.finish("GAP_BODY_FAILURE")
        elif self.gap.overlaps(b) and b.hits(-self.side, self.gap.near, strict=True):
            self.finish("GAP_RETURN", signal=True)


class Ladder(Raid):
    evidence = (*Raid.evidence, "E10.ladder", "E10.stack", "ENG.ladder")
