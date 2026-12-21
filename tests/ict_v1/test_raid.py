"""Synthetic counterfactuals for the illustrated event orders, not transcribed prices."""

import pytest

from niftydesk.ict_v1.bars import Gap
from niftydesk.ict_v1.engine import Engine
from niftydesk.ict_v1.examples import BASE, history, ladder, paint, reversal


def scan(day, prior=None, *, through=55, variant="raid"):
    engine = Engine(variant)
    engine.reconstruct(day, history() if prior is None else prior, through)
    return engine


def reasons(engine):
    return [e.reason for e in engine.events]


def test_e4_s07_no_gap():
    _, d = reversal()
    paint(d, 18, (103, 112, 100, 101))  # overlap instead of an imbalance
    paint(d, 19, (101, 103, 97, 98), (98, 99, 92, 93), (93, 101, 92, 100))  # later unrelated gap
    obj = scan(d)
    assert "DISPLACED_THROUGH_PIVOT" in reasons(obj)
    assert "NO_LINKED_GAP" in reasons(obj)
    assert not obj.signals


def test_e4_s28_no_shift():
    _, d = reversal()
    paint(d, 17, *([(116, 117, 112, 116)] * 40))
    obj = scan(d)
    assert "LIQUIDITY_RAID" in reasons(obj)
    assert "NO_SHIFT" in reasons(obj)
    assert "DISPLACED_THROUGH_PIVOT" not in reasons(obj)
    assert not obj.signals


def test_e4_s14_s15_es():
    _, d = reversal()
    obj = scan(d, through=20)
    assert [(e.minute, e.reason) for e in obj.events] == [
        (0, "WARMED"),
        (17, "LIQUIDITY_RAID"),
        (18, "DISPLACED_THROUGH_PIVOT"),
        (18, "WAIT_FOR_C3"),
        (19, "LINKED_GAP"),
        (20, "GAP_RETURN"),
    ]
    signal = obj.signals[0]
    assert signal.direction == -1
    assert signal.levels["gap_low"] == BASE + 106
    assert signal.levels["gap_high"] == BASE + 111
    assert (
        signal.record()["decision"]
        == signal.record()["earliest_execution"]
        == "2026-04-02T09:35:00+05:30"
    )
    assert signal.known_at["pivot"].endswith("09:31:00+05:30")
    assert signal.known_at["gap_high"].endswith("09:34:00+05:30")


def test_e4_s29_s31_nq():
    _, d = reversal()
    paint(
        d,
        17,
        (116, 116, 106, 107),
        (107, 108, 101, 102),
        (102, 107, 101, 106),
        (106, 107, 105, 106),
        (106, 110, 104, 109),
    )
    obj = scan(d)
    assert "WAIT_FOR_C3" not in reasons(obj)
    assert obj.signals[0].minute == 22
    assert obj.signals[0].facts["shift_at"] == obj.signals[0].facts["gap_confirmed"]


@pytest.mark.parametrize("bullish", [False, True])
def test_both_sides(bullish):
    h, d = reversal(bullish=bullish)
    obj = scan(d, h)
    [signal] = obj.signals
    assert signal.direction == (1 if bullish else -1)
    s = signal.direction
    assert s * (signal.levels["target"] - signal.levels["midpoint"]) > 0
    assert s * (signal.levels["shift_close"] - signal.levels["pivot"]) > 0
    assert s * (signal.levels["protection"] - signal.levels["liquidity"]) < 0
    assert reasons(obj).count("GAP_RETURN") == 1


def test_anchor():
    _, d = reversal()
    paint(d, 0, *([(109, 111, 108, 110)] * 65))
    paint(d, 22, (110, 114, 108, 111))
    paint(d, 45, (110, 111, 106, 109), (109, 112, 108, 111), (111, 114, 110, 112))
    assert "LIQUIDITY_RAID" not in reasons(scan(d, through=48))  # equality
    paint(d, 48, (112, 114.5, 110, 112))
    armed = scan(d, through=49).events[-1]
    assert armed.reason == "LIQUIDITY_RAID"
    assert armed.levels["liquidity"] == BASE + 114
    assert armed.facts["liquidity_minutes"] == 15
    assert armed.known_at["liquidity"].endswith("10:00:00+05:30")
    _, d = reversal()
    assert scan(d, through=17).events[-1].facts["liquidity_source"] == "prior"


def test_target():
    _, d = reversal()
    ok = scan(d).signals[0]
    assert ok.levels["target"] == BASE + 85 and ok.levels["midpoint"] == BASE + 101
    paint(d, 19, (101, 108, 85, 107))
    obj = scan(d)
    assert "TARGET_FIRST" in reasons(obj) and not obj.signals
    _, d = reversal()
    paint(d, 0, (100, 112, 85, 110))  # prior low touched, unavailable as a target
    assert "NO_TARGET" in reasons(scan(d))
    _, d = reversal()
    assert "BIAS_CONFLICT" in reasons(scan(d, history(bullish=True)))


def test_ambiguous():
    _, d = reversal()
    paint(d, 16, (112, 117, 103, 116))
    assert "AMBIGUOUS_RAID_SHIFT" in reasons(scan(d))
    paint(d, 16, (112, 117, 80, 116))
    assert "BOTH_SIDES_RAIDED" in reasons(scan(d))
    _, d = reversal()
    paint(d, 19, (101, 118, 99, 107))
    obj = scan(d)
    assert "EXTREME_BREACH" in reasons(obj) and not obj.signals


def test_wick_only():
    _, d = reversal()
    paint(d, 17, (116, 116, 100, 104))
    obj = scan(d, through=18)
    assert reasons(obj)[-1] == "WICK_ONLY"
    assert "DISPLACED_THROUGH_PIVOT" not in reasons(obj)
    assert not obj.signals


def test_weak_body():
    _, d = reversal()
    paint(d, 17, (104, 110, 101, 103))  # body equals median, not greater
    obj = scan(d)
    assert "WEAK_SHIFT" in reasons(obj) and not obj.signals


def test_fresh_extreme():
    _, d = reversal()
    paint(
        d,
        17,
        (116, 116, 107, 109),
        (109, 116, 108, 113),
        (113, 118, 112, 117),
        (117, 117, 104, 105),
        (105, 108, 100, 101),
        (101, 110, 101, 109),
    )
    obj = scan(d)
    [renew] = [e for e in obj.events if e.reason == "NEW_EXTREME"]
    assert renew.levels["pivot"] == BASE + 107
    assert renew.until == 47
    assert obj.signals[0].minute == 23
    assert obj.signals[0].levels["protection"] == BASE + 118


def test_same_leg():
    _, d = reversal()
    # A completed gap at the start of the raid leg precedes the shift (E07.early).
    paint(d, 17, (116, 116, 106, 107), (107, 108, 105, 106), (106, 107, 101, 102), (102, 110, 101, 107))
    obj = scan(d)
    signal = obj.signals[0]
    assert signal.facts["gap_confirmed"] < signal.facts["shift_at"]
    assert signal.minute == 21
    paint(d, 19, (106, 109, 101, 102))  # earlier push back inside, before shift confirmation
    assert not scan(d).signals
    # Price containment and exact displacement times independently veto a zone.
    _, d = reversal()
    machine = scan(d, through=19)._machine
    assert machine.linked(Gap(-1, BASE + 106, BASE + 111, 16, 1))
    assert not machine.linked(Gap(-1, BASE + 106, BASE + 111, 14, 1))
    assert not machine.linked(Gap(-1, BASE + 106, BASE + 111, 17, 1))
    assert not machine.linked(Gap(-1, BASE + 106, BASE + 118, 16, 1))
    assert not machine.linked(Gap(1, BASE + 106, BASE + 111, 16, 1))


def test_later_return():
    _, d = reversal()
    assert not scan(d, through=19).signals
    paint(d, 19, (101, 106, 99, 105), (105, 112, 103, 107))
    assert scan(d).signals[0].minute == 21  # boundary alone failed, far wick tolerated
    paint(d, 20, (105, 113, 103, 112))  # body fails at far edge
    assert "GAP_BODY_FAILURE" in reasons(scan(d))


def test_expiry():
    _, d = reversal()
    paint(d, 19, *([(101, 105, 99, 103)] * 32))
    paint(d, 50, (102, 109, 100, 107))
    obj = scan(d)
    assert "NO_RETURN" in reasons(obj) and not obj.signals
    paint(d, 48, (102, 109, 100, 107))  # exactly the last eligible minute
    assert scan(d).signals[0].minute == 49
    _, d = reversal()
    d.close = 40  # effective cutoff 35, last entry 19
    obj = scan(d, through=35)
    assert "ENTRY_CUTOFF" in reasons(obj) and not obj.signals


def test_ladder():
    h, d = ladder()
    obj = scan(d, h, through=56, variant="raid_ladder")
    [signal] = obj.signals
    assert signal.facts["searched"] == (5, 4) and signal.facts["gap_minutes"] == 4
    assert signal.levels["gap_low"] == BASE + 108
    assert signal.minute == 56
    paint(d, 44, (115, 116, 111, 112), (112, 113, 106, 107))  # 5m now qualifies
    [signal] = scan(d, h, through=56, variant="raid_ladder").signals
    assert signal.facts["searched"] == (5,)


def test_cooldown_does_not_recycle_partial_ladder_candle():
    h, d = ladder()
    # Signal at 56 locks through 61. The 60..64 aggregate straddles the
    # lock and must not retroactively qualify an undercut at minute 60.
    paint(d, 57, *([(106, 109, 99, 107)] * 10))
    paint(d, 60, (106, 109, 84, 100))
    obj = scan(d, h, through=65, variant="raid_ladder")
    assert [s.minute for s in obj.signals] == [56]
    assert obj.events[-1].reason == "COOLDOWN_OVER"
    assert obj.events[-1].minute == 62


def test_ladder_exhaustion():
    h, d = ladder()
    # All adjustment bars overlap broadly. Every width must fail before rejection.
    paint(d, 45, *([(112, 115, 106, 111)] * 5))
    paint(d, 50, *([(111, 115, 101, 102)] * 10))
    obj = scan(d, h, through=60, variant="raid_ladder")
    last = obj.events[-1]
    assert last.reason == "NO_LINKED_GAP"
    assert last.facts["searched"] == (5, 4, 3, 2, 1)
    assert not obj.signals
