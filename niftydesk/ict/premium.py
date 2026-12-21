"""Optional, offline execution tests for the unchanged V1 liquidity-raid signal.

The engine still sees only spot. The execution clock consumes exactly one completed
candle and one decision open at a time. Neither replay nor this adapter uses the
post-session stop attribution from premium_study.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from math import isfinite

import numpy as np

from ..domain import C, Day, H, L, O, Settings, clock
from ..execution import Order, charges, close_order, fill_price, pnl
from ..ict_v1.adapter import Account, Session, executable, select
from ..ict_v1.config import V1, config_hash, digest
from ..ict_v1.events import Event

VERSION = "1.0.0"
STRATEGY = "raid_premium"
MAX_LOTS = 6


@dataclass(frozen=True, slots=True)
class Policy:
    confirm: bool = False
    on_close: bool = False
    trail: bool = False
    partial: bool = False
    lock: bool = False
    step_r: float = 0.5
    premium_only: bool = False
    runner: bool = False

    def effective(self, cfg: Settings) -> Settings:
        # The wider backstop is charged to position size BEFORE the order is admitted.
        if self.on_close:
            return cfg.model_copy(update={"option_stop_pct": min(100.0, 1.5 * cfg.option_stop_pct)})
        return cfg

    def describe(self, cfg: Settings, target: float) -> dict:
        effective = self.effective(cfg)
        spec = {
            "version": VERSION,
            "config_hash": config_hash("raid", effective),
            **asdict(self),
            "hard_pct": float(effective.option_stop_pct),
            "close_pct": float(cfg.option_stop_pct) if self.on_close else None,
            "daily_target": float(target) if self.lock else None,
        }
        return {**spec, "policy_hash": digest(spec)}


def structure(row, direction: int, levels: dict) -> str:
    """Closed spot bar, in the V1 priority order."""
    if not np.isfinite(row[:4]).all():
        return "Index feed gap"
    if row[L] < levels["protection"] if direction > 0 else row[H] > levels["protection"]:
        return "Index invalidation"
    if row[H] >= levels["target"] if direction > 0 else row[L] <= levels["target"]:
        return "Index target"
    return ""


@dataclass(frozen=True)
class Waiting:
    signal: Event
    contract: str
    high: float

    def view(self):
        return {
            "signal_time": clock(self.signal.minute),
            "contract": self.contract,
            "return_high": self.high,
            "spot": self.signal.levels["spot"],
            "direction": self.signal.direction,
            "check_at": clock(self.signal.minute + 1),
        }


class PremiumSession(Session):
    """Paired alternatives to a native candle account. No quotes or manual fills."""

    def __init__(
        self,
        day: Day,
        cfg: Settings,
        policy: Policy,
        target: float,
        *,
        account: Account | None = None,
        holdout: bool = False,
    ):
        if cfg.max_lots > MAX_LOTS or not isfinite(target) or target <= 0:
            raise ValueError("Use up to six lots and a positive daily profit target.")
        self.policy = policy
        self.spec = policy.describe(cfg, target)
        super().__init__(day, "raid", policy.effective(cfg), account=account, holdout=holdout)
        # V1 hashes the underlying engine and cost assumptions. Keep a second
        # identity for the premium rule even when the engine hash is identical.
        previous = getattr(self.account, "premium_hash", self.spec["policy_hash"])
        if previous != self.spec["policy_hash"]:
            raise ValueError("An account cannot switch option execution rules.")
        self.account.premium_hash = previous
        self.waiting: Waiting | None = None
        self.initial: Order | None = None
        self.soft: float | None = None
        self.partial: dict | None = None
        self.moves: list[dict] = []
        self.lock: dict | None = None
        self._scale = False

    def _entry_block(self, m, tick):
        if self.lock and not self.account.unresolved:
            return "DAILY_PROFIT_LOCK"
        return super()._entry_block(m, tick)

    def _skip(self, m, signal, reason, **details):
        record = {
            "date": self.date,
            "time": clock(m),
            "minute": m,
            "signal_time": clock(signal.minute),
            "direction": signal.direction,
            "book": "Options",
            "strategy": self.strategy,
            "config_hash": self.run_hash,
            "holdout": self.holdout,
            "trigger": signal.reason,
            "contract": None,
            "balance_before": self.cash,
            **details,
        }
        self._reject(record, reason)
        self.account.decisions.append(record)

    def _enter(self, m, signal, **details):
        # Reuse V1's preflight on the last closed premium, next-open pricing,
        # exact ATM selection at the ORIGINAL signal spot, lot limits and costs.
        super()._entry(m, signal, None)
        record = self.account.decisions[-1]
        record.update(signal_time=clock(signal.minute), **details)
        if not record["filled"]:
            return
        assert self.order
        self.initial = self.order
        self.entry_evidence = details
        self.moves = []
        self.partial = None
        self._scale = False
        self.soft = None
        if self.policy.on_close:
            tick = self.order.contract.tick
            self.soft = fill_price(
                max(tick, self.order.entry * (1 - self.spec["close_pct"] / 100)), -1, tick
            )
            record["close_stop"] = self.soft

    def _entry(self, m, signal, tick):
        if not self.policy.confirm or self._entry_block(m, tick):
            self._enter(m, signal)
            return
        if m + 1 > signal.until or m + 1 >= self.cutoff - V1.entry_buffer:
            self._skip(m, signal, "NO_CONFIRMATION_TIME")
            return
        contract, why = select(self.day, signal, self.settings)
        if not contract:
            self._skip(m, signal, why)
            return
        bars = self.day.bars.get(contract.key)
        if bars is None or not executable(bars[m - 1], H) or not executable(bars[m - 1], C):
            self._skip(m, signal, "NO_PRIOR_PREMIUM", contract=contract.key)
            return
        # Do not inspect any value of candle m, even its opening price.
        self.waiting = Waiting(signal, contract.key, float(bars[m - 1, H]))

    def _confirm(self, m, pending):
        signal = pending.signal
        last = self.day.index[m - 1]
        bar = self.day.bars[pending.contract][m - 1]
        details = {"return_high": pending.high, "check_at": clock(m)}
        why = structure(last, signal.direction, signal.levels)
        if why:
            why = "CONFIRM_" + why.upper().replace(" ", "_")
        elif not executable(bar, C):
            why = "NO_CONFIRMATION_PREMIUM"
        else:
            details.update(confirm_price=float(bar[C]), confirm_spot=float(last[C]))
            if (
                not self.policy.premium_only
                and signal.direction * (last[C] - signal.levels["spot"]) <= 0
            ):
                why = "SPOT_NOT_CONFIRMED"
            elif bar[C] <= pending.high:
                why = "PREMIUM_NOT_CONFIRMED"
        if why:
            self._skip(m, signal, why, contract=pending.contract, **details)
            return
        self._enter(m, signal, **details)
        if self.account.decisions[-1]["contract"] != pending.contract:
            raise ValueError("The confirmed contract changed before execution.")

    def step(self, m, signal=None, tick=None):
        pending = self.waiting
        if pending and (signal is not None or pending.signal.minute + 1 != m):
            # The frozen setup's five-minute cooldown precludes overlapping waits.
            raise ValueError("Unexpected signal during the confirmation interval.")
        super().step(m, signal, tick)
        if pending:
            self.waiting = None
            self._confirm(m, pending)

    def _combined(self, price):
        """Round turnover-based levies once on the trade. One buy plus two sales."""
        first, original, remaining = self.partial, self.initial, self.order
        assert first and original and remaining
        sold = first["exit"] * first["qty"] + price * remaining.qty
        bought = original.entry * original.qty
        # charges() takes brokerage per side and accounts for two executions.
        fees = charges(self.date, original.contract.kind, bought, sold, self.settings.brokerage * 1.5)
        gross = round(sold - bought, 2)
        return gross, fees, round(gross - sum(fees.values()), 2)

    def open_net(self, price: float) -> float:
        """Remaining P&L at an already slipped mark, excluding the posted slice."""
        assert self.order
        if not self.partial:
            return pnl(self.order, price, self.settings)[2]
        return round(self._combined(price)[2] - self.partial["net"], 2)

    def _lock(self, m: int, value: float, reason: str):
        if self.policy.lock and not self.lock and value >= self.spec["daily_target"]:
            self.lock = {
                "date": self.date,
                "time": clock(m),
                "basis": reason,
                "observed_net": value,
                "target": self.spec["daily_target"],
            }
            self.blocked = True

    def _scheduled(self, m):
        reason = super()._scheduled(m)
        order = self.order
        assert order and self.initial
        last = float(self.day.bars[order.contract.key][m - 1, C])
        tick = order.contract.tick
        if self.policy.lock:
            mark = fill_price(last, -1, tick, self.settings.slippage_ticks)
            self._lock(m, round(self.today + self.open_net(mark), 2), "Completed minute")
        # Only the explicit runner comparison may continue beyond the
        # original spot target. It still exits on invalidation and at cutoff.
        if reason and not (self.policy.runner and reason == "Index target"):
            return reason
        if self.lock:
            return "Daily profit target"
        if self.soft is not None and last <= self.soft:
            return "Premium close stop"
        # A newly tightened stop and a slice apply from open m onward, never
        # retroactively to the preceding high/low. No scale-in or stop widening.
        if self.policy.trail or self.policy.partial:
            distance = (self.initial.entry - self.initial.stop) * self.policy.step_r
            if last + 1e-9 >= order.entry + distance:
                if self.policy.trail:
                    new = fill_price(last - distance, -1, tick)
                    if new > order.stop:
                        self.order = replace(order, stop=new)
                        self.moves.append({"time": clock(m), "close": last, "stop": new})
                self._scale = (
                    self.policy.partial and not self.partial and order.qty >= 2 * order.contract.lot
                )
        return ""

    def _liquidate_or_mark(self, m, tick):
        # Hard stops, gaps, daily loss and scheduled full exits take precedence.
        super()._liquidate_or_mark(m, tick)
        if not self._scale or not self.order or self.account.unresolved:
            return
        self._scale = False
        order = self.order
        size = order.contract.lot
        qty = (order.qty // size // 2) * size
        raw = float(self.day.bars[order.contract.key][m, O])
        # A gap that erases the prospective profit cancels the partial sale.
        part = close_order(replace(order, qty=qty), m, raw, "Partial profit", self.settings)
        if part["net"] <= 0:
            return
        self.partial = {
            "time": clock(m),
            "qty": qty,
            "reference": raw,
            "exit": part["exit"],
            "net": part["net"],
            "fees": part["fees"],
            "slippage": part["slippage"],
        }
        self.today = round(self.today + part["net"], 2)
        self.account.net = round(self.account.net + part["net"], 2)
        self.order = replace(order, qty=order.qty - qty)
        self._lock(m, self.today, "Partial sale")
        if self.lock:
            self.pending = "Daily profit target"

    def _mark(self, m, raw, reason=""):
        order = self.order
        assert order and self.initial
        if not reason and raw <= order.stop:
            reason = "Gap stop" if raw < order.stop else "Stop loss"
        if reason in ("Gap stop", "Stop loss") and order.stop > self.initial.stop:
            reason = "Trailing gap stop" if raw < order.stop else "Trailing stop"
        if not self.partial:
            super()._mark(m, raw, reason)
            return
        self._heat = min(self._heat, raw) if self._heat is not None else raw
        price = fill_price(raw, -1, order.contract.tick, self.settings.slippage_ticks)
        if round(self.today + self.open_net(price), 2) <= -self.settings.daily_loss:
            self.blocked = True
            reason = reason or "Daily loss limit"
        if reason:
            self._book(m, raw, reason)

    def _book(self, m, raw, reason):
        original, remaining, first = self.initial, self.order, self.partial
        assert original and remaining and self.signal
        if first:
            price = fill_price(raw, -1, remaining.contract.tick, self.settings.slippage_ticks)
            gross, costs, total = self._combined(price)
            # Keep the V1 booking and evidence fields. Only the as-yet unposted
            # part of total is due at this exit, with exactly one entry fee.
            correction = round(total - first["net"] - pnl(remaining, price, self.settings)[2], 2)
            self.today = round(self.today + correction, 2)
            self.account.net = round(self.account.net + correction, 2)
        super()._book(m, raw, reason)
        trade = self.account.trades[-1]
        trade.update(
            **self.entry_evidence,
            stop=original.stop,
            active_stop=remaining.stop,
            close_stop=self.soft,
            partial=first,
            trail_moves=self.moves,
            final_exit=trade["exit"],
            final_qty=remaining.qty,
        )
        if first:
            trade.update(
                qty=original.qty,
                net=total,
                gross=gross,
                charges=costs,
                fees=round(sum(costs.values()), 2),
                exit=round((first["exit"] * first["qty"] + price * remaining.qty) / original.qty, 6),
                slippage=round(first["slippage"] + trade["slippage"], 2),
            )
        self._lock(m, self.today, "Closed trade")
        self.initial = self.partial = self.soft = None
        self.moves = []
        self._scale = False

    def _missing(self, m, reason):
        super()._missing(m, reason)
        self.account.unresolved[-1].update(
            partial=self.partial,
            trail_moves=self.moves,
            close_stop=self.soft,
            initial_qty=self.initial.qty if self.initial else None,
        )

    def finish(self):
        account = super().finish()
        if self.lock:
            account.curve[-1]["profit_lock"] = self.lock
        return account
