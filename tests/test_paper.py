import json
from dataclasses import asdict

import numpy as np
import pytest

from niftydesk.demo import dates, synthetic_day
from niftydesk.domain import Contract, Day, Quote, Settings, blank, stamp
from niftydesk.execution import size_order
from niftydesk.paper import Paper, initial
from niftydesk.runtime import Runtime, has_position


class PositiveModel:
    def score(self, items):
        return [500.0 for _ in items]


def make_paper(mode):
    day = Day("2026-04-02")
    day.index[:] = [24000, 24002, 23998, 24000, 0, 0]
    day.index[14, 3] = 24001
    day.index[15] = [24001, 24004, 24000, 24003, 0, 0]
    day.index[16:] = [24003, 24004, 24001, 24003, 0, 0]
    tape = blank()
    tape[:] = [100, 101, 99, 100, 1000, 2300]
    day.add(Contract("CE", "2026-04-07", 24000, 65, 0.05, "W", "878"), tape)
    cfg = Settings()
    state = initial(day, cfg, mode, "market", "testing")
    return Paper(state, day, PositiveModel())


def test_stream_buy_ask_exit_bid_duplicate_bar_and_stale_quote():
    p = make_paper("stream")
    ts = stamp(p.day.date, 16).timestamp()
    key = "2026-04-07/CE/24000"
    p.quote(key, Quote(98, 101, 65, 65, ts), 16, ts)
    p.live_minute(16, ts, True)
    acct = p.s["books"]["Options"]
    assert acct["order"]["entry"] == 101
    p.live_minute(16, ts + 1, True)
    p.live_minute(15, ts + 1, True)
    assert len(p.s["signals"]) == 2
    p.flatten(ts + 6)
    assert acct["pending"] == "Emergency exit" and not p.s["trades"]
    p.quote(key, Quote(90, 91, 10, 65, ts + 7), 16, ts + 7)
    assert not p.s["trades"]
    p.quote(key, Quote(103, 105, 65, 65, ts + 9), 16, ts + 9)
    assert p.s["trades"][0]["exit"] == 103
    assert p.s["entries_paused"] and acct["order"] is None


@pytest.mark.parametrize("lag,qty", [(6, 65), (0, 64)])
def test_no_stream_entry_on_stale_price_or_little_depth(lag, qty):
    p = make_paper("stream")
    ts = stamp(p.day.date, 16).timestamp()
    p.quote("2026-04-07/CE/24000", Quote(100, 101, 65, qty, ts), 16, ts)
    p.live_minute(16, ts + lag, True)
    assert not has_position(p.s)
    assert p.s["signals"][-1]["reason"] == "Missing or stale quote"


def test_one_book_can_lock_while_other_stays_open():
    p = make_paper("stream")
    ts = stamp(p.day.date, 16).timestamp()
    c = Contract("FUT", "2026-04-28", 0, 65, 0.1, "M", "343")
    order, _ = size_order(c, p.day.date, 15, 1, "", 24000, p.cfg, cash=500000, today=0)
    p.s["books"]["Futures"]["order"] = asdict(order)
    p.quote(c.key, Quote(23700, 23701, 65, 65, ts), 16, ts)
    assert p.s["books"]["Futures"]["blocked"]
    assert p.s["books"]["Futures"]["net"] < -10000
    p.quote("2026-04-07/CE/24000", Quote(98, 101, 65, 65, ts), 16, ts)
    p.live_minute(16, ts, True)
    assert p.s["books"]["Options"]["order"]
    p.quote("2026-04-07/CE/24000", Quote(98, 101, 65, 65, ts + 1), 365, ts + 1)
    assert not has_position(p.s)
    assert p.s["trades"][-1]["reason"] == "Session close"


def test_unresolved_missing_price_is_not_a_phantom_fill():
    p = make_paper("replay")
    p.day.bars["2026-04-07/CE/24000"][20] = np.nan
    for _ in range(366):
        p.step()
    assert p.s["status"] == "incomplete" and has_position(p.s)
    assert p.s["trades"] == []
    assert p.s["books"]["Options"]["blocked"]


def test_persist_replay_exactly_once(tmp_path):
    rt = Runtime(tmp_path)
    rt.start_replay("2026-11-30", 1, True)
    for _ in range(19):
        rt.control("step")
    assert has_position(rt.session)
    assert rt.session["minute"] == 18
    with pytest.raises(ValueError, match="Close"):
        rt.start_replay("2026-11-27", 1, True)
    with pytest.raises(ValueError, match="Flatten"):
        rt.configure(Settings())
    rt.stop()
    second = Runtime(tmp_path)
    assert second.session["status"] == "paused"
    assert second.session["minute"] == 18
    assert len(second.session["signals"]) == len(rt.session["signals"])
    second.control("step")
    second.control("flatten")
    assert second.session["entries_paused"]
    assert not has_position(second.session)
    assert len(second.session["trades"]) == 1
    third = Runtime(tmp_path)
    third.control("flatten")
    assert third.session["trades"] == second.session["trades"]
    assert len(third.paper_history()) == 1


def test_saved_replay_matches_daily_execution_including_margin(tmp_path):
    rt = Runtime(tmp_path)
    for d in ("2026-11-24", "2026-11-27", "2026-11-30"):
        rt.start_replay(d, 1, True)
        for _ in range(366):
            rt.engine.step()
        assert rt.session["status"] == "finished"
        for b, account in rt.report["accounts"].items():

            def match(t):
                return (t["entry_time"], t["exit_time"], t["contract"], t["net"], t["reason"])

            ref = [match(t) for t in account["trades"] if t["date"] == d]
            actual = [match(t) for t in rt.session["trades"] if t["book"] == b]
            assert ref == actual
            assert rt.engine.view()["books"][b]["balance"] == next(
                x["equity"] for x in account["curve"] if x["date"] == d
            )
    with pytest.raises(ValueError, match="out-of-sample"):
        rt.start_replay("2025-12-19", 1, True)


def test_market_research_partial_contract_coverage_and_frozen_replay(tmp_path):
    rt = Runtime(tmp_path)
    sample = list(dates())[:12]

    def days():
        for iso in sample:
            day = synthetic_day(iso)
            for key in list(day.contracts):
                if day.contracts[key].kind == "FUT":
                    del day.contracts[key]
                    del day.bars[key]
            yield day

    rt.market.save(days())
    rt.research("market", sample[0], sample[-1], Settings())
    rt.task.join(30)
    assert rt.job["status"] == "complete", rt.job
    assert not rt.report["accounts"]["Futures"]["trained"]
    assert rt.report["accounts"]["Options"]["trained"]
    assert rt.report["accounts"]["Futures"]["available_days"] == 0
    last = rt.market.get(sample[-1])
    old = last.index[3, 3]
    last.index[3, 3] *= 1.01
    rt.market.save([last])
    rt.start_replay(sample[-1], 1, True)
    assert rt.engine.day.index[3, 3] == old
    assert rt.session["source"] == "market"
    assert rt.folder(rt.current).joinpath("forward.npz").is_file()
    json.dumps(rt.report, allow_nan=False)


def test_stream_checks_spread_and_first_mark():
    p = make_paper("stream")
    ts = stamp(p.day.date, 16).timestamp()
    key = "2026-04-07/CE/24000"
    p.quote(key, Quote(75, 100, 65, 65, ts), 16, ts)
    p.live_minute(16, ts, True)
    assert p.s["signals"][-1]["reason"] == "Spread exceeds stop distance"
    assert not has_position(p.s)
    p = make_paper("stream")
    p.quote(key, Quote(99, 100, 65, 65, ts), 16, ts)
    p.live_minute(16, ts, True)
    position = p.view()["books"]["Options"]["position"]
    assert position["mark"] == 99 and position["net"] < -65


def test_runtime_stream_reconnect_preserves_day_lock_and_balances(tmp_path, monkeypatch):
    """Use the live feed worker with artificial ticks, then reconnect after a replay."""
    import threading
    from datetime import datetime

    from niftydesk import runtime
    from niftydesk.feed import LiveTape, Tick

    simulated = [stamp("2026-04-02", 16)]
    connected = threading.Event()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return simulated[0]

    def stream(tape, update, stopped):
        ts = int(simulated[0].timestamp()) + 1
        update(
            tape,
            [Tick("INDEX", 24003, ts), Tick("878", 100, ts, 5000, 2000, Quote(99, 100, 65, 65, ts))],
            ts,
        )
        connected.set()

    def start(rt):
        connected.clear()
        rt.start_stream()
        assert connected.wait(5)
        assert rt.state()["paper"]["status"] == "streaming"

    def setup(rt):
        rt.current = "market-fixture"
        rt.report["source"] = "market"
        rt.report["test_end"] = "2026-03-31"
        monkeypatch.setattr(rt, "_models", lambda *_: PositiveModel())

    monkeypatch.setattr(runtime, "configured", lambda: True)
    monkeypatch.setattr(runtime, "datetime", Clock)
    monkeypatch.setattr(
        runtime.feed,
        "live_session",
        lambda iso, cfg: (
            LiveTape(make_paper("stream").day, cfg) if iso == "2026-04-02" else LiveTape(Day(iso), cfg)
        ),
    )
    monkeypatch.setattr(runtime.feed, "stream", stream)
    rt = Runtime(tmp_path)
    setup(rt)
    start(rt)
    assert has_position(rt.session)
    key = rt.session["id"]
    # Simulate an adverse move and a loss lock on the other book.
    ts = simulated[0].timestamp() + 2
    rt.engine.quote("2026-04-07/CE/24000", Quote(65, 66, 65, 65, ts), 16, ts)
    rt.session["books"]["Futures"].update(net=-10100, blocked=True)
    loss = rt.session["books"]["Options"]["net"]
    assert loss < -2000 and not has_position(rt.session)
    rt.control("disconnect")
    rt.select("demo")
    rt.start_replay("2026-11-30", 1, True)
    rt.control("pause")
    rt.stop()

    rt = Runtime(tmp_path)
    setup(rt)
    start(rt)
    assert rt.session["id"] == key and rt.session["entries_paused"]
    assert rt.session["books"]["Futures"]["blocked"]
    assert rt.session["books"]["Options"]["net"] == loss
    assert len(rt.session["trades"]) == 1
    assert not has_position(rt.session)
    rt.control("disconnect")
    simulated[0] = stamp("2026-04-06", 15)
    start(rt)
    assert rt.session["id"] != key
    assert not rt.session["books"]["Futures"]["blocked"]
    assert rt.session["books"]["Futures"]["opening"] == 489900
    assert rt.session["books"]["Options"]["opening"] == 500000 + loss
    assert rt.session["books"]["Options"]["net"] == 0
    rt.stop()


def test_offline_unresolved_becomes_incomplete_without_fabricating_exit(tmp_path, monkeypatch):
    from datetime import datetime

    from niftydesk import runtime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return stamp("2026-04-06", 12)

    p = make_paper("stream")
    ts = stamp(p.day.date, 16).timestamp()
    p.quote("2026-04-07/CE/24000", Quote(98, 101, 65, 65, ts), 16, ts)
    p.live_minute(16, ts, True)
    rt = Runtime(tmp_path)
    p.s.update(id="previous", status="streaming")
    rt.session = p.s
    rt.stop()
    monkeypatch.setattr(runtime, "datetime", Clock)
    rt = Runtime(tmp_path)
    assert rt.session["status"] == "incomplete"
    assert has_position(rt.session) and rt.session["trades"] == []
    rt.start_replay("2026-11-30", 1, True)
    assert rt.read("stream", {})["status"] == "incomplete"
    rt.stop()
