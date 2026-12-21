"""Return calculations on chronological closed trades with explicit missing outcomes."""

from __future__ import annotations

from collections import Counter
from itertools import accumulate

from ..backtest import Ledger, metrics
from .adapter import Account, valuation


def counts(by_date: dict, dates: list[str]) -> dict:
    total = Counter()
    for d in dates:
        total.update(by_date.get(d, {}))
    return dict(sorted(total.items()))


def totals(rows: list[dict], curve: list[dict], opening: float) -> dict:
    values = metrics(rows, curve, max(0.01, opening))
    high = opening
    worst = 0.0
    for equity in accumulate((row["net"] for row in rows), initial=opening):
        high = max(high, equity)
        worst = max(worst, high - equity)
    values["drawdown_inr"] = round(worst, 2)
    values["slippage_plus_fees"] = round(values["fees"] + values["slippage"], 2)
    values["exits"] = dict(Counter(t["reason"] for t in rows))
    values["charges"] = (
        {k: round(sum(t["charges"][k] for t in rows), 2) for k in rows[0]["charges"]} if rows else {}
    )
    if opening <= 0:
        values.update(
            return_pct=None, drawdown=None, sharpe=None, equity=round(opening + values["net"], 2)
        )
    return values


def account_report(
    book: Account | Ledger,
    signals: dict,
    rejections: dict,
    *,
    capital: float,
    cfg_hash: str,
    slippage: int,
    unavailable: set[str] | None = None,
) -> dict:
    """Group by the actual curve dates. Never call an unresolved subtotal a return."""
    trades = book.trades
    # Arithmetic below is on settled postings only. The outward curve masks
    # incomplete NAVs for both ICT and the original NiftyDesk ledgers.
    curve = [
        ({**x, "net": x["settled_net"], "equity": x["settled_equity"]} if x["net"] is None else x)
        for x in book.curve
    ]
    unavailable = unavailable or set()

    def period(window: list[dict]):
        if not window:
            return None
        dates = [x["date"] for x in window]
        first, last = dates[0], dates[-1]
        starts_at = round(window[0]["equity"] - window[0]["net"], 2)
        closed = [x for x in trades if first <= x["date"] <= last]
        unpriced = [x for x in book.unresolved if first <= x["date"] <= last]
        open_before = any(x["date"] < first for x in book.unresolved)
        split = Counter(t["kind"] for t in closed)
        split.update(x.get("kind") or x["symbol"].split()[-1] for x in unpriced)
        issued = counts(signals, dates)
        reasons = counts(rejections, dates)
        n = sum(issued.values())
        if n != sum(split.values()) + sum(reasons.values()):
            raise ValueError("Signals must reconcile to fills (including unresolved) and rejections.")
        missing = len(unavailable.intersection(dates))
        status = (
            "blocked"
            if open_before
            else "unresolved"
            if unpriced
            else "unavailable"
            if missing == len(dates)
            else "partial_model"
            if missing
            else "complete"
        )
        values = totals(closed, window, starts_at)
        return {
            "start": first,
            "end": last,
            "sessions": len(dates),
            "status": status,
            "opening": None if open_before else starts_at,
            "signals": n,
            "signal_sides": issued,
            "fills": sum(split.values()),
            "CE": split["CE"],
            "PE": split["PE"],
            "closed": len(closed),
            "small_sample": len(closed) < 30,
            "unresolved": len(unpriced),
            "blocked_from_prior": open_before,
            "untrained_sessions": missing,
            "rejected": reasons,
            "metrics": values if status == "complete" else None,
            "settled_only": values if status in ("unresolved", "partial_model") else None,
        }

    if curve and round(curve[0]["equity"] - curve[0]["net"], 2) != round(capital, 2):
        raise ValueError("Unexpected account opening balance.")
    months = {}
    for x in curve:
        months.setdefault(x["date"][:7], []).append(x)
    monthly = {m: period(rows) for m, rows in months.items()}
    complete = [row["metrics"]["net"] for row in monthly.values() if row["metrics"] is not None]
    return {
        "config_hash": cfg_hash,
        "slippage_ticks": slippage,
        "all": period(curve),
        "pre_holdout": period([x for x in curve if not x["holdout"]]),
        "holdout": period([x for x in curve if x["holdout"]]),
        "months": monthly,
        "positive_months": sum(x > 0 for x in complete),
        "negative_months": sum(x < 0 for x in complete),
        "flat_months": sum(x == 0 for x in complete),
        "incomplete_months": len(months) - len(complete),
        "unresolved": book.unresolved,
        "trades": trades,
        "curve": [valuation(x) for x in book.curve],
        "decisions": book.decisions if isinstance(book, Account) else [],
    }
