"""Chronological event simulation and model evaluation.

Paths are pre-computed for training efficiency. The ranking function sees only
completed-bar features, the quoted decision price, the model and the account.
Outcomes are read only after a contract is selected, including missing fills.
"""

from __future__ import annotations

import itertools
from bisect import bisect_right
from calendar import monthrange
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import isfinite, sqrt
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from .domain import BOOKS, BUCKETS, BacktestMode, C, Day, L, O, Settings, V
from .execution import close_order, gap_record, size_order
from .strategy import FEATURES, Candidate, candidates, setup_at, trend_at

MIN_SAMPLES = 80


@dataclass(slots=True)
class Exit:
    minute: int
    price: float
    reason: str


@dataclass(slots=True)
class PriceGap:
    minute: int
    reason: str = "Missing candle"


@dataclass(slots=True)
class Case:
    day: str
    item: Candidate
    raw: float | None = None
    exit: Exit | PriceGap | None = None
    stress: Exit | PriceGap | None = None
    target: float | None = None
    score: float | None = None


def propose(item, day, settings, reference, cash, today, score=None, lots_limit=None):
    return size_order(
        item.contract,
        day,
        item.setup.minute,
        item.setup.direction,
        item.bucket,
        reference,
        settings,
        cash=cash,
        today=today,
        prediction=score,
        signal=item.setup.message,
        lots_limit=lots_limit,
    )


def _path(order, bars, end: int, timed_exit: str) -> Exit | PriceGap:
    """Scheduled exit is at the next open. Check stops *before* that open only."""
    start = order.minute
    window = bars[start:end]
    triggered = window[:, L] <= order.stop
    missing = ~np.isfinite(window[:, C]) | ~(window[:, V] > 0)
    first = np.flatnonzero(triggered | missing)
    if len(first):
        j = int(first[0])
        if missing[j]:
            return PriceGap(
                start + j, "No positive volume" if isfinite(window[j, C]) else "Missing candle"
            )
        initial = float(window[j, O])
        # Gaps can exceed a planned stop. Do not grant the better stop price.
        gap = initial < order.stop
        return Exit(start + j, initial if gap else order.stop, "Gap stop" if gap else "Stop loss")
    if not isfinite(bars[end, O]) or not bars[end, V] > 0:
        return PriceGap(end, "No positive volume" if isfinite(bars[end, O]) else "Missing candle")
    return Exit(end, float(bars[end, O]), timed_exit)


def build_day(day: Day, settings: Settings):
    listed = day.listed(settings)
    cutoff = day.cutoff(settings)
    turns = [(m, trend_at(day.index, m)) for m in range(15, cutoff, 15)]
    gaps = np.flatnonzero(~np.isfinite(day.index[:cutoff, C]))
    events, signals = [], 0
    for m in range(15, cutoff - 15):
        signal = setup_at(day, m, settings)
        if signal is None:
            continue
        signals += 1
        end = next((t for t, v in turns if t > m and v == -signal.direction), cutoff)
        reason = "Trend reversal" if end < cutoff else "Session close"
        gap = next((int(t) for t in gaps if m <= t < end), None)
        if gap is not None:
            end, reason = min(end, gap + 1), "Index feed gap"
        cases = []
        for item in candidates(day, signal, listed, settings):
            sample = Case(day.date, item)
            cases.append(sample)
            bars = day.bars[item.contract.key]
            if not isfinite(bars[m, O]) or not bars[m, V] > 0:
                continue
            sample.raw = float(bars[m, O])
            # A target is the net P&L of one lot under the exact exit policy.
            order, _ = propose(item, day.date, settings, sample.raw, float("inf"), 0, lots_limit=1)
            if order is None:
                continue
            sample.exit = _path(order, bars, end, reason)
            if isinstance(sample.exit, Exit):
                ex = sample.exit
                sample.target = close_order(order, ex.minute, ex.price, ex.reason, settings)["net"]
            if settings.slippage_ticks:
                stress = settings.model_copy(update={"slippage_ticks": settings.slippage_ticks * 2})
                second, _ = propose(item, day.date, stress, sample.raw, float("inf"), 0, lots_limit=1)
                sample.stress = _path(second, bars, end, reason) if second else None
            else:
                sample.stress = sample.exit
        events.append((m, cases))
    return events, signals


class Models:
    """Learn the net INR result of buying one lot of a call or put."""

    def __init__(self, training: dict[str, np.ndarray]):
        data = training["Options"]
        self.models = {}
        self.sizes = {"Options": len(data)}
        if len(data) >= MIN_SAMPLES:
            self.models["Options"] = HistGradientBoostingRegressor(
                max_iter=55,
                max_leaf_nodes=12,
                max_depth=4,
                learning_rate=0.065,
                min_samples_leaf=28,
                l2_regularization=8,
                early_stopping=False,
                random_state=13,
            ).fit(data[:, :-1], data[:, -1])

    def score(self, items: list[Candidate]) -> list[float | None]:
        model = self.models.get("Options")
        if model is None or not items:
            return [None] * len(items)
        estimates = model.predict([item.features for item in items])
        return [round(float(value), 2) if isfinite(value) else None for value in estimates]

    @classmethod
    def read(cls, path: Path):
        with np.load(path, allow_pickle=False) as archive:
            # Older archives may contain a second matrix. Never load or fit it.
            return cls({"Options": archive["Options"]})


def training_data(events, dates):
    rows = [
        (*sample.item.features, sample.target)
        for day in dates
        for _, cases in events[day]
        for sample in cases
        if sample.target is not None
    ]
    return {"Options": np.asarray(rows, dtype=np.float64).reshape(-1, len(FEATURES) + 1)}


def _months(day: date, n: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + n, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def splits(dates: list[str], start: str, end: str):
    """Expanding training windows. Freeze the last three months in a single fit.

    Avoid mistaking the first and last partial calendar months for full months.
    Allow for weekends and exchange holidays at the edges of an imported period.
    """
    if len(dates) < 6:
        raise ValueError("At least six sessions are required. Import more one-minute data.")
    first = date.fromisoformat(max(dates[0], start))
    stop = date.fromisoformat(min(dates[-1], end)) + timedelta(days=1)
    tolerance = timedelta(days=5)
    if first.day <= 5:
        first = first.replace(day=1)
    next_month = _months(stop.replace(day=1), 1)
    if next_month - stop <= tolerance:
        stop = next_month
    train_end = _months(first, 12).isoformat()
    holdout = _months(stop, -3).isoformat()
    # Large date gaps and very sparse samples do not support a separate holdout.
    full = (
        _months(first, 24) <= stop + tolerance
        and sum(d < train_end for d in dates) >= 180
        and sum(d >= holdout for d in dates) >= 45
        and all(
            (date.fromisoformat(b) - date.fromisoformat(a)).days <= 15
            for a, b in itertools.pairwise(dates)
        )
    )
    groups = defaultdict(list)
    if full:
        boundaries = []
        month = 12
        while (begin := _months(first, month).isoformat()) < holdout:
            if (date.fromisoformat(holdout) - date.fromisoformat(begin)).days > 5:
                boundaries.append(begin)
            month += 1
        boundaries.append(holdout)
        for d in dates:
            if d >= train_end:
                group = boundaries[bisect_right(boundaries, d) - 1]
                groups[group].append(d)
    else:
        # Short samples use walk-forward windows without a separate holdout.
        for d in dates[max(4, len(dates) // 2) :]:
            groups[d[:7]].append(d)
    folds = []
    for key, group in groups.items():
        folds.append(([d for d in dates if d < group[0]], group, full and key == holdout))
    return folds, full


def pick(
    items: list[Candidate],
    scores: list[float | None],
    day: str,
    s: Settings,
    cash: float,
    today: float,
    *,
    bucket: str = "",
    baseline: bool = False,
):
    """Rank decisions using nothing that happens during or after the fill minute."""
    indices = [
        i
        for i, item in enumerate(items)
        if (not bucket or item.bucket == bucket) and (not baseline or item.bucket == "ATM")
    ]
    if not indices:
        return None, "No eligible contract data"
    if not baseline:
        indices = [i for i in indices if scores[i] is not None]
        if not indices:
            return None, "Insufficient model history"
        indices.sort(key=lambda i: -scores[i])
        indices = [i for i in indices if scores[i] > s.min_edge]
        if not indices:
            return None, "Below minimum edge"
    reason = ""
    for i in indices:
        order, reason = propose(items[i], day, s, items[i].price, cash, today, scores[i])
        if order is not None:
            return i, ""
    return None, reason


@dataclass
class Ledger:
    book: str
    settings: Settings
    variant: str = "model"
    bucket: str = ""
    mode: BacktestMode = "strict"
    trades: list[dict] = field(default_factory=list)
    curve: list[dict] = field(default_factory=list)
    rejected: Counter = field(default_factory=Counter)
    unresolved: list[dict] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)
    net: float = 0.0

    def __post_init__(self):
        if self.mode not in ("strict", "exploratory"):
            raise ValueError("Choose strict or exploratory backtesting.")
        if self.book not in BOOKS:
            raise ValueError("Only the options account can be simulated.")

    def session(self, day, events, holdout):
        today, busy_through = 0, -1
        excluded_today = False
        cfg = self.settings
        for minute, cases in events:
            if minute <= busy_through or self.unresolved:
                continue
            if today <= -cfg.daily_loss:
                self.rejected["Daily loss limit"] += 1
                break
            items = [case.item for case in cases]
            scores = [case.score for case in cases]
            ix, why = pick(
                items,
                scores,
                day,
                cfg,
                cfg.capital + self.net,
                today,
                bucket=self.bucket,
                baseline=self.variant == "momentum",
            )
            if ix is None:
                self.rejected[why] += 1
                continue
            case = cases[ix]
            if case.raw is None:
                self.rejected["No executable next open"] += 1
                continue
            prediction = None if self.variant == "momentum" else case.score
            order, why = propose(
                case.item, day, cfg, case.raw, cfg.capital + self.net, today, prediction
            )
            if order is None:
                self.rejected[why] += 1
                continue
            ex = case.stress if self.variant == "stress" else case.exit
            if not isinstance(ex, Exit):
                # The order is already open. Never re-rank the setup or take a second
                # trade after the gap. Only the next session may resume, from closed cash.
                gap = ex if isinstance(ex, PriceGap) else None
                record = gap_record(
                    order, gap.minute if gap else None, gap.reason if gap else "Unresolved exit"
                )
                record["holdout"] = holdout
                if self.mode == "exploratory" and gap is not None:
                    self.excluded.append(record)
                    excluded_today = True
                else:
                    self.unresolved.append(record)
                break
            trade = close_order(order, ex.minute, ex.price, ex.reason, cfg)
            trade["holdout"] = holdout
            self.trades.append(trade)
            today = round(today + trade["net"], 2)
            self.net = round(self.net + trade["net"], 2)
            busy_through = ex.minute
        self.curve.append(
            {
                "date": day,
                "net": today,
                "equity": round(cfg.capital + self.net, 2),
                "holdout": holdout,
                "incomplete": bool(self.unresolved),
                "excluded": excluded_today,
            }
        )

    def summary(self):
        return {
            **metrics(
                self.trades,
                self.curve,
                self.settings.capital,
                unresolved=self.unresolved,
                excluded=self.excluded,
            ),
            "rejected": dict(self.rejected),
        }

    def holdout_summary(self):
        curve = [q for q in self.curve if q["holdout"]]
        if not curve or any(not gap["holdout"] for gap in self.unresolved):
            return None
        starting = self.settings.capital + sum(t["net"] for t in self.trades if not t["holdout"])
        return metrics(
            [t for t in self.trades if t["holdout"]],
            curve,
            max(0.01, starting),
            unresolved=self.unresolved,
            excluded=[gap for gap in self.excluded if gap["holdout"]],
        )


def metrics(trades: list[dict], curve: list[dict], capital: float, *, unresolved=(), excluded=()):
    profits = np.array([t["net"] for t in trades], dtype=float)
    net = float(profits.sum())
    daily = np.array([q["net"] for q in curve], dtype=float)
    denom = np.r_[capital, capital + daily.cumsum()[:-1]] if len(daily) else np.array([])
    returns = np.divide(daily, denom, out=np.zeros_like(daily), where=denom > 0)
    equity = np.r_[capital, capital + profits.cumsum()]
    peak = np.maximum.accumulate(equity)
    dd = float(np.max(100 * (peak - equity) / peak))
    profit = profits[profits > 0].sum()
    loss = -profits[profits < 0].sum()
    return {
        "unresolved": list(unresolved),
        "excluded": list(excluded),
        "net": round(net, 2),
        "equity": round(capital + net, 2),
        "return_pct": round(100 * net / capital, 2),
        "trades": len(trades),
        "wins": int((profits > 0).sum()),
        "win_pct": round(float(100 * (profits > 0).mean()), 1) if len(profits) else None,
        "drawdown": round(dd, 2),
        "sharpe": round(float(sqrt(252) * returns.mean() / returns.std(ddof=1)), 2)
        if not (unresolved or excluded) and len(returns) > 1 and returns.std(ddof=1) > 1e-12
        else None,
        "profit_factor": round(float(profit / loss), 2) if loss > 0 else None,
        "expectancy": round(net / len(trades), 2) if trades else None,
        "fees": round(sum(t["fees"] for t in trades), 2),
        "slippage": round(sum(t["slippage"] for t in trades), 2),
        "gross": round(sum(t["gross"] for t in trades), 2),
    }


def run_research(
    days: Iterable[Day],
    start: str,
    end: str,
    settings: Settings,
    *,
    source: str,
    count: int,
    mode: BacktestMode = "strict",
    output: Path | None = None,
    progress: Callable[[float, str], None] = lambda *_: None,
):
    events = {}
    coverage = []
    signal_count = 0
    for idx, day in enumerate(days):
        if day.date in events or not start <= day.date <= end:
            raise ValueError("Session dates must be unique and within the requested range.")
        if idx % 5 == 0:
            progress(0.7 * idx / max(count, 1), f"Checking {day.date} · {idx + 1} of {count} sessions")
        if day.date < "2024-04-01":
            raise ValueError("Research requires dates from 1 April 2024.")
        session_events, n = build_day(day, settings)
        events[day.date] = session_events
        signal_count += n
        distinct, covered = day.coverage(day.cutoff(settings))
        coverage.append(
            {
                "date": day.date,
                "bars": covered,
                "priced": distinct,
                "has_open": bool(np.isfinite(day.index[0, O])),
                "expected": day.cutoff(settings) + 1,
                "setups": n,
                "notes": day.notes,
            }
        )
    dates = sorted(events)
    if not dates:
        raise ValueError("No sessions available in that range.")
    folds, full = splits(dates, start, end)
    variants = {
        variant: Ledger(
            "Options",
            settings
            if variant != "stress"
            else settings.model_copy(update={"slippage_ticks": settings.slippage_ticks * 2}),
            variant,
            mode=mode,
        )
        for variant in ("model", "momentum", "stress")
    }
    shadows = {k: Ledger("Options", settings, bucket=k, mode=mode) for k in BUCKETS}
    details = []
    if output:
        output.mkdir(exist_ok=True, parents=True)
    for i, (train, test, holdout) in enumerate(folds):
        progress(
            0.7 + 0.27 * i / len(folds),
            f"Training through {train[-1]} · window {i + 1} of {len(folds)}",
        )
        data = training_data(events, train)
        models = Models(data)
        batch = [x for d in test for _, cases in events[d] for x in cases]
        for case, score in zip(batch, models.score([x.item for x in batch])):
            case.score = score
        details.append(
            {
                "train_start": train[0],
                "train_end": train[-1],
                "test_start": test[0],
                "test_end": test[-1],
                "holdout": holdout,
                "samples": models.sizes,
                "sessions": len(test),
            }
        )
        if output and i == len(folds) - 1:
            # The replay model only sees sessions strictly earlier than its replay range.
            np.savez_compressed(output / "replay.npz", **data)
        for d in test:
            for ledger in variants.values():
                ledger.session(d, events[d], holdout)
            for ledger in shadows.values():
                ledger.session(d, events[d], holdout)
    progress(0.98, "Reconciling fills and charges")
    main = variants["model"]
    account = {
        "metrics": main.summary(),
        "curve": main.curve,
        "trades": main.trades,
        "momentum": variants["momentum"].summary(),
        "stress": variants["stress"].summary(),
        "cash": metrics([], [], settings.capital),
        "holdout": main.holdout_summary(),
        "trained": "Options" in models.models,
        "available_days": sum(1 for x in coverage if min(x["bars"]["CE"], x["bars"]["PE"]) > 0),
    }
    # The streaming fit never changes an evaluated holdout.
    if output:
        np.savez_compressed(output / "forward.npz", **training_data(events, dates))
    return {
        "mode": mode,
        "accounts": {"Options": account},
        "shadows": {k: {"metrics": v.summary(), "trades": v.trades} for k, v in shadows.items()},
        "coverage": coverage,
        "folds": details,
        "full": full,
        "source": source,
        "start": start,
        "end": end,
        "sessions": len(dates),
        "signals": signal_count,
        "settings": settings.model_dump(),
        "test_start": details[0]["test_start"],
        "test_end": dates[-1],
        "replay_start": details[-1]["test_start"],
        "features": list(FEATURES),
        "minimum_samples": MIN_SAMPLES,
    }
