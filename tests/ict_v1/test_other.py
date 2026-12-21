"""Long-only, explicitly hypothetical substitutions for E05 and E15."""

import pytest

from niftydesk.ict_v1.engine import Engine
from niftydesk.ict_v1.examples import BASE, afternoon, history, opening, paint


def test_e5_direct():
    prior, day = afternoon()
    e = Engine("pm_sweep")
    e.run(day, prior)
    assert [(ev.minute, ev.reason) for ev in e.events] == [
        (0, "WARMED"),
        (240, "AFTERNOON_CONTEXT"),
        (255, "FIRST_LOW_CONFIRMED"),
        (256, "DIRECT_SWEEP"),
    ]
    [signal] = e.signals
    assert signal.direction == 1
    assert signal.levels == {
        "session_open": BASE + 95,
        "boundary_close": BASE + 104,
        "liquidity": BASE + 98,
        "target": BASE + 112,
        "protection": BASE + 96,
        "spot": BASE + 97,
    }
    assert signal.known_at["liquidity"].endswith("13:30:00+05:30")
    assert signal.levels["spot"] < signal.levels["liquidity"]  # no mandatory reclaim or shift
    assert Engine("raid").run(day, prior)[-1].kind != "signal"


def test_pm_deadline_and_pause():
    prior, d = afternoon()
    e = Engine("pm_sweep")
    paint(d, 255, (104, 105, 98, 100), (100, 106, 99, 105))  # equal is not a stop run
    assert e.run(d, prior)[-1].reason == "ENTRY_CUTOFF"
    assert not e.signals
    paint(d, 225, *([(114, 115, 113, 114)] * 15))  # disjoint from preceding 15m
    assert e.run(d, prior)[-1].reason == "NO_ADVANCING_PAUSE"
    _, d = afternoon()
    d.close = 220
    d.index[220:] = float("nan")
    assert e.run(d, prior)[-1].reason == "ENTRY_CUTOFF"
    assert not e.signals


@pytest.mark.parametrize("build,which", [(opening, "open_reclaim"), (afternoon, "pm_sweep")])
def test_directional_filter(build, which):
    _, d = build()
    e = Engine(which)
    h = history()
    assert e.run(d, h)[-1].reason == "NO_BULLISH_BIAS"
    paint(h[1], 0, (100, 120, 85, 100))
    assert e.run(d, h)[-1].reason == "NO_BULLISH_BIAS"
    assert not e.signals


def test_e15_order():
    h, d = opening()
    e = Engine("open_reclaim")
    e.run(d, h)
    assert [(ev.minute, ev.reason) for ev in e.events] == [
        (0, "WARMED"),
        (9, "SHIFT_AND_GAP"),
        (10, "EARLY_TOUCH_IGNORED"),
        (11, "LATER_LOW_RUN"),
        (12, "OPENING_RECLAIM"),
    ]
    [entry] = e.signals
    assert entry.direction == 1
    assert d.index[8, 3] < entry.levels["pivot"] < d.index[8, 1]  # wick break
    assert entry.levels["liquidity"] == BASE + 94
    assert entry.levels["protection"] == BASE + 92
    assert entry.levels["target"] > entry.levels["midpoint"] > entry.levels["spot"]
    assert not [ev for ev in Engine("raid").reconstruct(d, h, 12) if ev.kind == "signal"]
    # No strict undercut, regardless of the earlier attractive touch.
    paint(d, 10, (100, 101, 94, 96), (97, 102, 96, 101), (101, 108, 99, 106), (106, 109, 105, 107))
    assert e.run(d, h)[-1].reason == "NO_SWEEP" and not e.signals


def test_e15_no_intrabar_reclaim():
    h, d = opening()
    paint(d, 10, (100, 102, 92, 101))  # overlapping sweep, same-bar recovery is insufficient
    paint(d, 11, *([(98, 99, 96, 97)] * 9))
    e = Engine("open_reclaim")
    assert e.run(d, h)[-1].reason == "NO_RECLAIM"
    assert not e.signals
    paint(d, 11, (97, 102, 91, 101))
    assert e.run(d, h)[-1].reason == "EXTREME_BREACH"
    paint(d, 11, (97, 113, 95, 101))
    assert e.run(d, h)[-1].reason == "TARGET_FIRST"


def test_prior_gap():
    h, d = opening()
    e = Engine("open_reclaim")
    e.run(d, h)
    assert e.signals[0].levels["target"] == BASE + 112
    assert e.signals[0].known_at["target"] == "2026-04-01T15:28:00+05:30"
    paint(h[-1], 374, (100, 112, 99, 101))  # touched before session ended
    assert e.run(d, h)[-1].reason == "NO_OVERHEAD_GAP"
    assert not e.signals
    h, d = opening()
    paint(d, 0, (98, 112, 97, 100))
    assert e.run(d, h)[-1].reason == "NO_OVERHEAD_GAP"
    paint(d, 0, (98, 101, 97, 99))
    paint(d, 8, (102, 104, 101, 102))  # no strict break at C3
    e.run(d, h)
    assert not e.signals
