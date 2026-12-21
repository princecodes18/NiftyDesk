"""Transitions carry the inputs that were available when the decision was taken."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..domain import stamp
from . import __version__
from .bars import Bar, Context, Frames, Gap, Level, Levels
from .config import V1, Strategy

Kind = Literal["state", "reject", "signal"]


@dataclass(frozen=True, slots=True)
class Event:
    strategy: Strategy
    config_hash: str
    date: str
    minute: int
    kind: Kind
    previous: str
    state: str
    reason: str
    direction: int
    evidence: tuple[str, ...]
    until: int
    levels: dict[str, float]
    known_at: dict[str, str]
    facts: dict

    def record(self) -> dict:
        when = stamp(self.date, self.minute).isoformat()
        return {
            "strategy": self.strategy,
            "version": __version__,
            "config_hash": self.config_hash,
            "instrument": V1.instrument,
            "date": self.date,
            "minute": self.minute,
            "decision": when,
            "earliest_execution": when if self.kind == "signal" else None,
            "setup_expiry": stamp(self.date, self.until).isoformat(),
            "kind": self.kind,
            "from": self.previous,
            "state": self.state,
            "reason": self.reason,
            "rejection": self.reason if self.kind == "reject" else None,
            "direction": self.direction,
            "evidence": list(self.evidence),
            "index_levels": dict(self.levels),
            "known_at": dict(self.known_at),
            "facts": dict(self.facts),
        }


class Machine:
    """One setup family per session. Execution and account state live separately."""

    evidence: tuple[str, ...] = ()
    repeat = False

    def __init__(self, strategy: Strategy, run_hash: str, date: str, context: Context, last: int):
        self.strategy = strategy
        self.run_hash = run_hash
        self.date = date
        self.context = context
        self.last = last
        self.base = 5 if strategy == "raid_ladder" else 1
        self.frames = Frames()
        self.book = Levels(context.prior, self.base, opening=strategy == "open_reclaim")
        self.events: list[Event] = []
        self.state = "START"
        self.cool_through = -1
        self.m = 0
        self.clear()
        self.emit("WATCH", "WARMED")

    def clear(self):
        self.side = 0
        self.until = self.last
        self.levels: dict[str, float] = {}
        self.known_at: dict[str, str] = {
            "daily_bias": stamp(self.context.prior.date, self.context.prior.close).isoformat()
        }
        self.facts: dict = {"daily_bias": self.context.bias, "history": self.context.dates}

    def time(self, m: int) -> str:
        return stamp(self.date, m).isoformat()

    def level(self, name: str, price: float, *, known: int | None = None) -> None:
        self.levels[name] = price
        self.known_at[name] = self.time(self.m if known is None else known)

    def reference(self, name: str, p: Level) -> None:
        self.levels[name] = p.price
        self.known_at[name] = p.time()
        self.facts[name + "_source"] = p.kind
        self.facts[name + "_minutes"] = p.width
        self.facts[name + "_start"] = p.time(confirmed=False)

    def zone(self, gap: Gap) -> None:
        self.level("gap_low", gap.low, known=gap.known)
        self.level("gap_high", gap.high, known=gap.known)
        self.facts.update(
            gap_minutes=gap.width, gap_start=self.time(gap.start), gap_confirmed=self.time(gap.known)
        )

    def emit(self, state: str, reason: str, kind: Kind = "state") -> None:
        self.events.append(
            Event(
                self.strategy,
                self.run_hash,
                self.date,
                self.m,
                kind,
                self.state,
                state,
                reason,
                self.side,
                self.evidence,
                self.until,
                self.levels.copy(),
                self.known_at.copy(),
                self.facts.copy(),
            )
        )
        self.state = state

    def finish(self, reason: str, *, signal: bool = False) -> None:
        if signal:
            self.level("spot", self.frames[1][-1].c)
        if self.repeat:
            self.cool_through = self.m + V1.cooldown_minutes
            self.facts["cooldown_through"] = self.time(self.cool_through)
        self.emit("COOLDOWN" if self.repeat else "DONE", reason, "signal" if signal else "reject")

    def stop(self, minute: int, reason: str) -> None:
        self.m = minute
        if self.state != "DONE":
            armed = self.state not in ("WATCH", "COOLDOWN")
            self.emit("DONE", reason, "reject" if armed or reason == "INDEX_GAP" else "state")

    def advance(self, b: Bar) -> None:
        if self.state == "DONE":
            return
        self.m = b.end
        if self.m > self.last:
            self.stop(self.m, "ENTRY_CUTOFF")
            return
        self.frames.add(b)
        if self.state == "COOLDOWN" and self.m > self.cool_through:
            self.clear()
            self.emit("WATCH", "COOLDOWN_OVER")
        if self.state != "COOLDOWN":
            self.on_bar(b)
        if self.m % self.base == 0:
            self.book.advance(self.frames, self.date)

    def on_bar(self, b: Bar) -> None:
        raise NotImplementedError

    def invalid(self, b: Bar) -> bool:
        """Strict loss of protection or inclusive target before entry. No path inference."""
        if b.hits(-self.side, self.levels["protection"], strict=True):
            self.finish("EXTREME_BREACH")
            return True
        if b.hits(self.side, self.levels["target"]):
            self.finish("TARGET_FIRST")
            return True
        return False
