"""Account invariants using synthetic Day, Settings, Contract and Quote objects."""

from dataclasses import replace

import numpy as np
import pytest

from niftydesk.domain import Contract, Quote, Settings, stamp
from niftydesk.ict_v1.adapter import Session, Snapshot, select
from niftydesk.ict_v1.engine import Engine
from niftydesk.ict_v1.examples import EXAMPLES, paint, reversal
from niftydesk.ict_v1.replay import Replay, historical

PUT = "2026-04-07/PE/24000"
CALL = "2026-04-07/CE/24000"


def exercise(*, cfg=None, bullish=False):
    h, d = reversal(bullish=bullish)
    e = Engine("raid", cfg)
    e.run(d, h)
    return h, d, e.signals[0]


def entry_at(event, day, m):
    # Inject a second artificial decision to exercise account gates in isolation.
    return replace(event, minute=m, levels={**event.levels, "spot": day.index[m - 1, 3]})


def snapshot(
    d,
    m,
    *,
    offset=1,
    bid=99.90,
    ask=100.10,
    bs=65,
    qs=65,
    age=0,
    idx=0,
    key=PUT,
    connected=True,
    enabled=True,
):
    now = stamp(d.date, m).timestamp() + offset
    return Snapshot(now, now - idx, {key: Quote(bid, ask, bs, qs, now - age)}, connected, enabled)


def play(d, h, *, strategy="raid", cfg=None, exits="native", quotes=False, frames=None):
    r = Replay(d, h, strategy, cfg, exits=exits, quotes=quotes)
    while r.session.minute < r.session.cutoff:
        m = r.session.minute + 1
        r.step((frames or {}).get(m))
    return r.engine.events, r.finish()


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("exits", ["native", "common"])
@pytest.mark.parametrize("slip", [1, 2])
def test_reconcile(name, exits, slip):
    h, d = EXAMPLES[name]()
    cfg = Settings(slippage_ticks=slip)
    first = historical(d, h, name, cfg, exits=exits)
    second = play(d, h, strategy=name, cfg=cfg, exits=exits)
    assert first == second
    _, a = first
    [trade] = a.trades
    assert trade["net"] == a.net
    assert a.curve[0]["equity"] == round(cfg.capital + a.net, 2)
    assert trade["fees"] == round(sum(trade["charges"].values()), 2)
    assert not a.rejected and not a.unresolved
    assert trade["entry"] == 100 + 0.05 * slip
    assert trade["reason"] in (
        ["Index target"] if exits == "native" else ["Trend reversal", "Session close"]
    )


def test_trace():
    h, d = reversal()
    events, a = historical(d, h, "raid")
    [sig] = [e for e in events if e.kind == "signal"]
    [trade] = a.trades
    assert trade["contract"] == PUT and trade["side"] == "Long" and trade["bucket"] == "ATM"
    assert trade["predicted"] is None and trade["config_hash"] == sig.config_hash
    assert trade["qty"] == 65 and trade["lot"] == 65
    assert trade["entry_time"] == "09:35" and trade["exit_time"] == "09:38"
    assert trade["entry"] == 100.05 and trade["exit"] == 104.95
    assert trade["gross"] == 318.50 and trade["slippage"] == 6.50
    assert trade["fees"] == 62.79 and trade["net"] == 255.71
    assert trade["balance"] == 500255.71
    assert trade["adverse_premium_points"] == 1.05
    assert trade["index_levels"]["target"] == 23985
    assert sig.facts["shift_at"].endswith("09:33:00+05:30")


def test_contract_choice():
    h, d, sig = exercise()
    more = Contract("PE", "2026-04-07", 24050, 65, 0.05, "W")
    d.add(more, d.bars[PUT].copy())
    d.add(Contract("PE", "2026-04-14", 24000, 65, 0.05, "W"), d.bars[PUT].copy())
    eq = replace(sig, levels={**sig.levels, "spot": 24025})
    assert select(d, eq, Settings())[0].key == PUT
    d.bars[PUT][20] = np.nan  # neither a different strike nor a later expiry is allowed
    _, a = historical(d, h, "raid")
    assert a.decisions[0]["contract"] == PUT
    assert a.rejected == {"NO_EXECUTABLE_NEXT_OPEN": 1} and not a.trades
    del d.bars[PUT]
    assert historical(d, h, "raid")[1].rejected == {"NO_PRIOR_PREMIUM": 1}
    del d.contracts[PUT]
    assert historical(d, h, "raid")[1].rejected == {"ATM_UNAVAILABLE": 1}
    del d.contracts[CALL]
    assert historical(d, h, "raid")[1].rejected == {"ATM_UNAVAILABLE": 1}
    d.add(Contract("PE", d.date, 24000, 65, 0.05, "W"), d.bars[more.key].copy())
    assert historical(d, h, "raid", Settings(include_expiry=False))[1].rejected == {
        "NO_ELIGIBLE_EXPIRY": 1
    }


def test_next_open():
    h, d, sig = exercise(bullish=True)
    d.bars[CALL][19, 3] = 95
    d.bars[CALL][20, :4] = (102, 104, 99, 103)
    _, a = historical(d, h, "raid")
    assert a.decisions[0]["prior_premium"] == 95
    assert a.trades[0]["entry"] == 102.05 and a.trades[0]["contract"] == CALL
    assert a.trades[0]["entry"] != sig.levels["gap_low"]
    d.bars[CALL][20, 4] = 0
    assert historical(d, h, "raid")[1].rejected == {"NO_EXECUTABLE_NEXT_OPEN": 1}
    d.bars[CALL][19, 4] = 0
    assert historical(d, h, "raid")[1].rejected == {"NO_PRIOR_PREMIUM": 1}
    assert historical(d, h, "raid") == play(d, h)


def test_risk():
    h, d, _ = exercise()
    for cfg, why in (
        (Settings(per_trade=100), "TRADE_RISK_EXCEEDS_REMAINING_BUDGET"),
        (Settings(capital=5000, daily_loss=4000, per_trade=3000), "INSUFFICIENT_PREMIUM"),
    ):
        _, a = historical(d, h, "raid", cfg)
        assert a.rejected == {why: 1} and not a.trades
    # Feasible on the last close, fails once the actual opening gap is seen.
    d.bars[PUT][20, 0] = 600
    _, a = historical(d, h, "raid")
    assert a.rejected == {"TRADE_RISK_EXCEEDS_REMAINING_BUDGET": 1}
    h, d, _ = exercise()
    d.bars[PUT][20, 2] = 75
    _, a = historical(d, h, "raid")
    [trade] = a.trades
    assert trade["reason"] == "Stop loss" and trade["exit_time"] == trade["entry_time"]
    assert trade["exit"] == round(trade["stop"] - 0.05, 2)
    assert trade["net"] == -trade["risk"]
    cfg = Settings(max_lots=5)
    _, a = historical(d, h, "raid", cfg)
    assert a.trades[0]["qty"] % 65 == 0 and a.trades[0]["risk"] <= cfg.per_trade


@pytest.mark.parametrize("side", [-1, 1])
def test_structural_exit(side):
    h, d, _ = exercise(bullish=side == 1)
    paint(d, 20, (100, 120, 80, 100))  # target and protection both breached
    _, a = historical(d, h, "raid")
    [trade] = a.trades
    assert trade["reason"] == "Index invalidation"
    assert trade["exit_time"] == "09:36" and trade["exit"] == 99.95
    # A held premium stop in the same bar takes priority over that later exit.
    d.bars[trade["contract"]][20, 2] = 60
    _, a = historical(d, h, "raid")
    assert a.trades[0]["reason"] == "Stop loss"
    assert a.trades[0]["exit_time"] == "09:35"


def test_cutoff():
    h, d, _ = exercise()
    paint(d, 22, *([(103, 107, 101, 105)] * 60))
    assert not historical(d, h, "raid", Settings(cutoff="09:50"))[1].trades
    cfg = Settings(cutoff="09:51")
    [trade] = historical(d, h, "raid", cfg)[1].trades
    assert trade["exit_time"] == "09:51" and trade["reason"] == "Session close"
    d.close = 45
    [trade] = historical(d, h, "raid")[1].trades
    assert trade["exit_time"] == "09:55"  # close minus five
    d.close = 40
    assert not historical(d, h, "raid")[1].trades


def test_unresolved():
    h, d, _ = exercise()
    d.bars[PUT][21, 4] = 0
    events, a = historical(d, h, "raid")
    assert (events, a) == play(d, h)
    assert not a.trades and a.curve[0]["incomplete"]
    [hole] = a.unresolved
    assert hole["contract"] == PUT and hole["net"] is None and hole["gap_time"] == "09:36"
    _, later = reversal(bullish=True)
    later.date = "2026-04-03"
    _, a = historical(later, h, "raid", account=a)
    assert a.rejected == {"UNRESOLVED_POSITION": 1} and a.curve[-1]["incomplete"]
    assert a.unresolved == [hole] and not a.trades
    with pytest.raises(ValueError, match="mix"):
        Session(later, "pm_sweep", Settings(), account=a)


def test_daily_loss():
    cfg = Settings(per_trade=2000, daily_loss=2000)
    _, d, sig = exercise(cfg=cfg)
    d.bars[PUT][21, :4] = (56, 65, 50, 60)  # gap through premium stop
    book = Session(d, "raid", cfg)
    for m in range(1, 21):
        book.step(m, sig if m == 20 else None)
    book.step(21)
    assert book.blocked and book.today <= -cfg.daily_loss
    assert book.account.trades[0]["exit"] == 55.95
    assert book.account.trades[0]["reason"] == "Gap stop"
    book.step(22, replace(entry_at(sig, d, 22), direction=1))
    assert book.account.rejected == {"DAILY_LOSS_LIMIT": 1}
    assert not book.order
    for m in range(23, book.cutoff + 1):
        book.step(m)
    a = book.finish()
    assert a.curve[-1]["daily_lock"]
    _, later = reversal()
    later.date = "2026-04-03"
    next_session = Session(later, "raid", cfg, account=a)
    assert not next_session.blocked and next_session.opening == a.curve[-1]["equity"]


def test_single_position_and_exit_minute():
    _, d, sig = exercise()
    book = Session(d, "raid", Settings())
    for m in range(1, 24):
        book.step(m, entry_at(sig, d, m) if m in (20, 21, 23) else None)
    assert book.account.rejected == {"POSITION_OPEN": 1, "EXIT_MINUTE": 1}
    assert not book.order and len(book.account.trades) == 1


@pytest.mark.parametrize(
    "args,reason",
    [
        ({"age": 6}, "STALE_OR_THIN_QUOTE"),
        ({"idx": 6}, "STALE_INDEX"),
        ({"bs": 64}, "STALE_OR_THIN_QUOTE"),
        ({"qs": 64}, "STALE_OR_THIN_QUOTE"),
        ({"bid": 80}, "SPREAD_EXCEEDS_STOP"),
        ({"connected": False}, "ENTRIES_PAUSED"),
        ({"offset": 6}, "OUTSIDE_DECISION_WINDOW"),
        ({"offset": 0}, "OUTSIDE_DECISION_WINDOW"),
        ({"key": CALL}, "STALE_OR_THIN_QUOTE"),
        ({"enabled": False}, "ENTRIES_PAUSED"),
    ],
)
def test_quotes(args, reason):
    h, d, _ = exercise()
    _, a = play(d, h, quotes=True, frames={20: snapshot(d, 20, **args), 21: snapshot(d, 21)})
    assert a.rejected == {reason: 1} and not a.trades


def test_quote_sale_requires_fresh_sufficient_bid():
    h, d, _ = exercise()
    r = Replay(d, h, "raid", quotes=True)
    for _ in range(19):
        r.step()
    r.step(snapshot(d, 20))
    r.step(snapshot(d, 21))
    r.step(snapshot(d, 22))
    r.step(snapshot(d, 23, age=7))
    assert r.session.pending == "Index target" and r.session.order
    r.session.update_quotes(snapshot(d, 23, offset=2, bs=10))
    assert r.session.order
    r.session.update_quotes(snapshot(d, 23, offset=3, bid=104, ask=104.4, qs=0, age=2))  # older
    assert r.session.order
    r.session.update_quotes(snapshot(d, 23, offset=4, bid=104, ask=104.4, qs=0))
    assert not r.session.order
    [t] = r.session.account.trades
    assert t["entry"] == 100.1 and t["exit"] == 104 and t["slippage"] == 0
    assert t["price_source"] == "quote" and t["reason"] == "Index target"


def test_quote_stop_and_missing_bid():
    h, d, _ = exercise()
    _, a = play(
        d, h, quotes=True, frames={20: snapshot(d, 20), 21: snapshot(d, 21, bid=70, ask=72, qs=0)}
    )
    assert a.trades[0]["exit"] == 70 and a.trades[0]["reason"] == "Gap stop"
    _, a = play(d, h, quotes=True, frames={20: snapshot(d, 20)})
    assert not a.trades and a.unresolved[0]["reason"] == "NO_EXIT_BID"
    assert a.unresolved[0]["pending"] == "Index target"


def test_common_waits_for_complete_parent():
    h, d, _ = exercise()
    # Next completed 15m window (15..29) opens at 24011. Its developing
    # reversal is not an exit until row 29 closes.
    paint(d, 23, *([(112, 115, 111, 114)] * 7))
    [trade] = historical(d, h, "raid", exits="common")[1].trades
    assert trade["exit_time"] == "09:45" and trade["reason"] == "Trend reversal"
    assert historical(d, h, "raid", exits="common") == play(d, h, exits="common")


def test_snapshot_clock_rejection_is_atomic():
    h, d, _ = exercise()
    r = Replay(d, h, "raid", quotes=True)
    for _ in range(19):
        r.step()
    before = r.engine.events
    with pytest.raises(ValueError, match="clock"):
        r.step(snapshot(d, 21))
    assert r.engine.events == before and r.engine.next_minute == r.session.minute == 19
    assert r.step(snapshot(d, 20))[-1].kind == "signal"
    assert r.session.order.contract.key == PUT
    candles = Replay(d, h, "raid")
    with pytest.raises(ValueError, match="mix"):
        candles.step(snapshot(d, 1))
    assert candles.session.minute == candles.engine.next_minute == 0


def test_unknown_equity_is_not_a_flat_day():
    h, d, _ = exercise()
    d.bars[PUT][23, 0] = np.nan
    _, book = historical(d, h, "raid")
    [row] = book.curve
    assert row["incomplete"] and row["net"] is row["equity"] is None
    assert row["settled_net"] == 0 and row["settled_equity"] == 500000
    assert book.unresolved[0]["pending"] == "Index target"
    assert not book.trades
