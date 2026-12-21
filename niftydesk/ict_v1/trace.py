"""Reproducible worked examples with invented options and optional simulated bid/ask events."""

from __future__ import annotations

from dataclasses import replace

from ..domain import Day, Quote, stamp
from .adapter import Snapshot
from .config import Strategy
from .engine import Engine
from .examples import EXAMPLES
from .replay import Replay, historical


def _simulated_tape(history: list[Day], source: Day, strategy: Strategy) -> tuple[Replay, list[dict]]:
    """No subscription. Only invented observations enter the existing tick aggregator."""
    from ..feed import LiveTape, Tick

    day = Day(source.date, close=source.close)
    for contract in source.contracts.values():
        if contract.kind != "INDEX":
            day.add(replace(contract, security_id="example-" + contract.kind))
    replay = Replay(day, history, strategy, quotes=True)
    tape = LiveTape(day, replay.session.settings)
    stream = []
    for m in range(replay.session.cutoff + 1):
        start = int(stamp(day.date, m).timestamp())
        tape.update(Tick("INDEX", float(source.index[m, 0]), start), start)
        now = start + 1
        bid = round(99.80 + 0.05 * m, 2)
        ask = round(bid + 0.20, 2)
        quotes = {}
        for code in tape.keys:
            q = Quote(bid, ask, 130, 130, now)
            key = tape.update(Tick(code, ask, now, volume=650 * (m + 1), quote=q), now)
            if key:
                quotes[key] = q
        if m:
            replay.step(Snapshot(now, tape.last_index, quotes))
            tape.finalized = m - 1
            stream.append({"minute": m, "now": now, "bid": bid, "ask": ask, "depth": 130})
        # Only after the decision are the remaining illustrated ticks supplied.
        # This invented tick order is never inferred for a real bar.
        for i, offset in enumerate((20, 40, 59), 1):
            ts = start + offset
            tape.update(Tick("INDEX", float(source.index[m, i]), ts), ts)
    if replay.engine.events != Engine(strategy).run(source, history):
        raise ValueError("Simulated ticker aggregation changed an index decision.")
    return replay, stream


def trace(strategy: Strategy = "raid", *, quotes: bool = False) -> dict:
    history, day = EXAMPLES[strategy]()
    if quotes:
        r, stream = _simulated_tape(history, day, strategy)
    else:
        r = Replay(day, history, strategy)
        stream = []
        for _ in range(r.session.cutoff):
            r.step()
    book = r.finish()
    events = r.engine.events
    [sig] = r.engine.signals
    [trade] = book.trades
    if not quotes and historical(day, history, strategy) != (events, book):
        raise ValueError("Fixture does not reconcile with incremental execution.")
    first = max(0, sig.minute - 20)
    last = sig.minute + trade["minutes_held"]
    return {
        "provenance": "Invented OHLC, dates, option metadata and prices for a mechanical exercise.",
        "mode": "simulated quotes" if quotes else "historical opens and identical incremental replay",
        "strategy": strategy,
        "config_hash": sig.config_hash,
        "history": [
            {
                "date": d.date,
                "high": float(d.index[: d.close, 1].max()),
                "low": float(d.index[: d.close, 2].min()),
            }
            for d in history
        ],
        "index_bars": [
            {"start": stamp(day.date, i).isoformat(), "minute": i, "ohlc": day.index[i, :4].tolist()}
            for i in range(first, last)
        ],
        "events": [e.record() for e in events if e.minute <= last],
        "quotes": [q for q in stream if sig.minute <= q["minute"] <= last],
        "orders": book.decisions,
        "journal": book.trades,
        "balance": book.curve,
        "rejections": dict(book.rejected),
        "unresolved": book.unresolved,
    }
