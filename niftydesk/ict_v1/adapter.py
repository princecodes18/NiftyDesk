"""Offline account and fills. No Runtime, trained model, broker client or persistence."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from math import isfinite

import numpy as np

from ..domain import C, Contract, Day, H, L, O, Quote, Settings, V, clock, stamp
from ..execution import Order, close_order, fill_price, pnl, size_order
from ..strategy import trend_at, universe
from .config import V1, ExitPolicy, Strategy, config_hash
from .events import Event


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Simulated feed event. Times use epoch seconds. No network access."""

    now: float
    index_time: float
    quotes: Mapping[str, Quote]
    connected: bool = True
    entries_enabled: bool = True


@dataclass
class Account:
    """One independent Options book. Realized subtotals do not price an open position."""

    trades: list[dict] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)
    curve: list[dict] = field(default_factory=list)
    unresolved: list[dict] = field(default_factory=list)
    rejected: Counter = field(default_factory=Counter)
    net: float = 0.0
    identity: str = ""


def valuation(row: dict) -> dict:
    """A realized subtotal cannot value an unpriced holding."""
    if not row["incomplete"] or row["net"] is None:
        return row
    return {
        **row,
        "settled_equity": row["equity"],
        "settled_net": row["net"],
        "net": None,
        "equity": None,
    }


def select(day: Day, signal: Event, cfg: Settings) -> tuple[Contract | None, str]:
    """Fix the exact ATM contract using only catalogue metadata and the last close."""
    chain = day.listed(cfg)
    if not chain[0]:
        return None, "NO_ELIGIBLE_EXPIRY"
    choice = next(universe(chain, signal.levels["spot"], signal.direction, steps=0), None)
    if choice is None:
        return None, "ATM_UNAVAILABLE"
    return choice[0], ""


def executable(row: np.ndarray, col: int) -> bool:
    return bool(isfinite(row[col]) and row[col] > 0 and isfinite(row[V]) and row[V] > 0)


def reason_code(error: str) -> str:
    return error.upper().replace(" ", "_")


class Session:
    """Advance once per decision open. The completed held bar is processed first."""

    def __init__(
        self,
        day: Day,
        strategy: Strategy,
        settings: Settings,
        *,
        exits: ExitPolicy = "native",
        account: Account | None = None,
        quotes: bool = False,
        holdout: bool = False,
    ):
        self.day = day
        self.date = day.date
        self.strategy = strategy
        self.settings = settings.model_copy(deep=True)
        self.exits = exits
        self.run_hash = config_hash(strategy, self.settings, exits)
        self.account = account if account is not None else Account()
        self.quotes = quotes
        self.holdout = holdout
        identity = self.run_hash + ("/quotes" if quotes else "/candles")
        if self.account.identity and self.account.identity != identity:
            raise ValueError("An account cannot mix configurations or price sources.")
        if self.account.curve and self.account.curve[-1]["date"] >= day.date:
            raise ValueError("Account sessions must increase strictly.")
        self.account.identity = identity
        self.cutoff = day.cutoff(self.settings)
        self.opening = round(self.settings.capital + self.account.net, 2)
        self.today = 0.0
        self.minute = 0
        self.last_exit = -1
        self.order: Order | None = None
        self.signal: Event | None = None
        self.pending = ""
        self.blocked = bool(self.account.unresolved)
        self.finished = False
        self._last_now = -float("inf")
        self._seen: dict[str, float] = {}
        self._heat: float | None = None

    @property
    def cash(self) -> float:
        return round(self.opening + self.today, 2)

    def _reject(self, record: dict, reason: str) -> None:
        self.account.rejected[reason] += 1
        record.update(reason=reason, filled=False)

    def _missing(self, m: int, reason: str) -> None:
        if not self.order or self.account.unresolved:
            return
        self.pending = self.pending or reason
        self.blocked = True
        self.account.unresolved.append(
            {
                "date": self.date,
                "time": clock(self.order.minute),
                "gap_time": clock(m),
                "symbol": self.order.contract.symbol,
                "kind": self.order.contract.kind,
                "contract": self.order.contract.key,
                "pending": self.pending,
                "reason": reason,
                "order": asdict(self.order),
                "net": None,
                "config_hash": self.run_hash,
                "holdout": self.holdout,
            }
        )

    def _book(self, m: int, raw: float, reason: str) -> None:
        order, signal = self.order, self.signal
        assert order is not None and signal is not None
        trade = close_order(order, m, raw, reason, self.settings, slip=0 if self.quotes else None)
        self.today = round(self.today + trade["net"], 2)
        self.account.net = round(self.account.net + trade["net"], 2)
        trade.update(
            strategy=self.strategy,
            version=signal.record()["version"],
            config_hash=self.run_hash,
            holdout=self.holdout,
            exits=self.exits,
            price_source="quote" if self.quotes else "candle",
            entry_reference=order.reference,
            exit_reference=raw,
            evidence=list(signal.evidence),
            index_levels=dict(signal.levels),
            balance=self.cash,
            decision=signal.record()["decision"],
            minutes_held=m - order.minute,
            lowest_observed_premium=self._heat,
            adverse_premium_points=round(max(0.0, order.entry - self._heat), 6)
            if self._heat is not None
            else None,
        )
        self.account.trades.append(trade)
        self.blocked |= self.today <= -self.settings.daily_loss
        self.order = self.signal = None
        self.pending = ""
        self.last_exit = m

    def _mark(self, m: int, raw: float, reason: str = "") -> None:
        assert self.order is not None
        order = self.order
        self._heat = min(self._heat, raw) if self._heat is not None else raw
        mark = fill_price(
            raw, -1, order.contract.tick, 0 if self.quotes else self.settings.slippage_ticks
        )
        net = pnl(order, mark, self.settings)[2]
        if not reason and raw <= order.stop:
            reason = "Gap stop" if raw < order.stop else "Stop loss"
        if round(self.today + net, 2) <= -self.settings.daily_loss:
            self.blocked = True
            reason = reason or "Daily loss limit"
        if reason:
            self._book(m, raw, reason)

    def _held_minute(self, m: int) -> None:
        """OHLC exit model for the already completed minute including the entry minute."""
        assert self.order is not None
        row = self.day.bars[self.order.contract.key][m]
        if not executable(row, C) or not executable(row, L):
            self._missing(m, "MISSING_HELD_BAR")
        elif row[L] <= self.order.stop:
            self._mark(m, self.order.stop, "Stop loss")
        else:
            low = float(row[L])
            self._heat = min(self._heat, low) if self._heat is not None else low
            self._mark(m, float(row[C]))

    def _scheduled(self, m: int) -> str:
        assert self.order is not None and self.signal is not None
        if m >= self.cutoff:
            return "Session close"
        last = self.day.index[m - 1]
        if not np.isfinite(last[:4]).all():
            return "Index feed gap"
        side = self.order.direction
        if self.exits == "common":
            if m % V1.higher_minutes == 0 and trend_at(self.day.index, m) == -side:
                return "Trend reversal"
        else:
            levels = self.signal.levels
            if last[L] < levels["protection"] if side > 0 else last[H] > levels["protection"]:
                return "Index invalidation"
            if last[H] >= levels["target"] if side > 0 else last[L] <= levels["target"]:
                return "Index target"
        return ""

    def _entry_block(self, m: int, tick: Snapshot | None) -> str:
        if self.account.unresolved:
            return "UNRESOLVED_POSITION"
        if self.blocked or self.today <= -self.settings.daily_loss:
            return "DAILY_LOSS_LIMIT"
        if self.order:
            return "POSITION_OPEN"
        if self.last_exit >= m:
            return "EXIT_MINUTE"
        if m >= self.cutoff - V1.entry_buffer:
            return "ENTRY_CUTOFF"
        if self.quotes:
            if not tick or not tick.connected or not tick.entries_enabled:
                return "ENTRIES_PAUSED"
            seconds = tick.now - stamp(self.date, m).timestamp()
            if not 1 <= seconds < V1.entry_quote_seconds + 1:
                return "OUTSIDE_DECISION_WINDOW"
            if not -1 <= tick.now - tick.index_time <= 5:
                return "STALE_INDEX"
        return ""

    def _entry(self, m: int, signal: Event, tick: Snapshot | None) -> None:
        record = {
            "date": self.date,
            "time": clock(m),
            "minute": m,
            "direction": signal.direction,
            "book": "Options",
            "strategy": self.strategy,
            "config_hash": self.run_hash,
            "holdout": self.holdout,
            "trigger": signal.reason,
            "contract": None,
            "filled": False,
            "balance_before": self.cash,
        }
        self.account.decisions.append(record)
        if why := self._entry_block(m, tick):
            self._reject(record, why)
            return
        contract, why = select(self.day, signal, self.settings)
        if not contract:
            self._reject(record, why)
            return
        record.update(
            contract=contract.key,
            lot=contract.lot,
            expiry=contract.expiry,
            strike=contract.strike,
            kind=contract.kind,
        )
        bars = self.day.bars.get(contract.key)
        if bars is None or not executable(bars[m - 1], C):
            self._reject(record, "NO_PRIOR_PREMIUM")
            return

        def size(ref: float, *, limit: int | None = None, slip: int | None = None):
            return size_order(
                contract,
                self.date,
                m,
                signal.direction,
                "ATM",
                ref,
                self.settings,
                cash=self.cash,
                today=self.today,
                lots_limit=limit,
                signal=f"{signal.strategy} · {signal.reason}",
                slip=slip,
            )

        prior = float(bars[m - 1, C])
        record["prior_premium"] = prior
        if (preflight := size(prior))[0] is None:
            self._reject(record, reason_code(preflight[1]))
            return
        # No fill observation was consumed to choose or qualify this contract.
        if self.quotes:
            assert tick is not None
            q = self._quote(tick, contract.key)
            if (
                not q
                or not q.valid(tick.now, 1, contract.lot)
                or not q.valid(tick.now, -1, contract.lot)
            ):
                self._reject(record, "STALE_OR_THIN_QUOTE")
                return
            order, error = size(q.ask, limit=min(q.ask_size, q.bid_size) // contract.lot, slip=0)
            if order and q.bid <= order.stop:
                self._reject(record, "SPREAD_EXCEEDS_STOP")
                return
        else:
            if not executable(bars[m], O):
                self._reject(record, "NO_EXECUTABLE_NEXT_OPEN")
                return
            order, error = size(float(bars[m, O]))
        if not order:
            self._reject(record, reason_code(error))
            return
        self.order = order
        self.signal = signal
        self._heat = None if self.quotes else order.reference
        record.update(
            reason="FILLED",
            filled=True,
            entry=order.entry,
            qty=order.qty,
            stop=order.stop,
            reference=order.reference,
            risk=order.risk,
            required=order.required,
        )
        if self.quotes:
            self._mark(m, q.bid)

    def validate_tick(self, m: int, tick: Snapshot) -> None:
        """Check the event clock without consuming an observation."""
        if not self.quotes:
            raise ValueError("Cannot mix quote and candle fills.")
        ts = stamp(self.date, m).timestamp()
        if not ts <= tick.now < ts + 60 or tick.now < self._last_now:
            raise ValueError("Snapshot clock is outside this simulated minute or out of order.")

    def _quote(self, tick: Snapshot, key: str) -> Quote | None:
        q = tick.quotes.get(key)
        if (
            not tick.connected
            or not q
            or not -1 <= tick.now - q.timestamp <= 5
            or q.timestamp < self._seen.get(key, -float("inf"))
        ):
            return None
        self._seen[key] = q.timestamp
        return q

    def _liquidate_or_mark(self, m: int, tick: Snapshot | None) -> None:
        assert self.order is not None
        key = self.order.contract.key
        if self.quotes:
            if tick and (q := self._quote(tick, key)) and q.valid(tick.now, -1, self.order.qty):
                self._mark(m, q.bid, self.pending)
        else:
            bars = self.day.bars.get(key)
            if bars is None or not executable(bars[m], O):
                self._missing(m, "MISSING_HELD_OPEN")
                return
            self._mark(m, float(bars[m, O]), self.pending)

    def update_quotes(self, tick: Snapshot) -> None:
        """Intraminute bids can stop or flatten a position, never open one."""
        if not self.quotes or self.finished or self.minute < 1:
            raise ValueError("Quote updates require an active simulated minute.")
        self.validate_tick(self.minute, tick)
        self._last_now = tick.now
        if self.order and not self.account.unresolved:
            self._liquidate_or_mark(self.minute, tick)

    def step(self, m: int, signal: Event | None = None, tick: Snapshot | None = None) -> None:
        if self.finished or m != self.minute + 1 or m > self.cutoff:
            raise ValueError("Expected the next decision minute up to cutoff.")
        if signal is not None and (
            signal.kind != "signal"
            or signal.strategy != self.strategy
            or signal.date != self.date
            or signal.minute != m
            or signal.config_hash != self.run_hash
            or signal.until < m
            or signal.direction not in (-1, 1)
            or signal.levels["spot"] != self.day.index[m - 1, C]
        ):
            raise ValueError("Signal does not match this strategy, configuration or decision open.")
        if tick is not None:
            self.validate_tick(m, tick)
            self._last_now = tick.now
        self.minute = m
        if self.order and not self.account.unresolved:
            if not self.quotes:
                self._held_minute(m - 1)
            if self.order and not self.account.unresolved:
                self.pending = self.pending or self._scheduled(m)
                self._liquidate_or_mark(m, tick)
        if signal is not None:
            self._entry(m, signal, tick)

    def finish(self) -> Account:
        if self.finished or self.minute != self.cutoff:
            raise ValueError("Finish exactly once after advancing through cutoff.")
        if self.order and not self.account.unresolved:
            self._missing(self.minute, "NO_EXIT_BID" if self.quotes else "NO_EXIT_PRICE")
        self.finished = True
        self.account.curve.append(
            valuation(
                {
                    "date": self.date,
                    "net": self.today,
                    "equity": self.cash,
                    "holdout": self.holdout,
                    "incomplete": bool(self.account.unresolved),
                    "daily_lock": self.today <= -self.settings.daily_loss,
                }
            )
        )
        return self.account
