"""Small causal primitives shared by each strategy. Times are IST minute starts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from math import isfinite
from statistics import median

import numpy as np

from ..domain import C, Day, H, L, O, stamp
from .config import V1


@dataclass(frozen=True, slots=True)
class Bar:
    start: int
    width: int
    o: float
    h: float
    l: float
    c: float

    def __post_init__(self):
        if self.start < 0 or self.width <= 0 or self.start % self.width:
            raise ValueError("Bars must align to 09:15.")
        if not (
            0 < self.l <= min(self.o, self.c) <= max(self.o, self.c) <= self.h
            and all(map(isfinite, (self.o, self.h, self.l, self.c)))
        ):
            raise ValueError("Invalid NIFTY 50 OHLC.")

    @property
    def end(self) -> int:
        return self.start + self.width

    def extreme(self, side: int) -> float:
        return self.h if side > 0 else self.l

    def hits(self, side: int, price: float, *, strict: bool = False) -> bool:
        delta = side * (self.extreme(side) - price)
        return delta > 0 if strict else delta >= 0


@dataclass(frozen=True, slots=True)
class Level:
    side: int  # +1 high, -1 low
    price: float
    width: int
    centre: int
    known: int
    date: str
    kind: str = "swing"
    touched: bool = False

    def time(self, *, confirmed: bool = True) -> str:
        return stamp(self.date, self.known if confirmed else self.centre).isoformat()


@dataclass(frozen=True, slots=True)
class Gap:
    direction: int
    low: float
    high: float
    start: int
    width: int

    @property
    def known(self) -> int:
        return self.start + 3 * self.width

    @property
    def near(self) -> float:
        return self.high if self.direction > 0 else self.low

    def overlaps(self, b: Bar) -> bool:
        return b.h >= self.low and b.l <= self.high

    def body_holds(self, b: Bar) -> bool:
        if self.direction > 0:
            return min(b.o, b.c) >= self.low
        return max(b.o, b.c) <= self.high

    def as_target(self, date: str) -> Level:
        return Level(
            -self.direction, self.near, self.width, self.start + self.width, self.known, date, "gap"
        )


def consecutive(a: Bar, b: Bar, c: Bar) -> bool:
    return a.width == b.width == c.width and a.end == b.start and b.end == c.start


def swing(a: Bar, b: Bar, c: Bar, side: int) -> bool:
    """Must have the right-hand bar. Equality does not confirm either pivot."""
    return consecutive(a, b, c) and dominates(a.extreme(side), b.extreme(side), c.extreme(side), side)


def dominates(a: float, b: float, c: float, side: int) -> bool:
    return b > max(a, c) if side > 0 else b < min(a, c)


def fvg(a: Bar, b: Bar, c: Bar) -> Gap | None:
    """E06.bull / E06.bear with the additional middle-candle bridge in ENG.gap."""
    if not consecutive(a, b, c):
        return None
    if a.h < c.l and a.h < b.h < c.h and b.l <= a.h and b.h >= c.l and b.c > b.o:
        return Gap(1, a.h, c.l, a.start, a.width)
    if a.l > c.h and a.l > b.l > c.l and b.h >= a.l and b.l <= c.h and b.c < b.o:
        return Gap(-1, c.h, a.l, a.start, a.width)
    return None


def force(bars: list[Bar], side: int, offset: int = 0) -> tuple[bool, float | None]:
    """Return the energetic-body decision and the baseline known before its open."""
    end = len(bars) - 1 - offset
    n = V1.energy_lookback
    if end < n:
        return False, None
    reference = float(median(abs(b.c - b.o) for b in bars[end - n : end]))
    b = bars[end]
    return side * (b.c - b.o) > reference, reference


class Frames:
    """Only a growing, gap-free prefix is visible. Never provide the full Day here."""

    def __init__(self):
        self.by_width: dict[int, list[Bar]] = {w: [] for w in (*V1.ladder, V1.higher_minutes)}

    def __getitem__(self, width: int) -> list[Bar]:
        return self.by_width[width]

    def add(self, b: Bar) -> None:
        minute = self[1]
        if b.width != 1 or b.start != len(minute):
            raise ValueError("Expected the next contiguous minute from the open.")
        minute.append(b)
        for w, completed in self.by_width.items():
            if w == 1 or b.end % w:
                continue
            part = minute[-w:]
            completed.append(
                Bar(b.end - w, w, part[0].o, max(x.h for x in part), min(x.l for x in part), b.c)
            )


@dataclass(frozen=True, slots=True)
class Daily:
    date: str
    close: int
    high: float
    low: float
    overhead: tuple[Level, ...]

    @classmethod
    def completed(cls, day: Day) -> Daily | None:
        """Call only on a *prior*, finalized Day. An incomplete day breaks warm-up."""
        data = day.index[: day.close, :4]
        if not np.isfinite(data).all():
            return None
        if (
            (data[:, L] <= 0).any()
            or (data[:, L] > np.minimum(data[:, O], data[:, C])).any()
            or (data[:, H] < np.maximum(data[:, O], data[:, C])).any()
        ):
            raise ValueError("Invalid historical index bar.")
        # Only bearish 1m gaps untouched through this prior close can survive overnight.
        overhead = []
        high_after = 0.0
        for i in range(day.close - 1, 1, -1):
            if data[i, H] > high_after and data[i, H] < data[i - 2, L]:
                gap = fvg(*(Bar(j, 1, *map(float, data[j])) for j in range(i - 2, i + 1)))
                if gap and gap.direction == -1:
                    overhead.append(gap.as_target(day.date))
            high_after = max(high_after, float(data[i, H]))
        return cls(
            day.date,
            day.close,
            float(data[:, H].max()),
            float(data[:, L].min()),
            tuple(reversed(overhead)),
        )


@dataclass(frozen=True, slots=True)
class Context:
    prior: Daily
    bias: int
    dates: tuple[str, ...]

    @classmethod
    def before(cls, history: Sequence[Day], date: str) -> Context | None:
        """Check order and dates before inspecting any historical OHLC."""
        dates = [d.date for d in history]
        if any(a >= b for a, b in zip(dates, [*dates[1:], date])):
            raise ValueError("Expected strictly earlier, increasing prior dates.")
        if len(history) < V1.prior_sessions:
            return None
        a, b, c = (Daily.completed(d) for d in history[-V1.prior_sessions :])
        if a is None or b is None or c is None:
            return None
        bias = int(dominates(a.low, b.low, c.low, -1)) - int(dominates(a.high, b.high, c.high, 1))
        return cls(c, bias, (a.date, b.date, c.date))


class Levels:
    """An as-of book. Call advance *after* the strategy sees the completed base bar."""

    def __init__(self, prior: Daily, base: int, opening: bool = False):
        self.base = base
        self.opening = opening
        self.active = [
            Level(1, prior.high, prior.close, 0, prior.close, prior.date, "prior"),
            Level(-1, prior.low, prior.close, 0, prior.close, prior.date, "prior"),
        ]
        if opening:
            self.active.extend(prior.overhead)

    def advance(self, frames: Frames, date: str) -> None:
        b = frames[self.base][-1]
        keep = []
        for p in self.active:
            if b.hits(p.side, p.price, strict=True):
                continue
            if not p.touched and b.hits(p.side, p.price):
                if p.kind == "gap":
                    continue
                p = replace(p, touched=True)
            keep.append(p)
        self.active = keep
        for width in sorted({self.base, 5, V1.higher_minutes}):
            bars = frames[width]
            if b.end % width or len(bars) < 3:
                continue
            triple = bars[-3:]
            middle = triple[1]
            for side in (-1, 1):
                if swing(*triple, side):
                    self.active.append(
                        Level(side, middle.extreme(side), width, middle.start, b.end, date)
                    )
            if width == (1 if self.opening else 5):
                gap = fvg(*triple)
                if gap and (not self.opening or gap.direction == -1):
                    self.active.append(gap.as_target(date))

    def latest(self, side: int, width: int, *, before: int | None = None) -> Level | None:
        return next(
            (
                p
                for p in reversed(self.active)
                if p.kind == "swing"
                and p.side == side
                and p.width == width
                and (before is None or p.known <= before)
            ),
            None,
        )

    def anchor(self, side: int) -> Level | None:
        return self.latest(side, V1.higher_minutes) or next(
            (p for p in self.active if p.kind == "prior" and p.side == side), None
        )

    def draw(self, side: int, beyond: float, *, kinds=("prior", "swing", "gap")) -> Level | None:
        candidates = (
            p
            for p in self.active
            if p.kind in kinds
            and p.side == side
            and not p.touched
            and (p.kind != "swing" or p.width in (5, V1.higher_minutes))
            and side * (p.price - beyond) > 0
        )
        return min(candidates, key=lambda p: (side * p.price, -p.width, p.date, p.known), default=None)
