"""Compare predeclared raid executions on a single frozen index signal stream."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from math import isfinite

import numpy as np

from ..domain import C, Day, H, L, O, Settings, clock, minute_of
from ..execution import Order, close_order
from ..ict_v1.adapter import Account, Session, executable
from ..ict_v1.config import digest
from ..ict_v1.events import Event
from ..ict_v1.references import doubled
from ..ict_v1.replay import settle
from ..ict_v1.results import account_report
from .premium import VERSION, Policy, PremiumSession, structure

# Every execution has its own balance. No performance-based selection or averaging.
POLICIES = {
    "raid": Policy(),
    "raid.daily": Policy(lock=True),
    "raid.close": Policy(on_close=True),
    "raid.confirm": Policy(confirm=True),
    "raid.confirm_close": Policy(confirm=True, on_close=True),
    "raid.confirm_lock": Policy(confirm=True, lock=True),
    "raid.trail": Policy(confirm=True, trail=True),
    "raid.trail_lock": Policy(confirm=True, trail=True, lock=True),
    "raid.partial": Policy(confirm=True, trail=True, partial=True),
    "raid.partial_lock": Policy(confirm=True, trail=True, partial=True, lock=True),
    "raid.premium": Policy(confirm=True, premium_only=True, trail=True),
    "raid.premium_lock": Policy(confirm=True, premium_only=True, trail=True, lock=True),
    "raid.runner": Policy(confirm=True, premium_only=True, trail=True, runner=True),
    "raid.runner_lock": Policy(confirm=True, premium_only=True, trail=True, runner=True, lock=True),
}
PRIMARY = "raid.trail_lock"
PAIRS = {
    "raid.daily": "raid",
    "raid.confirm_lock": "raid.confirm",
    "raid.trail_lock": "raid.trail",
    "raid.partial_lock": "raid.partial",
    "raid.premium_lock": "raid.premium",
    "raid.runner_lock": "raid.runner",
}


def protocol(cfg, target):
    if target is None:
        target = cfg.per_trade
    if isinstance(target, bool) or not isfinite(target) or not 0 < target <= 1e9:
        raise ValueError("Choose a positive daily profit target up to ₹1 billion.")
    target = float(target)
    specs = {
        name + suffix: rule.describe(settings, target)
        for name, rule in POLICIES.items()
        for suffix, settings in (("", cfg), (".2x", doubled(cfg)))
    }
    return {
        "version": VERSION,
        "primary": PRIMARY,
        "target": target,
        "goal_pct": 30,
        "policies": specs,
        "policies_hash": digest(specs),
    }


def validate_saved(info):
    spec = info["premium"]
    current = protocol(Settings.model_validate(info["settings"]), spec["target"])
    if spec != current:
        raise ValueError("Incompatible saved option rules.")
    expected = current["policies"] if info["option_evaluation"] else {}
    if set(expected) != set(info["accounts"]):
        raise ValueError("Missing comparison accounts.")
    for name, rule in expected.items():
        a = info["accounts"][name]
        if a["config_hash"] != rule["config_hash"] or a["policy_hash"] != rule["policy_hash"]:
            raise ValueError("Invalid saved option execution profile.")


def event(row):
    """Read exactly the signal the untouched V1 evaluator emitted, including expiry."""
    return Event(
        strategy=row["strategy"],
        config_hash=row["config_hash"],
        date=row["date"],
        minute=row["minute"],
        kind=row["kind"],
        previous=row["from"],
        state=row["state"],
        reason=row["reason"],
        direction=row["direction"],
        evidence=tuple(row["evidence"]),
        until=minute_of(row["setup_expiry"][11:16]),
        levels=row["index_levels"],
        known_at=row["known_at"],
        facts=row["facts"],
    )


@dataclass
class Arm:
    name: str
    cfg: Settings
    target: float
    book: Account = field(default_factory=Account)
    rejected: dict = field(default_factory=dict)

    def run(self, day, signals, held):
        policy = self.name.removesuffix(".2x")
        if policy == "raid":
            session = Session(day, "raid", self.cfg, account=self.book, holdout=held)
        else:
            session = PremiumSession(
                day, self.cfg, POLICIES[policy], self.target, account=self.book, holdout=held
            )
        before = self.book.rejected.copy()
        count = len(self.book.trades)
        settle(session, [replace(s, config_hash=session.run_hash) for s in signals])
        self.rejected[day.date] = self.book.rejected - before
        return self.book.trades[count:]


def review_stop(day: Day, trade: dict, cfg: Settings) -> dict:
    """Isolated, after-the-fact diagnostic. It can never alter orders or balances.

    Keep the original quantity, expiry and strike. The counterfactual ignores
    premium stops and daily limits. An intrabar collision with a spot boundary
    cannot be ordered from this feed, so withhold that comparison.
    """
    key = trade["contract"]
    contract = day.contracts[key]
    side = 1 if contract.kind == "CE" else -1
    levels = trade["index_levels"]
    minute = minute_of(trade["exit_time"])
    index = day.index[minute]
    reason = structure(index, side, levels)
    missing = reason == "Index feed gap"
    row = {
        "date": day.date,
        "contract": key,
        "kind": contract.kind,
        "expiry_day": trade["expiry_day"],
        "entry_time": trade["entry_time"],
        "stop_time": trade["exit_time"],
        "quantity": trade["qty"],
        "entry": trade["entry"],
        "stop": trade["stop"],
        "exit": trade["exit"],
        "actual_net": trade["net"],
        "protection": levels["protection"],
        "target": levels["target"],
        "spot_low": None if missing else float(index[L]),
        "spot_high": None if missing else float(index[H]),
        "timing": "unknown" if missing else "same_minute" if reason else "premium_first",
        "reason": reason,
        "later_time": None,
        "later_price": None,
        "later_net": None,
        "difference": None,
    }
    # A runner can have reached the index target before this later stop.
    for i in range(minute_of(trade["entry_time"]), minute):
        if earlier := structure(day.index[i], side, levels):
            row.update(timing="spot_first", reason=earlier + " earlier")
            return row
    if reason:
        return row
    original = Order(
        contract,
        day.date,
        minute_of(trade["entry_time"]),
        side,
        trade["bucket"],
        trade["entry_reference"],
        trade["entry"],
        trade["stop"],
        trade["qty"],
        trade["risk"],
        trade["required"],
    )
    tape = day.bars[key]
    end = day.cutoff(cfg)
    for m in range(minute, end):
        if not all(executable(tape[m], col) for col in (O, L, C)) or not executable(tape[m + 1], O):
            row["reason"] = "Missing option price"
            break
        reason = "Session close" if m + 1 == end else structure(day.index[m], side, levels)
        if reason == "Index feed gap":
            row["reason"] = reason
            break
        if reason:
            later = close_order(original, m + 1, float(tape[m + 1, O]), reason, cfg)
            row.update(
                reason=reason,
                later_time=clock(m + 1),
                later_price=later["exit"],
                later_net=later["net"],
                difference=round(later["net"] - trade["net"], 2),
            )
            break
    return row


def review_summary(rows):
    early = [r for r in rows if r["timing"] == "premium_first"]
    priced = [r for r in early if r["difference"] is not None]
    return {
        "stops": len(rows),
        "early": len(early),
        "overlap": sum(r["timing"] == "same_minute" for r in rows),
        "unknown": sum(r["timing"] == "unknown" for r in rows),
        "spot_first": sum(r["timing"] == "spot_first" for r in rows),
        "missing_later": len(early) - len(priced),
        "improved": sum(r["difference"] > 0 for r in priced),
        "worse": sum(r["difference"] < 0 for r in priced),
        "recovered": sum(r["later_net"] > 0 for r in priced),
        "rows": rows,
    }


def lock_summary(account, peer, peer_name):
    rows = []
    for locked, free in zip(account["curve"], peer["curve"], strict=True):
        if locked["date"] != free["date"]:
            raise ValueError("Profit lock comparison has a different calendar.")
        if trigger := locked.get("profit_lock"):
            a, b = locked["net"], free["net"]
            rows.append(
                {
                    **trigger,
                    "final_net": a,
                    "unlocked_net": b,
                    "difference": round(a - b, 2) if a is not None and b is not None else None,
                }
            )
    a = account["all"]["metrics"]
    b = peer["all"]["metrics"]
    return {
        "peer": peer_name,
        "triggered": len(rows),
        "shortfall": sum(r["final_net"] is not None and r["final_net"] < r["target"] for r in rows),
        "skipped": account["all"]["rejected"].get("DAILY_PROFIT_LOCK", 0),
        "net_change": round(a["net"] - b["net"], 2) if a and b else None,
        "drawdown_change": round(a["drawdown_inr"] - b["drawdown_inr"], 2) if a and b else None,
        "rows": rows,
    }


def annual_check(report, account):
    """Compare a full, real, priced year with the goal. Never extrapolate."""
    dates = report["test_dates"]
    span = (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days
    metrics = account["all"]["metrics"]
    if (
        not report["real_performance_evaluated"]
        or not report["full_chronology"]
        or not metrics
        or len(dates) < 180
        or not 354 <= span <= 366
        or len(account["months"]) != 12
        or report["eligible_sessions"] != len(dates)
        or any(row["test"] and not row["index_complete"] for row in report["coverage"])
    ):
        return None
    target = round(report["settings"]["capital"] * report["premium"]["goal_pct"] / 100, 2)
    return {
        "target": target,
        "met": metrics["net"] >= target,
        "difference": round(metrics["net"] - target, 2),
    }


def block_estimates(account, reference):
    """Descriptive sensitivity, not a forecast. Keep contiguous days and paired timing.

    Every replicate has the original date count. The last five-day block is
    truncated and blocks may wrap at the end of the sample. Use integer paise.
    """
    if not account["goal"]:
        return None
    n = len(account["curve"])
    size, draws, seed = 5, 10_000, 20261221
    starts = np.random.default_rng(seed).integers(n, size=(draws, (n + size - 1) // size))
    offsets = np.arange(size)

    def net(a):
        return np.asarray([round(d["net"] * 100) for d in a["curve"]], dtype=np.int64)

    def interval(values):
        blocks = values[(np.arange(n)[:, None] + offsets) % n].sum(axis=1)
        totals = blocks[starts].sum(axis=1)
        if n % size:
            totals -= values[(starts[:, -1, None] + offsets[n % size :]) % n].sum(axis=1)
        return [round(float(x) / 100, 2) for x in np.quantile(totals, [0.025, 0.975])]

    sample = net(account)
    return {
        "block_sessions": size,
        "draws": draws,
        "seed": seed,
        "net": interval(sample),
        "vs_native": interval(sample - net(reference)) if reference["goal"] else None,
    }


def augment(report, tape, cfg, target, progress):
    """Add independent executions to a V1 raid report before the journal is indexed."""
    spec = protocol(cfg, target)
    report["premium"] = spec
    if not report["option_evaluation"]:
        return
    diag = report["diagnostics"]["raid"]
    signals = defaultdict(list)
    for row in diag["events"]:
        if row["kind"] == "signal":
            signals[row["date"]].append(event(row))
    native = report["accounts"]["raid"]
    native_days = defaultdict(list)
    for trade in native["trades"]:
        native_days[trade["date"]].append(trade)
    arms = {
        name: Arm(name, doubled(cfg) if name.endswith(".2x") else cfg, spec["target"])
        for name in spec["policies"]
        if name != "raid"
    }
    reviews = defaultdict(list)
    for i, closing in enumerate(native["curve"]):
        iso = closing["date"]
        progress(0.73 + 0.16 * i / len(native["curve"]), f"Testing raid option rules · {iso}")
        day = tape.get(iso)
        trades = {"raid": native_days[iso]}
        for name, arm in arms.items():
            trades[name] = arm.run(day, signals[iso], closing["holdout"])
        # Only inspect completed results. Review initial hard stops, never trails
        # or soft triggers, and never impute a missing candle on the later path.
        for name, results in trades.items():
            for trade in results:
                if trade["reason"] in ("Gap stop", "Stop loss") and not trade.get("partial"):
                    settings = arms[name].cfg if name in arms else cfg
                    reviews[name].append(review_stop(day, trade, settings))
    accounts = report["accounts"]
    for name, arm in arms.items():
        accounts[name] = account_report(
            arm.book,
            diag["by_date"],
            arm.rejected,
            capital=cfg.capital,
            cfg_hash=spec["policies"][name]["config_hash"],
            slippage=arm.cfg.slippage_ticks,
        )
    for name, account in accounts.items():
        trades = account["trades"]
        rule = spec["policies"][name]
        if account["config_hash"] != rule["config_hash"]:
            raise ValueError("Execution does not match the declared profile.")
        account.update(
            policy_hash=rule["policy_hash"],
            stop_review=review_summary(reviews[name]),
            goal=annual_check(report, account),
            scaled=sum(bool(t.get("partial")) for t in trades),
            trailed=sum(bool(t.get("trail_moves")) for t in trades),
            lot_counts=dict(Counter(str(t["qty"] // t["lot"]) for t in trades)),
        )
        base = name.removesuffix(".2x")
        if base in PAIRS:
            peer = PAIRS[base] + (".2x" if name.endswith(".2x") else "")
            account["lock_review"] = lock_summary(account, accounts[peer], peer)
    for name, account in accounts.items():
        peer = "raid.2x" if name.endswith(".2x") else "raid"
        account["sampling"] = block_estimates(account, accounts[peer])
