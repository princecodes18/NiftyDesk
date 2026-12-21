"""Read-only, retrospective spot and premium chart data for closed raid trades."""

from math import isfinite

from ..domain import O, V, clock, minute_of
from .premium import STRATEGY
from .study import Study, StudyError


def _bar(row, *, premium=False, opening=False):
    """Do not connect missing observations or use a fill as a candle."""
    if premium and not (isfinite(row[V]) and row[V] > 0):
        return None
    values = [row[O]] * 4 if opening else row[:4]
    if not all(isfinite(v) and v > 0 for v in values):
        return None
    return [float(v) for v in values]


def trade_path(study: Study, iso: str, entry: str) -> dict:
    """Use a single frozen session, with no access to the execution engine.

    Minute ranges are retrospective, including the full range for an intrabar
    stop. On a scheduled or gap exit show only the opening observation. A priced
    spot-only comparison may extend the series with a labelled, separate tail.
    """
    if study.summary["strategy"] != STRATEGY or not study.summary["option_evaluation"]:
        raise StudyError("Select a priced raid premium study.")
    trades = study.trace(iso)["trades"]
    trade = next((t for t in trades if t["entry_time"] == entry), None)
    if trade is None:
        raise StudyError("Choose a closed trade on this date.")
    acct = study.summary["accounts"][study.account]
    stop = next(
        (r for r in acct["stop_review"]["rows"] if r["date"] == iso and r["entry_time"] == entry),
        None,
    )
    later = stop.get("later_time") if stop and stop["timing"] == "premium_first" else None
    day = study.day(iso)
    bars = day.bars.get(trade["contract"])
    if bars is None:
        raise StudyError("The saved session is missing the traded contract.")
    start = minute_of(trade["decision"][11:16]) - 1
    buy, sell = minute_of(entry), minute_of(trade["exit_time"])
    end = minute_of(later) if later else sell
    if not 0 <= start < buy <= sell <= end < min(len(day.index), len(bars)):
        raise StudyError("The saved trade cannot be aligned to its session.")
    levels = trade["index_levels"]
    moves = {row["time"]: row["stop"] for row in trade.get("trail_moves", [])}
    hard = trade["stop"]
    rows = []
    for m in range(start, end + 1):
        now = clock(m)
        hard = moves.get(now, hard)
        opening = m == end and (bool(later) or trade["reason"] not in ("Stop loss", "Trailing stop"))
        rows.append(
            {
                "time": now,
                "spot": _bar(day.index[m], opening=opening),
                "option": _bar(bars[m], opening=opening, premium=True),
                "stop": hard if buy <= m <= sell else None,
                "open_only": opening,
            }
        )
    return {
        "run_id": study.id,
        "account": study.account,
        "date": iso,
        "entry": entry,
        "exit": trade["exit_time"],
        "contract": trade["contract"],
        "protection": levels["protection"],
        "target": levels["target"],
        "later": later,
        "rows": rows,
    }
