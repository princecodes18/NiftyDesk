"""Reference studies use the checkout's real breakout candidates, ranker and ledgers."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from threadpoolctl import threadpool_limits

from ..backtest import Ledger, Models, build_day, training_data
from ..domain import Day, Settings, minute_of
from ..strategy import setup_at
from .config import digest
from .results import account_report


def doubled(cfg: Settings) -> Settings:
    # Match backtest.build_day, including a doubled stress above the UI input limit.
    return cfg.model_copy(update={"slippage_ticks": 2 * cfg.slippage_ticks})


def _session(ledger: Ledger, iso: str, events: list, holdout: bool) -> Counter:
    """Expose skips that Ledger deliberately leaves out of its rejected counter."""
    n, holes, before = len(ledger.trades), len(ledger.unresolved), ledger.rejected.copy()
    ledger.session(iso, events, holdout)
    rejected = ledger.rejected - before
    trades = ledger.trades[n:]
    added = len(ledger.unresolved) - holes
    for trade in trades:
        first = minute_of(trade["entry_time"])
        last = minute_of(trade["exit_time"])
        busy = sum(first < m <= last for m, _ in events)
        if busy:
            rejected["POSITION_OR_EXIT_MINUTE"] += busy
    left = len(events) - len(trades) - added - rejected.total()
    if left < 0:
        raise ValueError("Invalid reference ledger balance.")
    if left:
        if ledger.unresolved:
            rejected["UNRESOLVED_POSITION"] += left
        elif rejected["Daily loss limit"]:
            rejected["DAILY_LOCK_REMAINDER"] += left
        else:
            raise ValueError("Unexpected unclassified reference decisions.")
    return rejected


class References:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.events = {}
        self.signals = {}
        self.untrained = set()

    def collect(self, day: Day, *, eligible: bool = True) -> None:
        events, total = build_day(day, self.cfg) if eligible else ([], 0)
        self.events[day.date] = events
        signals = Counter()
        for m, cases in events:
            # build_day retains empty decision lists when no contract is eligible.
            setup = cases[0].item.setup if cases else setup_at(day, m, self.cfg)
            signals["CE" if setup.direction > 0 else "PE"] += 1
        if signals.total() != total:
            raise ValueError("Breakout count changed during preparation.")
        self.signals[day.date] = signals

    def run(self, folds: list, details: list[dict]) -> dict:
        cfg = self.cfg
        stress = doubled(cfg)
        ledgers = {
            "momentum": Ledger("Options", cfg, "momentum"),
            "momentum.2x": Ledger("Options", stress, "momentum"),
            "ranked": Ledger("Options", cfg),
            "ranked.2x": Ledger("Options", stress, "stress"),
            "cash": Ledger("Options", cfg, "momentum"),
        }
        reasons = {name: {} for name in ledgers}
        with threadpool_limits(limits=1):
            for i, (train, test, holdout) in enumerate(folds):
                models = Models(training_data(self.events, train))
                batch = [x for d in test for _, cases in self.events[d] for x in cases]
                for case, score in zip(batch, models.score([x.item for x in batch]), strict=True):
                    case.score = score
                trained = "Options" in models.models
                if not trained:
                    self.untrained.update(test)
                details[i].update(ranked_train_rows=models.sizes["Options"], trained=trained)
                for d in test:
                    events = self.events[d]
                    # Ledger's "stress" variant performs ranked selection. Preserve the
                    # actual ATM branch and swap only the precomputed stressed path.
                    atm_stress = [
                        (m, [replace(c, exit=c.stress) for c in cases]) for m, cases in events
                    ]
                    for name, ledger in ledgers.items():
                        use = [] if name == "cash" else atm_stress if name == "momentum.2x" else events
                        reasons[name][d] = _session(ledger, d, use, holdout)
        return {
            name: account_report(
                ledger,
                {} if name == "cash" else self.signals,
                reasons[name],
                capital=cfg.capital,
                cfg_hash=digest({"reference": name, "settings": ledger.settings.model_dump()}),
                slippage=0 if name == "cash" else ledger.settings.slippage_ticks,
                unavailable=self.untrained if name.startswith("ranked") else set(),
            )
            for name, ledger in ledgers.items()
        }
