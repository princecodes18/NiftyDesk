"""Chronological, independent V1 comparisons. All files and reporting are opt-in."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import pairwise

from ..backtest import splits
from ..domain import Day, Settings
from . import __version__
from .adapter import Account, Session
from .bars import Context
from .config import FREEZE_HASH, V1, ExitPolicy, Strategy, config_hash, default_settings
from .engine import Engine
from .events import Event
from .inputs import Source, coverage
from .references import References, doubled
from .replay import Replay, settle
from .results import account_report, counts


@dataclass
class Trial:
    name: str
    strategy: Strategy
    settings: Settings
    exits: ExitPolicy
    book: Account = field(default_factory=Account)
    replay: Account = field(default_factory=Account)
    rejected: dict = field(default_factory=dict)

    def run(
        self, day: Day, prior: list[Day], events: tuple[Event, ...], holdout: bool, reconcile: bool
    ):
        session = Session(
            day, self.strategy, self.settings, exits=self.exits, account=self.book, holdout=holdout
        )
        # Pair every slippage and exit comparison with the identical input decisions.
        arm_events = tuple(replace(e, config_hash=session.run_hash) for e in events)
        before = self.book.rejected.copy()
        settle(session, arm_events)
        self.rejected[day.date] = self.book.rejected - before
        if reconcile:
            replay = Replay(
                day,
                prior,
                self.strategy,
                self.settings,
                exits=self.exits,
                account=self.replay,
                holdout=holdout,
            )
            for _ in range(session.cutoff):
                replay.step()
            actual = replay.finish()
            if replay.engine.events != arm_events or actual != self.book:
                raise ValueError(f"Replay diverged for {self.name} on {day.date}.")

    def report(self, signals: dict) -> dict:
        return account_report(
            self.book,
            signals,
            self.rejected,
            capital=self.settings.capital,
            cfg_hash=config_hash(self.strategy, self.settings, self.exits),
            slippage=self.settings.slippage_ticks,
        )


def _trials(names, settings, compare):
    for name in names:
        for exits in V1.exits if compare else ("native",):
            for multiple in V1.slippage_multipliers if compare else (1,):
                tag = name + (".common" if exits == "common" else "") + (".2x" if multiple == 2 else "")
                yield Trial(tag, name, doubled(settings) if multiple == 2 else settings, exits)


def _protocol(source: Source, price: bool):
    dates = list(source.dates)
    if not dates or dates != sorted(set(dates)):
        raise ValueError("Use unique ordered input dates.")
    if not price:
        return [], False
    return splits(dates, source.start, source.end)


def _diagnostic(events: list[Event], days: list[str], held: set[str]) -> dict:
    signals = {d: Counter() for d in days}
    reject = {d: Counter() for d in days}
    for e in events:
        if e.kind == "signal":
            signals[e.date]["CE" if e.direction == 1 else "PE"] += 1
        elif e.kind == "reject":
            reject[e.date][e.reason] += 1
    return {
        "signals": counts(signals, days),
        "rejections": counts(reject, days),
        "holdout_signals": counts(signals, sorted(held)),
        "holdout_rejections": counts(reject, sorted(held)),
        "by_date": {d: dict(c) for d, c in signals.items() if c},
        "events": [e.record() for e in events],
    }


def evaluate(
    source: Source,
    *,
    strategy: Strategy | None = None,
    settings: Settings | None = None,
    signals_only: bool = False,
    reconcile: bool = False,
) -> dict:
    """Evaluate all frozen comparisons or one native setup. Never read user app state."""
    if strategy is not None and strategy not in V1.series:
        raise ValueError("Unknown ICT strategy.")
    compare = strategy is None
    names = V1.series if compare else (strategy,)
    cfg = (settings or default_settings()).model_copy(deep=True)
    price = source.allow_options and not signals_only and len(source.dates) >= 6
    folds, full = _protocol(source, price)
    details = [
        {
            "train_start": train[0],
            "train_end": train[-1],
            "train_sessions": len(train),
            "test_start": test[0],
            "test_end": test[-1],
            "sessions": len(test),
            "holdout": h,
        }
        for train, test, h in folds
    ]
    held = {d for _, test, h in folds if h for d in test}
    test_dates = [d for _, test, _ in folds for d in test] if price else list(source.dates)
    testing = set(test_dates)
    refs = References(cfg) if price and compare else None
    trials = list(_trials(names, cfg, compare)) if price else []
    history = []
    coverage_rows = []
    output = {name: [] for name in names}
    for iso in source.dates:
        day = source.get(iso)
        if day.date != iso:
            raise ValueError("Input date does not match its session.")
        info = coverage(day, cfg)
        info.update(test=iso in testing, holdout=iso in held)
        # Only prior completeness and information known at the open gate the common calendar.
        # Never remove a day because a future candle or held price goes missing.
        ready = (
            Context.before(history, iso) is not None
            and info["has_open"]
            and day.cutoff(cfg) > V1.entry_buffer + 1
        )
        info["eligible"] = ready
        coverage_rows.append(info)
        if refs is not None:
            refs.collect(day, eligible=iso not in testing or ready)
        if iso in testing:
            for name in names:
                events = Engine(name, cfg).run(day, history)
                if not ready and any(e.kind == "signal" for e in events):
                    raise ValueError("A setup fired without a valid session start.")
                output[name].extend(events)
                for arm in trials:
                    if arm.strategy == name:
                        arm.run(day, history, events, iso in held, reconcile)
        history = (*history[-(V1.prior_sessions - 1) :], day)

    diagnostics = {name: _diagnostic(events, test_dates, held) for name, events in output.items()}
    any_contract = any(c["test"] and (c["priced"]["CE"] or c["priced"]["PE"]) for c in coverage_rows)
    evaluable = price and any_contract and any(c["test"] and c["eligible"] for c in coverage_rows)
    books = {}
    if evaluable:
        books = {a.name: a.report(diagnostics[a.strategy]["by_date"]) for a in trials}
        if refs:
            books.update(refs.run(folds, details))
    if signals_only:
        reason = "SIGNALS_REQUESTED"
    elif not source.allow_options:
        reason = "CONTRACTS_NOT_VERIFIED"
    elif len(source.dates) < 6:
        reason = "FEWER_THAN_SIX_DATES"
    elif not any_contract:
        reason = "NO_PRICED_OPTIONS"
    elif not evaluable:
        reason = "NO_ELIGIBLE_TEST_SESSION"
    else:
        reason = "SYNTHETIC_MECHANICS" if source.synthetic else "USER_ATTESTED_CONTRACTS"
    gaps = [
        (a, b)
        for a, b in pairwise(source.dates)
        if (date.fromisoformat(b) - date.fromisoformat(a)).days > 15
    ]
    return {
        "version": __version__,
        "freeze_hash": FREEZE_HASH,
        "source": source.name,
        "input_hash": source.sha256,
        "synthetic": source.synthetic,
        "status": reason,
        "option_evaluation": evaluable,
        "real_performance_evaluated": bool(evaluable and not source.synthetic),
        "settings": cfg.model_dump(),
        "requested": [source.start, source.end],
        "first": source.dates[0],
        "last": source.dates[-1],
        "sessions": len(coverage_rows),
        "calendar_gaps_over_15_days": gaps,
        "test_dates": test_dates,
        "eligible_sessions": sum(c["eligible"] and c["test"] for c in coverage_rows),
        "full_chronology": full,
        "folds": details,
        "coverage": coverage_rows,
        "diagnostics": diagnostics,
        "accounts": books,
        "reconciled_account_sessions": len(test_dates) * len(trials) if reconcile and evaluable else 0,
    }
