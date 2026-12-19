"""The two paper books. State is plain JSON and all broker operations are data reads."""

from __future__ import annotations

from dataclasses import asdict
from math import isfinite

from .backtest import Models, pick, propose
from .domain import BOOKS, C, Day, H, L, O, Quote, Settings, V, clock
from .execution import Order, close_order, fill_price, pnl, position_view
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
            book: {
                "opening": (balances or {}).get(book, cfg.capital),
                "order": None,
                "net": 0.0,
                "mark": None,
                "pending": "",
                "last_exit": -1,
                "count": 0,
                "blocked": False,
            }
            for book in BOOKS
        },
    }


class Paper:
    def __init__(self, state: dict, day: Day, models: Models):
        self.s = state
        self.day = day
        self.models = models
        self.cfg = Settings(**state["settings"])
        self.listed = day.listed(self.cfg)
        self.live = state["mode"] == "stream"
        self.quotes: dict[str, Quote] = {}
        self.now = 0.0

    def _close(self, book, minute, raw, reason):
        account = self.s["books"][book]
        order = Order.load(account["order"])
        trade = close_order(order, minute, raw, reason, self.cfg, slip=0 if self.live else None)
        account["net"] = round(account["net"] + trade["net"], 2)
        account.update(order=None, mark=None, pending="", last_exit=minute, count=account["count"] + 1)
        if account["net"] <= -self.cfg.daily_loss:
            account["blocked"] = True
        self.s["trades"].append(trade)
        return trade

    def _mark(self, book, raw, minute, reason=""):
        acct = self.s["books"][book]
        if not acct["order"]:
            return
        order = Order.load(acct["order"])
        mark = fill_price(
            raw, -order.side, order.contract.tick, 0 if self.live else self.cfg.slippage_ticks
        )
        acct["mark"] = mark
        mtm = pnl(order, mark, self.cfg)[2]
        exit_reason = acct["pending"] or reason
        if not exit_reason and (raw - order.stop) * order.side <= 0:
            exit_reason = "Gap stop" if (raw - order.stop) * order.side < 0 else "Stop loss"
        if acct["net"] + mtm <= -self.cfg.daily_loss:
            acct["blocked"] = True
            exit_reason = exit_reason or "Daily loss limit"
        if exit_reason:
            self._close(book, minute, raw, exit_reason)

    def quote(self, key: str, quote: Quote, minute: int, now: float):
        self.now = now
        if key in self.quotes and quote.timestamp < self.quotes[key].timestamp:
            return
        self.quotes[key] = quote
        for book, acct in self.s["books"].items():
            if not acct["order"]:
                continue
            order = Order.load(acct["order"])
            if order.contract.key != key or not quote.valid(now, -order.side, order.qty):
                continue
            reason = "Session close" if minute >= self.s["cutoff"] else ""
            self._mark(book, quote.price(-order.side), minute, reason)

    def request_exit(self, book: str, minute: int, reason: str):
        acct = self.s["books"][book]
        if not acct["order"] or acct["pending"] == "Missing price":
            return
        order = Order.load(acct["order"])
        acct["pending"] = acct["pending"] or reason
        if self.live:
            quote = self.quotes.get(order.contract.key)
            if quote and quote.valid(self.now, -order.side, order.qty):
                self._mark(book, quote.price(-order.side), minute)
        else:
            bars = self.day.bars.get(order.contract.key)
            if bars is not None and minute >= 0 and isfinite(bars[minute, C]) and bars[minute, V] > 0:
                self._mark(book, float(bars[minute, C]), minute)

    def flatten(self, now: float):
        self.s["entries_paused"] = True
        self.now = now
        for book in BOOKS:
            self.request_exit(book, self.s["minute"], "Emergency exit")

    def _decide(self, minute: int, can_enter: bool = True):
        if minute <= self.s["last_decision"]:
            return
        self.s["last_decision"] = minute
        trend = trend_at(self.day.index, minute)
        self.s["trend"] = trend
        if self.live:
            for book, acct in self.s["books"].items():
                if acct["order"]:
                    if minute >= self.s["cutoff"]:
                        self.request_exit(book, minute, "Session close")
                    elif trend == -acct["order"]["direction"]:
                        self.request_exit(book, minute, "Trend reversal")
        if not can_enter or minute > self.s["cutoff"] or self.s["entries_paused"]:
            return
        signal = setup_at(self.day, minute, self.cfg)
        if not signal:
            return
        items = candidates(self.day, signal, self.listed, self.cfg)
        scores = self.models.score(items)
        for book, acct in self.s["books"].items():
            if acct["order"] or acct["last_exit"] >= minute:
                continue
            if acct["blocked"]:
                continue
            cash = acct["opening"] + acct["net"]
            ix, why = pick(items, scores, book, self.day.date, self.cfg, cash, acct["net"])
            options = [i for i, c in enumerate(items) if c.book == book]
            best = max(
                options,
                key=lambda i: scores[i] if scores[i] is not None else -float("inf"),
                default=None,
            )
            display = ix if ix is not None else best
            record = {
                "time": clock(minute),
                "direction": signal.direction,
                "book": book,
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
                    side = signal.direction if book == "Futures" else 1
                    if (
                        quote
                        and quote.valid(self.now, side, candidate.contract.lot)
                        and quote.valid(self.now, -side, candidate.contract.lot)
                    ):
                        raw = quote.price(side)
                        limit = min(quote.ask_size, quote.bid_size) // candidate.contract.lot
                    else:
                        raw = None
                else:
                    bar = self.day.bars[key][minute]
                    raw = float(bar[O]) if isfinite(bar[O]) and bar[V] > 0 else None
                if raw is None:
                    record["reason"] = (
                        "Missing or stale quote" if self.live else "No executable next open"
                    )
                else:
                    config = (
                        self.cfg.model_copy(update={"slippage_ticks": 0}) if self.live else self.cfg
                    )
                    order, why = propose(
                        candidate, self.day.date, config, raw, cash, acct["net"], scores[ix], limit
                    )
                    if order is None:
                        record["reason"] = why
                    elif self.live and (quote.price(-order.side) - order.stop) * order.side <= 0:
                        record["reason"] = "Spread exceeds stop distance"
                    else:
                        acct.update(order=asdict(order), mark=order.entry)
                        if self.live:
                            self._mark(book, quote.price(-order.side), minute)
                        record.update(
                            filled=True, reason="Paper fill", entry=order.entry, stop=order.stop
                        )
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
        for book, acct in self.s["books"].items():
            if not acct["order"] or acct["pending"] == "Missing price":
                continue
            order = Order.load(acct["order"])
            bar = self.day.bars[order.contract.key][m]
            if not isfinite(bar[O]) or not bar[V] > 0:
                acct["pending"] = "Missing price"
                acct["blocked"] = True
                self.s["message"] = "An open contract has a price gap. Its account is suspended."
                continue
            reason = "Session close" if m >= cutoff else ""
            if m < cutoff and trend == -order.direction:
                reason = "Trend reversal"
            if not reason and m > 0 and not isfinite(self.day.index[m - 1, C]):
                reason = "Index feed gap"
            self._mark(book, float(bar[O]), m, reason)
        self._decide(m)
        for book, acct in self.s["books"].items():
            if not acct["order"] or acct["pending"] == "Missing price":
                continue
            order = Order.load(acct["order"])
            bar = self.day.bars[order.contract.key][m]
            if not isfinite(bar[C]) or not bar[V] > 0:
                continue
            if (order.side > 0 and bar[L] <= order.stop) or (order.side < 0 and bar[H] >= order.stop):
                self._mark(book, order.stop, m, "Stop loss")
            else:
                self._mark(book, float(bar[C]), m)
        if isfinite(self.day.index[m, C]):
            self.s["spot"].append([m, float(self.day.index[m, C])])
        if m >= cutoff:
            self.s["status"] = (
                "incomplete" if any(b["pending"] for b in self.s["books"].values()) else "finished"
            )

    def view(self):
        return paper_view(self.s)


def paper_view(state):
    cfg = Settings(**state["settings"])
    view = {**state, "time": clock(state["minute"]) if state["minute"] >= 0 else "09:15", "books": {}}
    for name, acct in state["books"].items():
        pos = position_view(Order.load(acct["order"]), acct["mark"], cfg) if acct["order"] else None
        net = round(acct["net"] + ((pos["net"] if pos else 0) or 0), 2)
        view["books"][name] = {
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
