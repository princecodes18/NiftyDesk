"""A separate calculation for the exact synthetic V1 study, with no study writes.

This path checks recorded trades against regenerated market tapes. It does not
call the V1 engine, its account, the reference ledger, or its P&L/metrics helpers.
It deliberately shares only NiftyDesk's exchange conventions for tariffs and ticks.
"""

from __future__ import annotations

import gzip
import json
from collections import defaultdict
from datetime import datetime
from math import fsum
from pathlib import Path

from .. import demo
from ..domain import C, Day, H, L, O, Settings, V, minute_of
from ..execution import charges, fill_price
from .config import FREEZE_HASH, V1, config_hash, default_settings
from .inputs import open_source


def _check(ok: bool, field: str) -> None:
    if not ok:
        raise ValueError(f"Audit mismatch in {field}.")


def _amount(actual, wanted, field: str) -> None:
    if wanted is None:
        _check(actual is None, field)
    else:
        _check(actual is not None and abs(actual - wanted) < 0.00501, field)


def _period(part: dict, rows: list[dict], opening: float) -> None:
    m = part["metrics"]
    _check(part["status"] == "complete" and m is not None, "period completeness")
    _amount(part["opening"], opening, "period opening")
    _check(part["fills"] == m["trades"] == part["closed"] == len(rows), "fill counts")
    _check(part["signals"] == len(rows) + sum(part["rejected"].values()), "signal reconciliation")
    for direction in ("CE", "PE"):
        _check(sum(t["kind"] == direction for t in rows) == part[direction], direction)
    for field in ("gross", "net", "fees", "slippage"):
        _amount(m[field], fsum(t[field] for t in rows), field)
    wins = sum(t["net"] > 0 for t in rows)
    loss = -fsum(min(0, t["net"]) for t in rows)
    profit = fsum(max(0, t["net"]) for t in rows)
    _amount(m["profit_factor"], profit / loss if loss else None, "profit factor")
    _amount(m["expectancy"], (profit - loss) / len(rows) if rows else None, "expectancy")
    _check(m["wins"] == wins, "wins")
    if rows:
        _check(abs(100 * wins / len(rows) - m["win_pct"]) <= 0.050001, "win rate")
    else:
        _check(m["win_pct"] is None, "undefined win rate")
    balance = peak = opening
    dd = dd_pct = 0.0
    for t in rows:
        balance += t["net"]
        peak = max(peak, balance)
        dd = max(dd, peak - balance)
        dd_pct = max(dd_pct, 100 * (peak - balance) / peak)
    _amount(m["equity"], balance, "closing equity")
    _amount(m["drawdown_inr"], dd, "INR drawdown")
    _amount(m["drawdown"], dd_pct, "percent drawdown")


def _path(day: Day, t: dict, cfg: Settings, side: int, first: int, native: bool):
    bars = day.bars[t["contract"]]
    for m in range(first, day.cutoff(cfg) + 1):
        op = bars[m, O]
        _check(bars[m, V] > 0, "held volume")
        if m == day.cutoff(cfg):
            return m, op, "Session close"
        if m > first:
            if native:
                levels = t["index_levels"]
                b = day.index[m - 1]
                if side * (b[L if side > 0 else H] - levels["protection"]) < 0:
                    return m, op, "Index invalidation"
                if side * (b[H if side > 0 else L] - levels["target"]) >= 0:
                    return m, op, "Index target"
            elif m % 15 == 0 and side * (day.index[m - 1, C] - day.index[m - 15, O]) < 0:
                return m, op, "Trend reversal"
        if op < t["stop"]:
            return m, op, "Gap stop"
        if bars[m, L] <= t["stop"]:
            return m, t["stop"], "Stop loss"
    raise ValueError("No exit for a demo holding.")


def _check_day(
    day: Day, arm: str, rows: list[dict], slip: int, cfg: Settings, opening: float, signals: dict
) -> None:
    base = arm.split(".")[0]
    ict = base in V1.series
    opts, strikes = day.listed(cfg)
    through = -1
    net = 0.0
    for t in rows:
        m = minute_of(t["entry_time"])
        _check(through < m < day.cutoff(cfg) - V1.entry_buffer, "overlap or late entry")
        c = day.contracts[t["contract"]]
        _check(t["kind"] == c.kind and t["side"] == "Long" and c.expiry == t["expiry"], "identity")
        _check(c == opts[c.kind, c.strike] and t["qty"] == t["lot"] == c.lot, "front lot")
        side = 1 if c.kind == "CE" else -1
        spot = day.index[m - 1, C]
        if ict or base == "momentum":
            atm = min(strikes, key=lambda strike: (abs(spot - strike), strike))
            _check(c.strike == atm and t["bucket"] == "ATM", "ATM")
        if ict:
            event = signals[(base, day.date, m)]
            _check(event["direction"] == side and t["predicted"] is None, "signal direction")
            levels = event["index_levels"]
            _check(t["index_levels"] == levels and levels["spot"] == spot, "index input")
            _check(
                side * (levels["target"] - spot) > 0 and side * (spot - levels["protection"]) >= 0,
                "entry relative to target and protection",
            )
        tape = day.bars[c.key]
        _check(tape[m - 1, V] > 0 and tape[m - 1, C] > 0, "prior premium")
        entry = fill_price(tape[m, O], 1, c.tick, slip)
        stop = fill_price(entry * (1 - cfg.option_stop_pct / 100), -1, c.tick)
        _amount(t["entry"], entry, "buy")
        _amount(t["stop"], stop, "stop")
        buy = entry * c.lot
        protected = fill_price(stop, -1, c.tick, slip) * c.lot
        fees = sum(charges(day.date, c.kind, buy, protected, cfg.brokerage).values())
        risk = round(buy - protected + fees, 2)
        _amount(t["risk"], risk, "stop budget")
        _amount(t["required"], buy + fees, "premium plus charges")
        _check(
            risk <= min(cfg.per_trade, cfg.daily_loss + min(0, net)) and t["required"] <= opening + net,
            "risk or cash",
        )
        through, raw, why = _path(day, t, cfg, side, m, ict and ".common" not in arm)
        _check(through == minute_of(t["exit_time"]) and why == t["reason"], "exit order")
        sale = fill_price(raw, -1, c.tick, slip)
        _amount(t["exit"], sale, "sale")
        _amount(t["slippage"], (abs(entry - tape[m, O]) + abs(sale - raw)) * c.lot, "slippage")
        cost = charges(day.date, c.kind, buy, sale * c.lot, cfg.brokerage)
        _check(cost == t["charges"], "charge components")
        _amount(t["fees"], sum(cost.values()), "fees")
        _amount(t["gross"], (sale - entry) * c.lot, "trade gross")
        _amount(t["net"], t["gross"] - t["fees"], "trade net")
        net = round(net + t["net"], 2)
        if ict:
            _amount(t["balance"], opening + net, "journal balance")


def _baseline(books: dict, path: Path) -> None:
    with gzip.open(path, "rt", encoding="utf8") as f:
        original = json.load(f)["accounts"]["Options"]
    for field in ("trades", "curve"):
        _check(books["ranked"][field] == original[field], "bundled ranked " + field)
    for arm, field in (("ranked", "metrics"), ("momentum", "momentum"), ("ranked.2x", "stress")):
        for k, v in original[field].items():
            if k not in ("unresolved", "rejected"):
                _check(books[arm]["all"]["metrics"][k] == v, "bundled " + field + " " + k)


def audit(folder: Path) -> dict:
    """Check the canonical demo comparison. No private file paths come from the report."""
    data = json.loads((folder / "study.json").read_text(encoding="utf8"))
    cfg = default_settings()
    with open_source() as source:
        _check(
            data["source"] == source.name and data["input_hash"] == source.sha256 and data["synthetic"],
            "V1 full demo source",
        )
        dates = [d for d in source.dates if d >= V1.test_start]
    _check(
        data["settings"] == cfg.model_dump() and data["freeze_hash"] == FREEZE_HASH,
        "V1 default settings",
    )
    _check(data["test_dates"] == dates and len(dates) == 261, "chronology")
    _check(data["reconciled_account_sessions"] == len(dates) * 16, "compare --reconcile requirement")
    books = data["accounts"]
    expected = {s + x for s in V1.series for x in ("", ".common", ".2x", ".common.2x")}
    _check(
        set(books) == expected | {"ranked", "ranked.2x", "momentum", "momentum.2x", "cash"}, "arm set"
    )
    signals = {}
    for base in V1.series:
        for e in data["diagnostics"][base]["events"]:
            for ts in e["known_at"].values():
                _check(
                    datetime.fromisoformat(ts) <= datetime.fromisoformat(e["decision"]),
                    "knowledge time",
                )
            if e["kind"] == "signal":
                key = (base, e["date"], e["minute"])
                _check(
                    key not in signals
                    and e["minute"] <= minute_of(datetime.fromisoformat(e["setup_expiry"])),
                    "signal time",
                )
                signals[key] = e
    by_day = defaultdict(list)
    records = 0
    for arm, b in books.items():
        _check(not b["unresolved"] and all(not x["incomplete"] for x in b["curve"]), "open exposure")
        _check([x["date"] for x in b["curve"]] == dates, "account dates")
        slip = 0 if arm == "cash" else 2 if arm.endswith(".2x") else 1
        _check(slip == b["slippage_ticks"], "cost arm")
        if arm in expected:
            name = arm.split(".")[0]
            h = config_hash(
                name, Settings(slippage_ticks=slip), "common" if ".common" in arm else "native"
            )
            _check(
                b["config_hash"] == h and all(t["config_hash"] == h for t in b["trades"]),
                "ICT identity",
            )
            _check(b["all"]["signals"] == sum(key[0] == name for key in signals), "index signal count")
        rows = defaultdict(list)
        for t in b["trades"]:
            _check(
                t["date"] in dates and t["holdout"] == (t["date"] >= V1.holdout_start), "trade dates"
            )
            rows[t["date"]].append(t)
        records += len(b["trades"])
        opening = cfg.capital
        balances = {}
        for row in b["curve"]:
            d = row["date"]
            _check(row["holdout"] == (d >= V1.holdout_start), "holdout flag")
            balances[d] = opening
            daily = fsum(t["net"] for t in rows[d])
            _amount(row["net"], daily, "daily result")
            by_day[d].append((arm, rows[d], slip, opening))
            opening = round(opening + daily, 2)
            _amount(row["equity"], opening, "daily balance")
        _check(set(b["months"]) == {d[:7] for d in dates}, "month set")
        for part in [b["all"], b["pre_holdout"], b["holdout"], *b["months"].values()]:
            chosen = [t for t in b["trades"] if part["start"] <= t["date"] <= part["end"]]
            _period(part, chosen, balances[part["start"]])
    for d, cases in by_day.items():
        day = demo.synthetic_day(d)
        for arm, rows, slip, opening in cases:
            _check_day(day, arm, rows, slip, cfg, opening, signals)
    _baseline(books, Path(__file__).resolve().parents[2] / "demo" / "report.json.gz")
    return {
        "verified": "full synthetic V1 comparison",
        "accounts": len(books),
        "sessions": len(dates),
        "journal_rows_including_variants": records,
        "ranked_matches_bundled_demo": True,
    }
