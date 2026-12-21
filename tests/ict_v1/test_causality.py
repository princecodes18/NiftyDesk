"""Prefix invariance, duplicate rejection, fresh sessions and deterministic recovery."""

from copy import deepcopy
from datetime import datetime

import numpy as np
import pytest

from niftydesk.domain import Settings, stamp
from niftydesk.ict_v1.engine import Engine
from niftydesk.ict_v1.examples import EXAMPLES, paint, reversal
from niftydesk.ict_v1.replay import Replay, historical


@pytest.mark.parametrize("strategy", EXAMPLES)
def test_prefix(strategy):
    h, d = EXAMPLES[strategy]()
    full = Engine(strategy)
    all_events = full.run(d, h)
    [entry] = full.signals
    for event in all_events:
        row = event.record()
        assert all(
            datetime.fromisoformat(t) <= datetime.fromisoformat(row["decision"])
            for t in row["known_at"].values()
        )
    # Truncate every prefix around the event, plus intraday timeframe boundaries.
    times = set(range(entry.minute - 6, entry.minute + 4)) | {0, 1, 3, 5, 13, 14, 15, 16, 30}
    for n in times:
        prefix = tuple(ev for ev in all_events if ev.minute <= n)
        truncated = deepcopy(d)
        truncated.index[n:] = np.nan
        assert Engine(strategy).reconstruct(truncated, h, n) == prefix
        changed = deepcopy(d)
        changed.index[n : d.close, :4] = (24000, 99999, 1, 38300)
        altered = Engine(strategy).run(changed, h)
        assert tuple(ev for ev in altered if ev.minute <= n) == prefix
    # An unrelated contract's entire future cannot affect index decisions.
    for key, tape in d.bars.items():
        if key != "INDEX":
            tape[:] = np.nan
    assert Engine(strategy).run(d, h) == all_events


@pytest.mark.parametrize("strategy", EXAMPLES)
def test_restart(strategy):
    h, d = EXAMPLES[strategy]()
    correct, account = historical(d, h, strategy)
    entry = next(ev for ev in correct if ev.kind == "signal")
    replay = Replay(d, h, strategy)
    for _ in range(entry.minute):
        replay.step()
    assert replay.session.order and replay.session.account.decisions[0]["filled"]
    rebuilt = Replay(d, h, strategy)
    for _ in range(entry.minute):
        rebuilt.step()
    assert rebuilt.engine.events == replay.engine.events
    assert rebuilt.session.order == replay.session.order
    assert rebuilt.session.account == replay.session.account
    engine = Engine(strategy)
    engine.reconstruct(d, h, entry.minute - 1)
    for i in range(entry.minute - 1, d.cutoff(Settings())):
        engine.push(stamp(d.date, i), d.index[i])
    assert engine.events == correct
    while rebuilt.session.minute < rebuilt.session.cutoff:
        rebuilt.step()
        replay.step()
        assert rebuilt.session.account == replay.session.account
    assert rebuilt.finish() == replay.finish() == account


def test_feed_gap():
    h, d = reversal()
    e = Engine("raid")
    e.reconstruct(d, h, 18)
    with pytest.raises(ValueError, match="Duplicate"):
        e.push(stamp(d.date, 17), d.index[17])
    with pytest.raises(ValueError, match="Duplicate"):
        e.push(stamp(d.date, 16), d.index[16])
    assert e.next_minute == 18
    assert e.push(stamp(d.date, 19), d.index[19])[0].reason == "INDEX_GAP"
    assert e.halted and not e.signals
    for i in range(20, 40):
        assert not e.push(stamp(d.date, i), d.index[i])
    d.index[18] = np.nan
    assert e.run(d, h)[-1].reason == "INDEX_GAP"
    assert not e.signals
    h, d = reversal()
    d.index[20] = np.nan
    _, a = historical(d, h, "raid")
    [trade] = a.trades
    assert trade["exit_time"] == "09:36" and trade["reason"] == "Index feed gap"


def test_session_boundary():
    h, d = reversal()
    e = Engine("raid")
    e.reconstruct(d, h, 19)
    assert e.events[-1].state == "RETURN"
    _, later = reversal()
    later.date = "2026-04-03"
    paint(later, 0, (101, 108, 100, 107))
    e.reset(later, [*h, d])
    assert e.next_minute == 0
    e.push(stamp(later.date, 0), later.index[0])
    assert not e.signals and [ev.reason for ev in e.events] == ["WARMED"]
    with pytest.raises(ValueError):
        e.reset(d, [*h, d])


def test_no_fill_bar_choice_or_exit_leak():
    h, d = reversal()
    expected = Replay(d, h, "raid")
    changed = deepcopy(d)
    # At m=20 the permitted option facts are O and the historical volume flag.
    changed.index[20:] = np.nan
    for key, tape in changed.bars.items():
        if key != "INDEX":
            tape[20, 1:4] = np.nan
            tape[21:] = np.nan
    prefix = Replay(changed, h, "raid")
    for i in range(20):
        assert expected.step() == prefix.step()
    assert prefix.session.order == expected.session.order
    assert prefix.session.account == expected.session.account
    prefix.step()
    assert prefix.session.account.unresolved and not prefix.session.account.trades
