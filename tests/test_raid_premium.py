"""Paired premium execution tests on invented contracts. No real broker or data."""

import csv
import io
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from niftydesk.app import create_app
from niftydesk.domain import C, H, L, O, Settings, V, clock
from niftydesk.execution import charges
from niftydesk.ict.playback import Playback
from niftydesk.ict.premium import STRATEGY, Policy, PremiumSession
from niftydesk.ict.premium_study import POLICIES, PRIMARY, review_stop, validate_saved
from niftydesk.ict_v1.adapter import Session
from niftydesk.ict_v1.engine import Engine
from niftydesk.ict_v1.examples import TODAY, history, reversal
from niftydesk.ict_v1.replay import settle

DATES = ("2026-03-26", "2026-03-27", "2026-03-30", "2026-03-31", "2026-04-01", TODAY, "2026-04-03")
PE = "2026-04-07/PE/24000"
CE = "2026-04-07/CE/24000"


def setup(p=None, *, bull=False, target=5000.0, cfg=None):
    past, day = reversal(bullish=bull)
    s = PremiumSession(day, cfg or Settings(max_lots=6), p or Policy(confirm=True), target)
    (signal,) = (e for e in Engine("raid", s.settings).run(day, past) if e.kind == "signal")
    return day, s, signal, day.bars[CE if bull else PE]


def advance(s, end, *signals):
    events = {e.minute: e for e in signals}
    for m in range(s.minute + 1, end + 1):
        s.step(m, events.get(m))


def mark(tape, m, o, h, low, c):
    tape[m] = [o, h, low, c, 12000, 10000]


@pytest.mark.parametrize("bull", (True, False))
def test_wait_uses_one_closed_bar_same_strike_and_original_spot(bull):
    day, s, signal, opt = setup(bull=bull)
    # Make the confirming candle unavailable until the next open. Changing
    # strike at the new spot would be a different trade.
    correct = opt[20].copy()
    opt[20:] = np.nan
    day.index[21:] = np.nan
    advance(s, 20, signal)
    assert s.waiting.view() == {
        "signal_time": "09:35",
        "contract": CE if bull else PE,
        "return_high": 100.0,
        "spot": signal.levels["spot"],
        "direction": signal.direction,
        "check_at": "09:36",
    }
    assert not s.order and not s.account.decisions
    opt[20] = correct
    opt[21, [O, V]] = [111.0, 12000]
    s.step(21)
    assert not s.waiting and s.order.minute == 21 and s.order.entry == 111.05
    assert s.order.contract.key == (CE if bull else PE)
    assert s.order.qty == 3 * 65 and s.order.risk <= 5000
    d = s.account.decisions[0]
    assert d["confirm_price"] == 103 and d["signal_time"] == "09:35" and d["time"] == "09:36"
    assert s.signal is signal


@pytest.mark.parametrize(
    "case,code",
    [
        ("previous", "NO_PRIOR_PREMIUM"),
        ("missing", "NO_CONFIRMATION_PREMIUM"),
        ("equal", "PREMIUM_NOT_CONFIRMED"),
        ("spot", "SPOT_NOT_CONFIRMED"),
        ("index", "CONFIRM_INDEX_FEED_GAP"),
        ("fail", "CONFIRM_INDEX_INVALIDATION"),
        ("target", "CONFIRM_INDEX_TARGET"),
        ("late", "NO_CONFIRMATION_TIME"),
        ("entry", "NO_EXECUTABLE_NEXT_OPEN"),
    ],
)
def test_one_rejection_per_unfilled_signal(case, code):
    day, s, signal, opt = setup()
    if case == "previous":
        opt[19, V] = 0
    if case == "missing":
        opt[20, V] = 0
    if case == "equal":
        opt[20, C] = opt[19, H]
    if case == "spot":
        day.index[20, C] = signal.levels["spot"]
    if case == "index":
        day.index[20] = np.nan
    if case == "fail":
        day.index[20, H] = signal.levels["protection"] + 0.05
    if case == "target":
        day.index[20, L] = signal.levels["target"]
    if case == "late":
        signal = replace(signal, until=signal.minute)
    if case == "entry":
        opt[21, V] = 0
    b = settle(s, [signal])
    assert b.rejected == {code: 1}
    assert len(b.decisions) == 1 and b.decisions[0]["reason"] == code
    assert not b.trades and not b.unresolved and not s.waiting


def test_mark_based_soft_exit_resizes_before_entry_and_hard_stop_stays_active():
    _, s, signal, tape = setup(Policy(on_close=True))
    mark(tape, 20, 100, 110, 75, 95)
    mark(tape, 21, 95, 99, 75, 79)
    mark(tape, 22, 73, 80, 72, 78)
    advance(s, 21, signal)
    assert s.order.qty == 2 * 65 and s.order.stop == 70.0 and s.soft == 80
    assert s.order.risk <= 5000
    s.step(22)
    (trade,) = s.account.trades
    assert trade["reason"] == "Premium close stop" and trade["exit"] == 72.95
    assert trade["close_stop"] == 80 and trade["exit_time"] == clock(22)
    _, s, signal, tape = setup(Policy(on_close=True))
    mark(tape, 20, 100, 110, 69, 105)
    (trade,) = settle(s, [signal]).trades
    assert trade["reason"] == "Stop loss" and trade["exit"] == 69.95
    assert trade["exit_time"] == clock(20)


def test_profit_lock_persists_after_bad_gap_and_rejects_next_valid_signal():
    day, s, signal, tape = setup(Policy(lock=True, trail=True, partial=True), target=1000.0)
    # The marked gain is never booked at a favourable historical close.
    mark(tape, 20, 100, 117, 90, 115)
    mark(tape, 21, 61, 103, 60, 100)
    again = replace(signal, minute=31, levels={**signal.levels, "spot": day.index[30, C]})
    b = settle(s, [signal, again])
    (trade,) = b.trades
    assert trade["reason"] == "Daily profit target" and trade["exit"] == 60.95
    assert not trade["partial"] and trade["net"] < -5000
    assert b.curve[-1]["profit_lock"]["observed_net"] > 1000
    assert b.curve[-1]["profit_lock"]["basis"] == "Completed minute"
    assert b.rejected == {"DAILY_PROFIT_LOCK": 1} and s.blocked
    assert b.net == s.today == trade["net"] == b.curve[-1]["net"]
    day.date = "2026-04-03"
    new = PremiumSession(day, s.settings, s.policy, 1000.0, account=b)
    assert new.lock is None and not new.blocked and new.today == 0 and new.opening == s.cash


def test_daily_profit_lock_after_a_realized_gain_and_ignores_intrabar_wick():
    _, s, signal, tape = setup(Policy(lock=True), target=800.0)
    tape[20, H] = 140
    advance(s, 21, signal)
    assert s.lock is None
    advance(s, 23)
    assert s.lock["basis"] == "Closed trade" and s.lock["observed_net"] == s.today
    assert s.today > 800 and not s.order


def test_loss_first_on_ambiguous_bar_before_trigger_and_no_phantom_lock():
    _, s, signal, tape = setup(Policy(trail=True, partial=True, lock=True), target=500.0)
    mark(tape, 20, 100, 135, 75, 125)
    (trade,) = settle(s, [signal]).trades
    assert trade["exit"] == 79.95 and not trade["trail_moves"] and not trade["partial"]
    assert s.lock is None and trade["reason"] == "Stop loss"


def test_slice_is_whole_lots_charged_once_then_remainder_trails():
    cfg = Settings(max_lots=5, per_trade=9000.0)
    _, s, signal, tape = setup(Policy(trail=True, partial=True), cfg=cfg)
    mark(tape, 20, 100, 123, 91, 120)
    mark(tape, 21, 121, 127, 113, 125)
    mark(tape, 22, 118, 122, 113, 119)
    advance(s, 21, signal)
    part = s.partial
    assert part["qty"] == 2 * 65 and s.order.qty == 3 * 65
    assert part["exit"] == 120.95 and part["time"] == clock(21)
    assert s.today == part["net"] == s.account.net and not s.account.trades
    assert s.order.stop == 109.95
    assert s.open_net(120.95) + s.today == pytest.approx(s._combined(120.95)[2])
    advance(s, 23)
    (t,) = s.account.trades
    assert t["reason"] == "Trailing stop" and t["exit_time"] == clock(22)
    assert t["qty"] == 325 and t["final_qty"] == 195 and t["final_exit"] == 114.90
    assert t["stop"] == 80.0 and [x["stop"] for x in t["trail_moves"]] == [109.95, 114.95]
    sale = 120.95 * 130 + 114.90 * 195
    buy = 100.05 * 325
    fees = charges(TODAY, "PE", buy, sale, 30.0)
    assert t["charges"] == fees and fees["brokerage"] == 60.0
    assert t["fees"] == round(sum(fees.values()), 2)
    assert t["gross"] == round(sale - buy, 2) and t["slippage"] == 32.5
    assert t["exit"] == round(sale / 325, 6)
    assert s.account.net == t["net"] == s.today == round(sale - buy - sum(fees.values()), 2)
    assert t["balance"] == s.cash == round(cfg.capital + t["net"], 2)


def test_one_lot_never_splits_and_new_stop_cannot_improve_gap_price():
    _, s, signal, tape = setup(Policy(trail=True, partial=True), cfg=Settings())
    mark(tape, 20, 100, 120, 90, 120)
    mark(tape, 21, 85, 86, 84, 85)
    (trade,) = settle(s, [signal]).trades
    assert trade["reason"] == "Trailing gap stop" and trade["exit"] == 84.95
    assert trade["charges"]["brokerage"] == 40 and not trade["partial"]


def test_missing_remainder_keeps_slice_but_withholds_pnl_and_prevents_reentry():
    _, s, signal, tape = setup(Policy(trail=True, partial=True))
    mark(tape, 20, 100, 120, 90, 120)
    mark(tape, 21, 120, 124, 112, 119)
    tape[22, V] = 0
    b = settle(s, [signal])
    (hole,) = b.unresolved
    assert not b.trades and hole["partial"]["qty"] == 65 and b.net == hole["partial"]["net"]
    assert hole["initial_qty"] == 195 and hole["order"]["qty"] == 130
    assert b.curve[-1]["net"] is None and b.curve[-1]["settled_net"] == b.net
    assert s.blocked and s.order and hole["reason"] == "MISSING_HELD_OPEN"


def test_stop_review_keeps_strike_reports_overlap_and_missing_followup():
    day, s, signal, opt = setup(Policy())
    mark(opt, 20, 100, 105, 72, 92)
    (tr,) = settle(Session(day, "raid", s.settings), [signal]).trades
    r = review_stop(day, tr, s.settings)
    assert r["timing"] == "premium_first" and r["later_net"] > 0 and r["actual_net"] < 0
    assert r["later_price"] == 104.95 and r["later_time"] == clock(23)
    opt[22, V] = 0
    r = review_stop(day, tr, s.settings)
    assert r["later_net"] is None and r["reason"] == "Missing option price"
    day.index[20, H] = signal.levels["protection"] + 0.05
    r = review_stop(day, tr, s.settings)
    assert r["timing"] == "same_minute" and r["difference"] is None
    day.index[20] = np.nan
    assert review_stop(day, tr, s.settings)["timing"] == "unknown"


def application(root):
    return TestClient(create_app(root), base_url="http://127.0.0.1:4137", headers={"X-NiftyDesk": "1"})


def save_days(runtime):
    days = []
    for d in DATES:
        if d == TODAY:
            _, day = reversal()
            # A stopped benchmark and a genuine higher close for confirmation.
            mark(day.bars[PE], 20, 100, 105, 72, 103)
            mark(day.bars[PE], 21, 100, 121, 99, 120)
            mark(day.bars[PE], 22, 119, 123, 112, 117)
        else:
            day = history()[0]
        day.date = d
        days.append(day)
    runtime.market.save(days)


def run_study(c, **kwargs):
    body = {
        "source": "market",
        "strategy": STRATEGY,
        "start": DATES[0],
        "end": DATES[-1],
        "settings": {"max_lots": 5},
        "daily_target": 2500,
        "verified_contracts": True,
        **kwargs,
    }
    c.post("/api/research", json=body).raise_for_status()
    rt = c.app.state.runtime
    rt.task.join(40)
    assert rt.job["status"] == "complete", rt.job
    return c.get("/api/report").raise_for_status().json()


@pytest.mark.parametrize(
    "overrides",
    [
        {"settings": {"max_lots": 7}},
        {"daily_target": False},
        {"daily_target": 0},
        {"daily_target": -1},
        {"daily_target": "5000"},
        {"daily_target": 5000, "strategy": "raid"},
        {"daily_target": 5000, "strategy": "ranked"},
        {"mode": "exploratory"},
    ],
)
def test_controlled_inputs(overrides, tmp_path):
    body = {
        "source": "market",
        "strategy": STRATEGY,
        "start": DATES[0],
        "end": DATES[-1],
        "settings": {},
    }
    with application(tmp_path) as c:
        assert c.post("/api/research", json={**body, **overrides}).status_code == 422


def test_independent_studies_journal_checkpoint_and_replay(tmp_path, monkeypatch):
    def forbidden(*a, **k):
        pytest.fail("No broker or credentials for an offline study")

    monkeypatch.setattr("niftydesk.runtime.configured", lambda: False)
    for key in (
        "niftydesk.app.Dhan",
        "niftydesk.dhan.credentials",
        "niftydesk.runtime.sync",
        "niftydesk.runtime.feed.stream",
    ):
        monkeypatch.setattr(key, forbidden)
    with application(tmp_path) as c:
        rt = c.app.state.runtime
        defaults = c.get("/api/state").json()["settings"]
        save_days(rt)
        untouched = run_study(c, strategy="raid", daily_target=None)
        unavailable = run_study(c, verified_contracts=False)
        assert unavailable["status"] == "CONTRACTS_NOT_VERIFIED" and not unavailable["accounts"]
        assert set(unavailable["diagnostics"]) == {"raid"}
        report = run_study(c)
        assert set(report["accounts"]) == set(POLICIES) | {k + ".2x" for k in POLICIES}
        assert set(report["diagnostics"]) == {"raid"}
        assert report["diagnostics"] == untouched["diagnostics"]
        assert report["premium"]["target"] == 2500
        assert len({v["policy_hash"] for v in report["accounts"].values()}) == 2 * len(POLICIES)
        for k, v in untouched["accounts"]["raid"].items():
            assert report["accounts"]["raid"][k] == v
        s = rt.ict.current()
        assert s.account == PRIMARY
        track = report["accounts"][PRIMARY]
        assert track["lock_review"]["triggered"] == 1
        assert track["lock_review"]["rows"][0]["time"] == "09:37"
        assert track["goal"] is None and track["all"]["closed"] == 1
        assert track["stop_review"]["stops"] == 0
        stops = report["accounts"]["raid"]["stop_review"]
        assert stops["early"] == stops["recovered"] == 1
        assert c.post("/api/stream", json={"strategy": STRATEGY}).status_code == 422
        assert c.get("/api/state").json()["settings"] == defaults
        # Every account reconciles on the same spot path including doubled costs.
        for key, acct in report["accounts"].items():
            pick = s.select(key)
            p = Playback(pick, TODAY, 1, False)
            while p.minute < p.cutoff:
                p.advance()
                if p.minute in (20, 21, 22) and key == "raid.partial":
                    before = p.view()
                    assert "later_net" not in str(before)
                    if p.minute == 20:
                        assert before["book"]["waiting"] and not before["decisions"]
                    if p.minute == 22:
                        assert before["book"]["position"]["partial"]["qty"] == 65
                    p = Playback.restore(pick, p.checkpoint())
                    assert p.view() == before
            assert (
                p.status == "finished"
                and p.view()["book"]["equity"] == acct["all"]["metrics"]["equity"]
            )
        rid = report["id"]
        params = {"run_id": rid, "account": PRIMARY}
        for key, kind in ((PRIMARY, "locks"), ("raid", "stops")):
            c.post("/api/select", json={"id": rid, "account": key}).raise_for_status()
            csvtext = (
                c.get("/api/ict/review.csv", params={"run_id": rid, "account": key, "kind": kind})
                .raise_for_status()
                .text
            )
            (row,) = csv.DictReader(io.StringIO(csvtext))
            assert row["account"] == key and row["date"] == TODAY
            assert row["policy_hash"] == report["accounts"][key]["policy_hash"]
        assert c.get("/api/ict/review.csv", params={**params, "kind": "locks"}).status_code == 400
        c.post("/api/select", json={"id": rid, "account": "raid.partial"}).raise_for_status()
        csvtext = (
            c.get("/api/ict/trades.csv", params={**params, "account": "raid.partial"})
            .raise_for_status()
            .text
        )
        (trade,) = csv.DictReader(io.StringIO(csvtext))
        assert trade["final_qty"] == "130" and trade["qty"] == "195" and "09:37" in trade["partial"]
        rt.ict.start(rid, "raid.partial", TODAY, 1, True, False)
        for _ in range(22):
            rt.ict.tick()
        saved = rt.ict.player.view()
        assert saved["book"]["position"]["partial"]
    with application(tmp_path) as c:
        assert c.app.state.runtime.ict.player.view() == saved
        assert c.get("/api/report").json() == {**report, "selected_account": "raid.partial"}
        c.post("/api/select", json={"id": untouched["id"]}).raise_for_status()
        assert c.get("/api/report").json() == untouched
        c.post("/api/select", json={"id": rid}).raise_for_status()
        assert c.get("/api/report").json() == {**report, "selected_account": "raid.partial"}
        report["premium"]["target"] = 1
        with pytest.raises(ValueError):
            validate_saved(report)


def test_optional_runner_keeps_raid_invalidation_and_does_not_enter_after_target():
    policy = Policy(confirm=True, premium_only=True, trail=True, runner=True)
    day, s, signal, _ = setup(policy)
    day.index[20, C] = signal.levels["spot"]
    day.index[24, H] = signal.levels["protection"] + 1
    (trade,) = settle(s, [signal]).trades
    assert trade["reason"] == "Index invalidation" and trade["exit_time"] == clock(25)
    day, s, signal, _ = setup(policy)
    day.index[20, L] = signal.levels["target"]
    assert settle(s, [signal]).rejected == {"CONFIRM_INDEX_TARGET": 1}
    day, s, signal, op = setup(policy)
    mark(op, 24, 70, 75, 65, 71)
    (trade,) = settle(s, [signal]).trades
    assert review_stop(day, trade, s.settings)["timing"] == "spot_first"


def test_block_uncertainty_uses_all_dates_and_is_paired():
    from niftydesk.ict.premium_study import block_estimates

    x = {"goal": {"target": 150000.0}, "curve": [{"net": 1.31}] * 246}
    y = {"goal": {"target": 150000.0}, "curve": [{"net": 1.21}] * 246}
    stat = block_estimates(x, y)
    assert stat["net"] == [322.26] * 2
    assert stat["vs_native"] == [24.60] * 2
    z = {**x, "curve": [{"net": d % 3 * 12.30} for d in range(246)]}
    assert block_estimates(z, z)["vs_native"] == [0, 0]
    assert block_estimates(z, z) == block_estimates(z, z)
    assert block_estimates({**x, "goal": None}, y) is None
    assert block_estimates(z, {**y, "goal": None})["vs_native"] is None


def test_profit_trigger_after_a_partial_sale_and_adverse_remaining_fill():
    _, s, signal, tape = setup(Policy(trail=True, partial=True, lock=True), target=2800)
    # The prior completed mark falls below the target. Only the actual sale
    # into the higher open crosses it. The next gap must not release the lock.
    mark(tape, 20, 100, 114, 97, 112)
    mark(tape, 21, 152, 155, 150, 153)
    mark(tape, 22, 90, 99, 86, 96)
    advance(s, 21, signal)
    assert s.lock["basis"] == "Partial sale" and s.lock["time"] == clock(21)
    assert s.lock["observed_net"] == s.today == s.partial["net"] >= 2800
    assert s.order.qty == 130 and s.pending == "Daily profit target" and s.blocked
    s.step(22)
    (closed,) = s.account.trades
    assert closed["exit_time"] == clock(22) and closed["final_exit"] == 89.95
    assert closed["net"] == s.today == s.account.net < 2800 and s.blocked
    assert not s.order and closed["charges"]["brokerage"] == 60


def test_profit_threshold_uses_net_liquidation_inclusive_of_friction():
    def observed(target):
        _, session, signal, tape = setup(Policy(lock=True), target=target)
        mark(tape, 20, 100, 130, 90, 114)
        mark(tape, 21, 111, 120, 100, 115)
        advance(session, 21, signal)
        return session

    # The high and the gross profit at the close are both above this target.
    probe = observed(1)
    after_costs = probe.lock["observed_net"]
    assert 0 < after_costs < 195 * (114.0 - 100.05) - 1
    assert observed(after_costs).lock["basis"] == "Completed minute"
    assert observed(after_costs + 0.01).lock is None


def test_protected_session_remains_unresolved_if_target_has_no_fill():
    _, s, signal, tape = setup(Policy(lock=True), target=1000)
    mark(tape, 20, 100, 121, 96, 113)
    tape[21, V] = 0
    b = settle(s, [signal])
    (day,) = b.curve
    assert day["incomplete"] and day["net"] is None
    assert day["profit_lock"]["observed_net"] >= 1000
    assert not b.trades and b.unresolved[0]["pending"] == "Daily profit target"


def test_read_only_checker_and_dated_csv_integrity(tmp_path, monkeypatch):
    from scripts import verify_premium as audit

    with application(tmp_path) as c:
        save_days(c.app.state.runtime)
        native = run_study(c, strategy="raid", daily_target=None)
        diagnostics = run_study(c, verified_contracts=False)
        selected = run_study(c)
    with pytest.raises(ValueError, match="full run ID"):
        audit.read_only(tmp_path, "../bad")
    for invalid in (native, diagnostics):
        with pytest.raises(ValueError, match="priced"):
            audit.read_only(tmp_path, invalid["id"])
    book = audit.read_only(tmp_path)
    assert book.id == selected["id"]
    with pytest.raises(ValueError, match="window"):
        audit.verify(book, day="2001-12-31", csv_only=True)
    with pytest.raises(ValueError, match="Choose an account"):
        audit.verify(book, account="raid.no_such_rule", csv_only=True)
    result = audit.verify(book, "raid.partial", TODAY, verbose=False)
    assert result["exported"] == result["sessions"] == result["closed"] == 1
    assert result["waiting"] == result["holding"] == result["partial"] == 1
    assert audit.verify(book, PRIMARY, csv_only=True)["exported"] == 1
    assert audit.verify(book, PRIMARY, TODAY, verbose=False)["profit_lock"] == 1

    original = audit.trades_csv

    def bad_price(*args):
        response = original(*args)
        response.body = response.body.replace(b"09:36", b"09:39")
        return response

    monkeypatch.setattr(audit, "trades_csv", bad_price)
    with pytest.raises(ValueError, match="differs from the saved ledger"):
        audit.check_export(book.select("raid.partial"), TODAY)
    assert audit.read_only(tmp_path).id == selected["id"]


def test_aligned_price_history_is_retrospective_and_read_only(tmp_path):
    with application(tmp_path) as c:
        rt = c.app.state.runtime
        save_days(rt)
        native = run_study(c, strategy="raid", daily_target=None)
        uri = "/api/ict/premium-path"
        params = {"run_id": native["id"], "account": "raid", "day": TODAY, "entry": "09:35"}
        assert c.get(uri, params=params).status_code == 400
        diag = run_study(c, verified_contracts=False)
        assert c.get(uri, params={**params, "run_id": diag["id"]}).status_code == 400
        premium = run_study(c)
        params["run_id"] = premium["id"]
        # The active account is the primary, never accept a stale view.
        assert c.get(uri, params=params).status_code == 400
        c.post("/api/select", json={"id": premium["id"], "account": "raid"}).raise_for_status()
        assert c.get(uri, params={**params, "entry": "09:40"}).status_code == 400
        assert c.get(uri, params={**params, "day": "2024-04-12"}).status_code == 400
        p = c.get(uri, params=params).raise_for_status().json()
        assert p["contract"] == PE and p["entry"] == p["exit"] == "09:35"
        assert p["later"] == premium["accounts"]["raid"]["stop_review"]["rows"][0]["later_time"]
        assert p["rows"][0]["time"] == "09:34" and p["rows"][0]["stop"] is None
        assert p["rows"][1]["option"] == [100, 105, 72, 103]
        assert p["rows"][1]["stop"] == 80
        assert p["rows"][-1]["open_only"] and p["rows"][-1]["time"] == p["later"]
        assert all(row["stop"] is None for row in p["rows"][2:])
        assert c.get("/api/report").json() == {**premium, "selected_account": "raid"}
        c.post("/api/select", json={"id": premium["id"], "account": "raid.partial"}).raise_for_status()
        params.update(account="raid.partial", entry="09:36")
        p = c.get(uri, params=params).raise_for_status().json()
        assert p["later"] is None and p["rows"][-1]["time"] == p["exit"]
        assert p["rows"][2]["stop"] == 80 and p["rows"][3]["stop"] == 109.95
        # Integrity checks apply even to retrospective figures.
        frozen = rt.ict.current().folder / "sessions" / f"{TODAY}.parquet"
        frozen.write_bytes(b"invalid")
        assert c.get(uri, params=params).status_code == 400
        assert (
            c.get(
                "/api/ict/trace", params={k: v for k, v in params.items() if k != "entry"}
            ).status_code
            == 200
        )
