"""Long options paper trading. State is plain JSON and all broker operations are data reads."""

from __future__ import annotations

from dataclasses import asdict
from math import isfinite

from . import legacy
from .backtest import Models, pick, propose
from .domain import C, Day, L, O, Quote, Settings, V, clock
from .execution import Order, close_order, fill_price, gap_record, pnl, position_view
from .strategy import candidates, setup_at, trend_at


def initial(
    day: Day,
    cfg: Settings,
    mode: str,
    source: str,
    run_id: str,
    speed: int = 5,
    balances: dict | None = None,
):
    return {
        "mode": mode,
        "source": source,
        "run_id": run_id,
        "date": day.date,
        "settings": cfg.model_dump(),
        "status": "paused" if mode == "replay" else "connecting",
        "minute": -1,
        "last_decision": -1,
        "speed": speed,
        "entries_paused": False,
        "cutoff": day.cutoff(cfg),
        "message": "",
        "spot": [],
        "signals": [],
        "trades": [],
        "trend": 0,
        "books": {
            "Options": {
                "opening": (balances or {}).get("Options", cfg.capital),
                "order": None,
                "net": 0.0,
                "mark": None,
                "pending": "",
                "last_exit": -1,
                "count": 0,
                "blocked": False,
            }
        },
    }


class Paper:
    def __init__(self, state: dict, day: Day, models: Models):
        self.s = legacy.paper(state)
        self.account = self.s["books"]["Options"]
        self.day = day
        self.models = models
        self.cfg = Settings(**state["settings"])
        self.listed = day.listed(self.cfg)
        self.live = state["mode"] == "stream"
        self.quotes: dict[str, Quote] = {}
        self.now = 0.0

    def _close(self, minute, raw, reason):
        account = self.account
        order = Order.load(account["order"])
        trade = close_order(order, minute, raw, reason, self.cfg, slip=0 if self.live else None)
        account["net"] = round(account["net"] + trade["net"], 2)
        account.update(order=None, mark=None, pending="", last_exit=minute, count=account["count"] + 1)
        if account["net"] <= -self.cfg.daily_loss:
            account["blocked"] = True
        self.s["trades"].append(trade)
        return trade

    def _mark(self, raw, minute, reason=""):
        acct = self.account
        if not acct["order"]:
            return
        order = Order.load(acct["order"])
        mark = fill_price(raw, -1, order.contract.tick, 0 if self.live else self.cfg.slippage_ticks)
        acct["mark"] = mark
        mtm = pnl(order, mark, self.cfg)[2]
        exit_reason = acct["pending"] or reason
        if not exit_reason and raw <= order.stop:
            exit_reason = "Gap stop" if raw < order.stop else "Stop loss"
        if acct["net"] + mtm <= -self.cfg.daily_loss:
            acct["blocked"] = True
            exit_reason = exit_reason or "Daily loss limit"
        if exit_reason:
            self._close(minute, raw, exit_reason)

    def quote(self, key: str, quote: Quote, minute: int, now: float):
        self.now = now
        if key in self.quotes and quote.timestamp < self.quotes[key].timestamp:
            return
        self.quotes[key] = quote
        if not self.account["order"]:
            return
        order = Order.load(self.account["order"])
        if order.contract.key != key or not quote.valid(now, -1, order.qty):
            return
        reason = "Session close" if minute >= self.s["cutoff"] else ""
        self._mark(quote.bid, minute, reason)

    def request_exit(self, minute: int, reason: str):
        acct = self.account
        if not acct["order"] or acct["pending"] == "Missing price":
            return
        order = Order.load(acct["order"])
        acct["pending"] = acct["pending"] or reason
        if self.live:
            quote = self.quotes.get(order.contract.key)
            if quote and quote.valid(self.now, -1, order.qty):
                self._mark(quote.bid, minute)
        else:
            bars = self.day.bars.get(order.contract.key)
            if bars is not None and minute >= 0 and isfinite(bars[minute, C]) and bars[minute, V] > 0:
                self._mark(float(bars[minute, C]), minute)

    def flatten(self, now: float):
        self.s["entries_paused"] = True
        self.now = now
        self.request_exit(self.s["minute"], "Emergency exit")

    def _decide(self, minute: int, can_enter: bool = True):
        if minute <= self.s["last_decision"]:
            return
        self.s["last_decision"] = minute
        trend = trend_at(self.day.index, minute)
        self.s["trend"] = trend
        acct = self.account
        if self.live and acct["order"]:
            if minute >= self.s["cutoff"]:
                self.request_exit(minute, "Session close")
            elif trend == -acct["order"]["direction"]:
                self.request_exit(minute, "Trend reversal")
        if (
            not can_enter
            or minute > self.s["cutoff"]
            or self.s["entries_paused"]
            or acct["order"]
            or acct["last_exit"] >= minute
            or acct["blocked"]
        ):
            return
        signal = setup_at(self.day, minute, self.cfg)
        if not signal:
            return
        items = candidates(self.day, signal, self.listed, self.cfg)
        scores = self.models.score(items)
        cash = acct["opening"] + acct["net"]
        ix, why = pick(items, scores, self.day.date, self.cfg, cash, acct["net"])
        best = max(
            range(len(items)),
            key=lambda i: scores[i] if scores[i] is not None else -float("inf"),
            default=None,
        )
        display = ix if ix is not None else best
        record = {
            "time": clock(minute),
            "direction": signal.direction,
            "book": "Options",
            "symbol": items[display].contract.symbol if display is not None else "NIFTY 50",
            "edge": scores[display] if display is not None else None,
            "signal": signal.message,
            "reason": why,
            "filled": False,
            "entry": None,
            "stop": None,
        }
        if ix is not None:
            candidate = items[ix]
            key = candidate.contract.key
            limit = None
            if self.live:
                quote = self.quotes.get(key)
                if (
                    quote
                    and quote.valid(self.now, 1, candidate.contract.lot)
                    and quote.valid(self.now, -1, candidate.contract.lot)
                ):
                    raw = quote.ask
                    limit = min(quote.ask_size, quote.bid_size) // candidate.contract.lot
                else:
                    raw = None
            else:
                bar = self.day.bars[key][minute]
                raw = float(bar[O]) if isfinite(bar[O]) and bar[V] > 0 else None
            if raw is None:
                record["reason"] = "Missing or stale quote" if self.live else "No executable next open"
            else:
                config = self.cfg.model_copy(update={"slippage_ticks": 0}) if self.live else self.cfg
                order, why = propose(
                    candidate, self.day.date, config, raw, cash, acct["net"], scores[ix], limit
                )
                if order is None:
                    record["reason"] = why
                elif self.live and quote.bid <= order.stop:
                    record["reason"] = "Spread exceeds stop distance"
                else:
                    acct.update(order=asdict(order), mark=order.entry)
                    if self.live:
                        self._mark(quote.bid, minute)
                    record.update(filled=True, reason="Paper fill", entry=order.entry, stop=order.stop)
        self.s["signals"].append(record)

    def live_minute(self, minute, now, can_enter):
        if minute < 0 or minute < self.s["minute"]:
            return
        self.now = now
        self.s["minute"] = minute
        if (
            minute > 0
            and isfinite(self.day.index[minute - 1, C])
            and (not self.s["spot"] or self.s["spot"][-1][0] < minute - 1)
        ):
            self.s["spot"].append([minute - 1, float(self.day.index[minute - 1, C])])
        self._decide(minute, can_enter)

    def step(self):
        """Play one complete minute. Orders at the open only see earlier bars."""
        if self.live or self.s["status"] in ("finished", "incomplete"):
            return
        m = self.s["minute"] + 1
        self.s["minute"] = m
        cutoff = self.s["cutoff"]
        trend = trend_at(self.day.index, m)
        acct = self.account
        if acct["order"] and acct["pending"] != "Missing price":
            order = Order.load(acct["order"])
            bar = self.day.bars[order.contract.key][m]
            if not isfinite(bar[O]) or not bar[V] > 0:
                if self.s.get("backtest_mode") == "exploratory" and self.s.get("use_report"):
                    # Replay has already entered at the real simulated price. Keep the entry
                    # in the audit, end trading for this session and discard any stale mark.
                    reason = "No positive volume" if isfinite(bar[O]) else "Missing candle"
                    self.s.setdefault("excluded", []).append(gap_record(order, m, reason))
                    acct.update(order=None, mark=None, pending="", blocked=True)
                    self.s["message"] = (
                        f"Excluded {order.contract.symbol} at {clock(m)} IST. No tradable candle. "
                        "The rest of the session is locked. The balance includes only closed trades."
                    )
                else:
                    acct.update(pending="Missing price", blocked=True, mark=None)
                    self.s["message"] = (
                        f"No tradable candle for {order.contract.symbol} at {clock(m)} IST. Trading is suspended."
                    )
            else:
                reason = "Session close" if m >= cutoff else ""
                if m < cutoff and trend == -order.direction:
                    reason = "Trend reversal"
                if not reason and m > 0 and not isfinite(self.day.index[m - 1, C]):
                    reason = "Index feed gap"
                self._mark(float(bar[O]), m, reason)
        self._decide(m)
        if acct["order"] and acct["pending"] != "Missing price":
            order = Order.load(acct["order"])
            bar = self.day.bars[order.contract.key][m]
            if isfinite(bar[C]) and bar[V] > 0:
                if bar[L] <= order.stop:
                    self._mark(order.stop, m, "Stop loss")
                else:
                    self._mark(float(bar[C]), m)
        if isfinite(self.day.index[m, C]):
            self.s["spot"].append([m, float(self.day.index[m, C])])
        if m >= cutoff:
            self.s["status"] = "incomplete" if acct["pending"] else "finished"

    def view(self):
        return paper_view(self.s)


def paper_view(state):
    cfg = Settings(**state["settings"])
    view = {**state, "time": clock(state["minute"]) if state["minute"] >= 0 else "09:15", "books": {}}
    acct = state["books"]["Options"]
    pos = position_view(Order.load(acct["order"]), acct["mark"], cfg) if acct["order"] else None
    net = round(acct["net"] + ((pos["net"] if pos else 0) or 0), 2)
    view["books"]["Options"] = {
        "realized": acct["net"],
        "total": net,
        "trades": acct["count"],
        "position": pos,
        "blocked": acct["blocked"],
        "unresolved": bool(acct.get("unresolved")),
        "pending": acct["pending"],
        "opening": acct["opening"],
        "balance": round(acct["opening"] + net, 2),
    }
    return view
