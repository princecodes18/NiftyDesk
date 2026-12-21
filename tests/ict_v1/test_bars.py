"""Timestamps and all OHLC here are synthetic."""

from datetime import timedelta

import numpy as np
import pytest

from niftydesk.domain import Day, stamp
from niftydesk.ict_v1.bars import Bar, Context, Frames, Levels, fvg, swing
from niftydesk.ict_v1.engine import Engine
from niftydesk.ict_v1.examples import TODAY, history, paint, reversal


def test_alignment():
    frames = Frames()
    for i in range(17):
        frames.add(Bar(i, 1, i + 1, i + 4, i + 1, i + 3))
        for w in (1, 2, 3, 4, 5, 15):
            assert len(frames[w]) == (i + 1) // w
            assert all(b.start % w == 0 and b.end <= i + 1 for b in frames[w])
    assert frames[4][1] == Bar(4, 4, 5, 11, 5, 10)
    assert frames[15] == [Bar(0, 15, 1, 18, 1, 17)]
    assert stamp(TODAY, frames[3][1].start).isoformat().endswith("09:18:00+05:30")
    with pytest.raises(ValueError):
        frames.add(Bar(18, 1, 1, 1, 1, 1))
    with pytest.raises(ValueError):
        Bar(1, 2, 1, 1, 1, 1)


def test_confirmation():
    context = Context.before(history(), TODAY)
    assert context is not None
    book = Levels(context.prior, 1)
    frames = Frames()
    trio = Bar(0, 1, 102, 104, 101, 103), Bar(1, 1, 103, 110, 99, 100), Bar(2, 1, 101, 104, 101, 104)
    for i, b in enumerate(trio):
        frames.add(b)
        book.advance(frames, TODAY)
        for side in (1, -1):
            p = book.latest(side, 1)
            if i < 2:
                assert p is None
            else:
                assert p.centre == 1 and p.known == 3
                assert p.time().endswith("09:18:00+05:30")
    assert not swing(trio[0], trio[1], Bar(2, 1, 100, 110, 99, 100), 1)
    assert not swing(trio[0], trio[1], Bar(2, 1, 100, 110, 99, 100), -1)
    assert not swing(trio[0], trio[1], Bar(3, 1, 100, 105, 100, 100), 1)


@pytest.mark.parametrize("side", [1, -1])
def test_fvg(side):
    def bar(i, o, h, l, c):
        return Bar(i, 1, o, h, l, c) if side == 1 else Bar(i, 1, 200 - o, 200 - l, 200 - h, 200 - c)

    a = bar(0, 102, 103, 100, 101)
    b = bar(1, 101, 109, 99, 108)
    c = bar(2, 108, 111, 106, 107)
    g = fvg(a, b, c)
    assert g and g.direction == side and g.known == 3
    assert (g.low, g.high) == ((103, 106) if side > 0 else (94, 97))
    assert g.overlaps(bar(3, 108, 109, 105, 107))
    assert fvg(a, b, bar(2, 108, 111, 103, 107)) is None  # equal wicks
    assert fvg(a, b, bar(2, 108, 109, 106, 107)) is None  # no extension
    assert fvg(a, bar(1, 104, 109, 104, 108), c) is None  # jumped over lower boundary
    assert fvg(a, bar(1, 101, 105, 99, 104), c) is None  # failed to bridge to L3
    assert fvg(a, bar(1, 108, 109, 99, 101), c) is None
    assert fvg(a, b, bar(3, 108, 111, 106, 107)) is None  # missing minute


def test_bias():
    assert Context.before(history(), TODAY).bias == 0
    h = history(bullish=True)
    assert Context.before(h, TODAY).bias == 1
    paint(h[1], 0, (100, 120, 79, 100))  # both pivots
    assert Context.before(h, TODAY).bias == 0
    paint(h[1], 0, (100, 120, 85, 100))
    assert Context.before(h, TODAY).bias == -1
    with pytest.raises(ValueError):
        Context.before(h[::-1], TODAY)
    with pytest.raises(ValueError):
        Context.before(h, h[-1].date)


def test_warmup():
    h, day = reversal()
    for prior in ([], h[-2:]):
        events = Engine("raid").run(day, prior)
        assert len(events) == 1 and events[0].reason == "INSUFFICIENT_HISTORY"
    h[-1].index[-16, :] = np.nan  # final declared minute, after the prior cutoff
    assert Engine("raid").run(day, h)[0].reason == "INSUFFICIENT_HISTORY"
    h[-1].close = 374
    assert Engine("raid").run(day, h)[0].reason == "WARMED"
    assert Engine("raid").run(Day(TODAY, close=20), h)[0].reason == "SESSION_TOO_SHORT"


def test_clock_errors_do_not_advance():
    h, d = reversal()
    engine = Engine("raid")
    with pytest.raises(RuntimeError):
        engine.push(stamp(d.date, 0), d.index[0])
    engine.reset(d, h)
    moment = stamp(d.date, 0)
    for bad in (
        moment.replace(tzinfo=None),
        moment + timedelta(seconds=1),
        moment - timedelta(minutes=1),
        moment + timedelta(days=1),
        stamp(d.date, d.close),
    ):
        with pytest.raises(ValueError):
            engine.push(bad, d.index[0])
    for row in ([1, 1], [1, 1, -1, 1], [3, 2, 1, 1]):
        with pytest.raises(ValueError):
            engine.push(moment, row)
    assert engine.next_minute == 0
