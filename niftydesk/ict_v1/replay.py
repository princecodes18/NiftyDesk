"""Batch, incremental candle and simulated quote adapters for the same Engine."""

from __future__ import annotations

from collections.abc import Sequence

from ..domain import Day, Settings, stamp
from .adapter import Account, Session, Snapshot
from .config import ExitPolicy, Strategy, default_settings
from .engine import Engine
from .events import Event


def settle(session: Session, events: Sequence[Event]) -> Account:
    """Replay a fixed signal stream against one set of execution assumptions."""
    signals = {}
    for e in events:
        if e.kind != "signal":
            continue
        if e.minute in signals or e.date != session.date or e.strategy != session.strategy:
            raise ValueError("Expect one strategy and at most one signal at each decision.")
        if e.config_hash != session.run_hash:
            raise ValueError("Signal configuration does not match the execution account.")
        signals[e.minute] = e
    for m in range(1, session.cutoff + 1):
        session.step(m, signals.get(m))
    return session.finish()


def historical(
    day: Day,
    history: Sequence[Day],
    strategy: Strategy,
    settings: Settings | None = None,
    *,
    exits: ExitPolicy = "native",
    account: Account | None = None,
    holdout: bool = False,
) -> tuple[tuple[Event, ...], Account]:
    cfg = settings or default_settings()
    events = Engine(strategy, cfg, exits).run(day, history)
    session = Session(day, strategy, cfg, exits=exits, account=account, holdout=holdout)
    return events, settle(session, events)


class Replay:
    """Advance with exactly one just-closed observation and one decision-open event.

    The caller may populate Day incrementally. OHLC for the fill minute is never
    required before its open, apart from the repo's historical volume flag.
    """

    def __init__(
        self,
        day: Day,
        history: Sequence[Day],
        strategy: Strategy,
        settings: Settings | None = None,
        *,
        exits: ExitPolicy = "native",
        account: Account | None = None,
        quotes: bool = False,
        holdout: bool = False,
    ):
        cfg = settings or default_settings()
        self.session = Session(
            day, strategy, cfg, exits=exits, account=account, quotes=quotes, holdout=holdout
        )
        self.engine = Engine(strategy, cfg, exits)
        self.engine.reset(day, history)
        self.day = day

    def step(self, tick: Snapshot | None = None) -> tuple[Event, ...]:
        m = self.session.minute + 1
        if m > self.session.cutoff or self.session.finished:
            raise ValueError("Replay is already at cutoff.")
        if tick is not None:
            # Permit a corrected clock event without having to reconstruct the day.
            self.session.validate_tick(m, tick)
        new = self.engine.push(stamp(self.day.date, m - 1), self.day.index[m - 1])
        signal = next((e for e in new if e.kind == "signal"), None)
        self.session.step(m, signal, tick)
        return new

    def finish(self) -> Account:
        return self.session.finish()
