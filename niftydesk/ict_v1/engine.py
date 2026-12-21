"""Public incremental index API. No option data, ranking, I/O or account side effects."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from math import isfinite

from ..domain import IST, Day, Settings, minute_of, stamp
from .bars import Bar, Context
from .config import V1, ExitPolicy, Strategy, config_hash, default_settings
from .events import Event, Machine
from .other import Afternoon, Opening
from .raid import Ladder, Raid

MACHINES = {"raid": Raid, "raid_ladder": Ladder, "pm_sweep": Afternoon, "open_reclaim": Opening}


class Engine:
    """Reset with metadata plus finalized history, then push *closed* minute bars."""

    def __init__(
        self, strategy: Strategy, settings: Settings | None = None, exits: ExitPolicy = "native"
    ):
        self.strategy = strategy
        self.settings = (settings or default_settings()).model_copy(deep=True)
        self.exits = exits
        self.config_hash = config_hash(strategy, self.settings, exits)
        self.date = ""
        self._machine: Machine | None = None
        self._events: list[Event] = []
        self.next_minute = 0
        self.halted = False

    def reset(self, day: Day, history: Sequence[Day]) -> tuple[Event, ...]:
        """Does not read any current-day bars or future session statistics."""
        context = Context.before(history, day.date)
        self.date = day.date
        self.close = day.close
        self.cutoff = day.cutoff(self.settings)
        self.next_minute = 0
        last = self.cutoff - V1.entry_buffer - 1
        self.halted = context is None or last < 1
        self._machine = None
        if context is None or last < 1:
            code = "INSUFFICIENT_HISTORY" if context is None else "SESSION_TOO_SHORT"
            self._events = [
                Event(
                    self.strategy,
                    self.config_hash,
                    self.date,
                    0,
                    "reject",
                    "START",
                    "DONE",
                    code,
                    0,
                    ("ENG.history", "IN.session"),
                    max(0, last),
                    {},
                    {},
                    {},
                )
            ]
        else:
            self._machine = MACHINES[self.strategy](
                self.strategy, self.config_hash, self.date, context, last
            )
            self._events = self._machine.events
        return self.events

    @property
    def events(self) -> tuple[Event, ...]:
        return tuple(self._events)

    @property
    def signals(self) -> tuple[Event, ...]:
        return tuple(e for e in self._events if e.kind == "signal")

    def push(self, start: datetime, row: Sequence[float] | None) -> tuple[Event, ...]:
        """Accept a start-stamped IST minute. None or a blank OHLC is a feed gap."""
        if not self.date:
            raise RuntimeError("Reset the engine before pushing bars.")
        if (
            start.tzinfo is None
            or start.utcoffset() != start.astimezone(IST).utcoffset()
            or start.date().isoformat() != self.date
            or start.second
            or start.microsecond
        ):
            raise ValueError("Use a whole minute start on this session date in Asia/Kolkata.")
        m = minute_of(start)
        if not 0 <= m < self.close:
            raise ValueError("Index bar outside the declared session.")
        if m < self.next_minute:
            raise ValueError("Duplicate or out-of-order index minute.")
        previous = len(self._events)
        if not self.halted and self._machine:
            skipped = m > self.next_minute
            if row is not None and len(row) < 4:
                raise ValueError("Index bar must include open, high, low and close.")
            if skipped or row is None or not all(map(isfinite, row[:4])):
                self.halted = True
                self._machine.stop(m if skipped else m + 1, "INDEX_GAP")
            else:
                self._machine.advance(Bar(m, 1, *map(float, row[:4])))
        self.next_minute = m + 1
        return tuple(self._events[previous:])

    def reconstruct(self, day: Day, history: Sequence[Day], through: int) -> tuple[Event, ...]:
        """Rebuild through decision minute 'through'. No observation of row through."""
        if not 0 <= through <= day.close:
            raise ValueError("Prefix outside the session.")
        self.reset(day, history)
        for m in range(through):
            self.push(stamp(day.date, m), day.index[m])
        return self.events

    def run(self, day: Day, history: Sequence[Day]) -> tuple[Event, ...]:
        return self.reconstruct(day, history, day.cutoff(self.settings))
