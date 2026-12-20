import numpy as np
import pytest
from pydantic import ValidationError

from niftydesk.backtest import Ledger, build_day, metrics, splits, training_data
from niftydesk.demo import END, START, dates, synthetic_day
from niftydesk.domain import C, Contract, Day, Settings, V, blank, clock
from niftydesk.execution import charges, close_order, fill_price, size_order
from niftydesk.strategy import FEATURES, candidates, setup_at, universe


def toy_day():
    day = Day("2026-04-02")
    # Build a single upward breakout, with an entry at minute 16.
    day.index[:] = [24000, 24002, 23998, 24000, 0, 0]
    day.index[14, C] = 24001
    day.index[15] = [24001, 24004, 24000, 24003, 0, 0]
    day.index[16:] = [24003, 24004, 24001, 24003, 0, 0]
    tape = blank()
    tape[:] = [100, 101, 99, 100, 1000, 2300]
    day.add(Contract("CE", "2026-04-07", 24000, 65, 0.05, "W", "878"), tape)
    return day


def test_signal_uses_only_completed_bars_and_actual_next_open():
    cfg = Settings()
    d = toy_day()
    assert setup_at(d, 15, cfg) is None
    signal = setup_at(d, 16, cfg)
    assert signal and signal.direction == 1 and signal.spot == 24003
    (item,) = candidates(d, signal, d.listed(cfg), cfg)
    assert len(item.features) == len(FEATURES)
    d.index[16:, :4] *= 1.1
    d.bars[item.contract.key][16:, :4] *= 2
    future_signal = setup_at(d, 16, cfg)
    assert signal == future_signal
    assert candidates(d, future_signal, d.listed(cfg), cfg) == [item]
    events, _ = build_day(d, cfg)
    assert events[0][1][0].raw == 200
    d.index[13] = np.nan
    assert setup_at(d, 16, cfg) is None


def test_loss_budget_whole_lots_premium_and_stop_fill():
    cfg = Settings(max_lots=3)
    call = Contract("CE", "2026-04-07", 24000, 65, 0.05, "W")

    def buy(cash, today):
        return size_order(call, "2026-04-02", 30, 1, "ATM", 200, cfg, cash=cash, today=today)

    order, _ = buy(500000, 0)
    assert order.qty == 65 and order.entry == 200.05
    assert 0 < order.risk <= 5000
    assert order.required > order.entry * order.qty
    assert close_order(order, 41, order.stop, "Stop loss", cfg)["net"] == -order.risk
    assert buy(order.required - 0.01, 0)[1] == "Insufficient premium"
    assert buy(order.required, 0)[0] == order
    assert buy(500000, -9500)[0] is None
    assert buy(500000, -10000)[1] == "Daily loss limit"
    assert buy(500000, 5000)[0].qty == 65


def test_only_long_directional_options_are_allowed():
    cfg = Settings()
    with pytest.raises(ValueError, match="instrument"):
        Contract("FUT", "2026-04-28", 0, 65, 0.1, "M")
    for kind, direction in (("CE", 1), ("PE", -1)):
        option = Contract(kind, "2026-04-07", 24000, 65, 0.05, "W")
        order, _ = size_order(
            option, "2026-04-02", 15, direction, "ATM", 100, cfg, cash=500000, today=0
        )
        assert order.side == 1 and order.stop < order.entry
        trade = close_order(order, 25, 125, "Session close", cfg)
        assert trade["net"] > 0 and trade["side"] == "Long"
        with pytest.raises(ValueError, match="Buy calls"):
            size_order(option, "2026-04-02", 15, -direction, "ATM", 100, cfg, cash=500000, today=0)


def test_fee_schedule_and_adverse_ticks():
    with pytest.raises(ValueError, match="calls and puts"):
        charges("2026-04-01", "FUT", 1000000, 1000000, 20)
    assert charges("2024-09-30", "CE", 1000000, 1000000, 20)["stt"] == 625
    assert charges("2024-10-01", "PE", 1000000, 1000000, 20)["stt"] == 1000
    assert charges("2026-03-31", "CE", 10000, 10000, 20)["stt"] == 10
    assert charges("2026-04-01", "PE", 10000, 10000, 20)["stt"] == 15
    assert charges("2026-04-01", "CE", 1000000, 1000000, 20) == {
        "stt": 1500,
        "stamp": 30,
        "exchange_ipft": 710.60,
        "sebi": 2,
        "gst": 135.47,
        "brokerage": 40,
    }
    assert fill_price(100.021, 1, 0.05, 1) == 100.1
    assert fill_price(100.021, -1, 0.05, 1) == 99.95
    assert fill_price(0.05, -1, 0.05, 3) == 0.05
    with pytest.raises(ValueError):
        fill_price(float("nan"), -1, 0.1)


def test_strikes_respect_call_put_direction_expiry_and_lot_changes():
    d = Day("2025-12-22")
    for kind in ["CE", "PE"]:
        for strike in [24000, 24050, 24100]:
            d.add(Contract(kind, "2025-12-23", strike, 75, 0.05, "W"))
            d.add(Contract(kind, "2026-01-27", strike, 65, 0.05, "M"))
    listed = d.listed(Settings())
    assert {(c.expiry, c.lot) for c in listed[0].values()} == {("2025-12-23", 75)}
    assert [(c.strike, b) for c, b in universe(listed, 24053, 1)] == [
        (24050, "ATM"),
        (24000, "ITM"),
        (24100, "OTM"),
    ]
    assert [(c.strike, b) for c, b in universe(listed, 24053, -1)] == [
        (24050, "ATM"),
        (24100, "ITM"),
        (24000, "OTM"),
    ]
    day = synthetic_day("2026-11-24")
    assert {c.expiry for c in day.listed(Settings())[0].values()} == {day.date}
    assert day.listed(Settings(include_expiry=False)) == ({}, [])
    expiry_day = Day("2025-12-23")
    for option in d.contracts.values():
        if option.kind != "INDEX":
            expiry_day.add(option)
    assert expiry_day.listed(Settings(include_expiry=False)) == ({}, [])


def test_cutoff_and_earlier_scheduled_exit():
    cfg = Settings()
    day = toy_day()
    assert clock(day.cutoff(cfg)) == "15:20"
    day.close = 100
    assert day.cutoff(cfg) == 95
    events, _ = build_day(day, cfg)
    assert events[0][1][0].exit.minute == 95
    assert events[0][1][0].exit.reason == "Session close"
    day.index[29, C] = 23999
    assert build_day(day, cfg)[0][0][1][0].exit.minute == 30
    with pytest.raises(ValidationError):
        Settings(cutoff="15:30")
    with pytest.raises(ValidationError):
        Settings(per_trade=10001, daily_loss=10000)


def test_gap_stop_and_missing_exit_block():
    d = toy_day()
    cfg = Settings()
    bars = d.bars["2026-04-07/CE/24000"]
    bars[21, :4] = [35, 38, 33, 36]
    events, _ = build_day(d, cfg)
    sample = events[0][1][0]
    assert sample.exit.reason == "Gap stop"
    assert sample.exit.price == 35
    bars[20] = np.nan
    events, _ = build_day(d, cfg)
    sample = events[0][1][0]
    assert sample.target is None
    sample.score = 10
    ledger = Ledger("Options", cfg)
    ledger.session(d.date, events, False)
    assert ledger.unresolved and not ledger.trades
    assert ledger.unresolved[0]["gap_time"] == "09:35"
    assert ledger.curve[0]["incomplete"]


def test_zero_volume_at_exit_records_an_unpriced_minute_and_excludes_target():
    day = toy_day()
    cfg = Settings()
    bars = day.bars["2026-04-07/CE/24000"]
    bars[day.cutoff(cfg), 4] = 0
    events, _ = build_day(day, cfg)
    sample = events[0][1][0]
    assert sample.target is None
    sample.score = 10
    for variant in ("model", "stress", "momentum"):
        ledger = Ledger("Options", cfg, variant)
        ledger.session(day.date, events, True)
        assert ledger.unresolved[0]["time"] == "09:31"
        assert ledger.unresolved[0]["gap_time"] == "15:20"
        assert not ledger.trades


@pytest.mark.parametrize("variant", ["model", "stress", "momentum"])
@pytest.mark.parametrize("holdout", [True, False])
def test_gap_modes_keep_closed_cash_skip_remaining_setups_and_split_holdout(variant, holdout):
    cfg = Settings()
    d = toy_day()
    # Three distinct setups. Close the first at its stop, lose the second's price,
    # then observe a third fully priced setup that must never fill on the same day.
    d.index[20] = [24003, 24007, 24001, 24006, 0, 0]
    d.index[25] = [24003, 24010, 24001, 24009, 0, 0]
    tape = d.bars["2026-04-07/CE/24000"]
    tape[17, :4] = [100, 101, 70, 99]
    tape[24] = np.nan
    events, _ = build_day(d, cfg)
    assert [minute for minute, _ in events] == [16, 21, 26]
    for _, (case,) in events:
        case.score = 500
    assert events[1][1][0].target is None
    samples = training_data({d.date: events}, [d.date])["Options"]
    assert len(samples) == 2
    strict = Ledger("Options", cfg, variant)
    explore = Ledger("Options", cfg, variant, mode="exploratory")
    for ledger in (strict, explore):
        ledger.session(d.date, events, holdout)
        assert len(ledger.trades) == 1
        first = ledger.trades[0]
        assert first["entry_time"] == "09:31" and first["net"] < 0
        assert ledger.net == first["net"] == ledger.curve[0]["net"]
        assert ledger.summary()["fees"] == first["fees"]
        assert ledger.curve[0]["equity"] == cfg.capital + first["net"]
        assert not ledger.rejected
    assert strict.unresolved == explore.excluded and not strict.excluded and not explore.unresolved
    (gap,) = explore.excluded
    assert gap["time"] == "09:36" and gap["gap_time"] == "09:39"
    assert gap["reason"] == "Missing candle" and gap["holdout"] == holdout
    assert gap["entry"] > gap["stop"] > 0 and gap["qty"] == 65
    assert {"exit", "exit_time", "gross", "net", "fees"}.isdisjoint(gap)
    assert strict.curve[0]["incomplete"] and not strict.curve[0]["excluded"]
    assert not explore.curve[0]["incomplete"] and explore.curve[0]["excluded"]

    next_day = toy_day()
    next_day.date = "2026-04-06"
    clean, _ = build_day(next_day, cfg)
    clean[0][1][0].score = 500
    for ledger in (strict, explore):
        ledger.session(next_day.date, clean, True)
        assert ledger.summary()["sharpe"] is None
    assert strict.curve[-1]["incomplete"] and len(strict.trades) == 1
    assert len(explore.trades) == 2 and explore.trades[-1]["date"] == next_day.date
    assert not explore.curve[-1]["excluded"] and not explore.curve[-1]["incomplete"]
    assert explore.summary()["equity"] == round(cfg.capital + sum(t["net"] for t in explore.trades), 2)
    assert explore.holdout_summary()["excluded"] == ([gap] if holdout else [])
    assert explore.holdout_summary()["equity"] == explore.summary()["equity"]
    if holdout:
        assert strict.holdout_summary()["unresolved"] == [gap]
    else:
        assert strict.holdout_summary() is None
        assert explore.holdout_summary()["net"] == explore.trades[-1]["net"]


@pytest.mark.parametrize("minute", [20, 365])
def test_exploratory_records_zero_volume_even_on_exit_without_reranking(minute):
    cfg = Settings()
    d = toy_day()
    tape = d.bars["2026-04-07/CE/24000"]
    d.add(Contract("CE", "2026-04-07", 24050, 65, 0.05, "W"), tape.copy())
    tape[minute, V] = 0
    events, _ = build_day(d, cfg)
    for case in events[0][1]:
        case.score = 500 if case.item.bucket == "ATM" else 5
    for bucket in ("", "ATM", "OTM"):
        ledger = Ledger("Options", cfg, bucket=bucket, mode="exploratory")
        ledger.session(d.date, events, False)
        if bucket == "OTM":
            assert len(ledger.trades) == 1 and not ledger.excluded
        else:
            (gap,) = ledger.excluded
            assert gap["reason"] == "No positive volume" and gap["gap_time"] == clock(minute)
            assert gap["bucket"] == "ATM" and not ledger.trades
            assert ledger.summary()["win_pct"] is None and ledger.summary()["equity"] == cfg.capital


def test_exploratory_does_not_hide_other_failures():
    d = toy_day()
    cfg = Settings()
    with pytest.raises(ValueError, match="strict or exploratory"):
        Ledger("Options", cfg, mode="ignore")
    events, _ = build_day(d, cfg)
    sample = events[0][1][0]
    sample.score = 100
    sample.exit = None
    ledger = Ledger("Options", cfg, mode="exploratory")
    ledger.session(d.date, events, False)
    assert ledger.unresolved[0]["reason"] == "Unresolved exit"
    assert not ledger.excluded and not ledger.trades


@pytest.mark.parametrize("mode", ["strict", "exploratory"])
def test_no_rank_by_future_fill_availability(mode):
    d = toy_day()
    c = Contract("CE", "2026-04-07", 24050, 65, 0.05, "W")
    d.add(c, d.bars["2026-04-07/CE/24000"].copy())
    d.bars[c.key][16] = np.nan
    events, _ = build_day(d, Settings())
    for case in events[0][1]:
        case.score = 5 if case.item.bucket == "ATM" else 100
    ledger = Ledger("Options", Settings(), mode=mode)
    ledger.session(d.date, events, False)
    assert not ledger.trades and ledger.rejected["No executable next open"] == 1
    assert not ledger.excluded and not ledger.unresolved


def test_frozen_holdout_and_metrics():
    groups, full = splits(list(dates()), START, END)
    assert full and len(groups) == 10 and groups[-1][2] is True
    assert all(max(train) < min(test) for train, test, _ in groups)
    assert groups[-1][1][0] == "2026-09-01"
    short = list(dates())[:15]
    assert not splits(short, short[0], short[-1])[1]
    with pytest.raises(ValueError):
        splits(short[:4], short[0], short[3])
    trades = [{"net": n, "gross": n + 10, "fees": 10, "slippage": 1} for n in (100, -50, -60, 50)]
    s = metrics(trades, [{"net": 20}, {"net": 20}], 1000)
    assert s["net"] == 40 and s["gross"] == 80 and s["win_pct"] == 50 and s["drawdown"] == 10
    assert s["profit_factor"] == 1.36 and s["expectancy"] == 10
    assert metrics([], [], 1000)["win_pct"] is None


def test_dates_straddling_twenty_four_calendar_months_can_still_be_too_short():
    periods = list(dates("2024-12-26", "2026-11-05"))
    assert not splits(periods, periods[0], periods[-1])[1]
    all_dates = list(dates())
    # Entire month missing inside the same outer dates.
    sparse = [d for d in all_dates if not d.startswith("2025-09")]
    assert not splits(sparse, sparse[0], sparse[-1])[1]
    # A true mid-month to mid-month two year sample.
    from datetime import date, timedelta

    trading = [(date(2024, 11, 14) + timedelta(i)) for i in range(730)]
    trading = [d.isoformat() for d in trading if d.weekday() < 5]
    windows, full = splits(trading, trading[0], trading[-1])
    assert full and len(windows) == 10
    assert windows[0][1][0] == "2025-11-14"
    assert windows[-1][1][0] == "2026-08-14"
    assert len({d for _, test, _ in windows for d in test}) == sum(len(t) for _, t, _ in windows)


def test_partial_csv_strikes_do_not_relabel_distant_contracts_as_atm():
    day = Day("2026-04-02")
    for strike in (24000, 24100):
        day.add(Contract("CE", "2026-04-07", strike, 65, 0.05, "W"))
    ls = day.listed(Settings())
    assert list(universe(ls, 24054, 1)) == []
    assert [(x.strike, label) for x, label in universe(ls, 24008, 1)] == [(24000, "ATM")]
