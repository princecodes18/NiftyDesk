"""Fill and risk mathematics shared by research, replay and streaming paper trading."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import ceil, floor, isfinite

from .domain import Contract, Settings, clock


def round_fee(value: float, places: int = 2) -> float:
    """Positive amounts only. Use commercial half-up rounding."""
    scale = 10**places
    return floor(value * scale + 0.500000001) / scale


def charges(day: str, kind: str, buy: float, sell: float, brokerage: float) -> dict[str, float]:
    """Estimated round-trip charges. Buy and sell are INR turnover, including quantity.

    Combine NSE transaction and IPFT contributions. The 2026 reallocation between
    these two levies left their combined rates unchanged. Exits are intraday sales,
    never exercise settlements. Dates before the supported tariff are rejected.
    """
    if day < "2024-04-01":
        raise ValueError("Fee data begins on 1 April 2024.")
    fut = kind == "FUT"
    if day >= "2026-04-01":
        stt = 0.0005 if fut else 0.0015
    elif day >= "2024-10-01":
        stt = 0.0002 if fut else 0.001
    else:
        stt = 0.000125 if fut else 0.000625
    if day >= "2024-10-01":
        exchange = 0.0000183 if fut else 0.0003553
    else:
        exchange = 0.0000198 if fut else 0.0005
    turnover = buy + sell
    brokerage = round_fee(2 * brokerage)
    exch = round_fee(turnover * exchange)
    sebi = round_fee(turnover * 0.000001)
    return {
        "brokerage": brokerage,
        "exchange_ipft": exch,
        "sebi": sebi,
        "gst": round_fee((brokerage + exch + sebi) * 0.18),
        "stt": round_fee(sell * stt, 0),
        "stamp": round_fee(buy * (0.00002 if fut else 0.00003), 0),
    }


def fill_price(raw: float, side: int, tick: float, slip: int = 0) -> float:
    """Round buys up and sales down, then apply adverse slippage in ticks."""
    if not isfinite(raw) or raw <= 0 or side not in (1, -1):
        raise ValueError("A positive executable price and a side are required.")
    ticks = ceil(raw / tick - 1e-7) if side > 0 else floor(raw / tick + 1e-7)
    return round(max(1, ticks + side * slip) * tick, 6)


@dataclass(slots=True)
class Order:
    contract: Contract
    day: str
    minute: int
    direction: int  # direction of the underlying
    bucket: str
    reference: float
    entry: float
    stop: float
    qty: int
    risk: float
    required: float
    prediction: float | None = None
    signal: str = ""

    @property
    def side(self):
        return self.direction if self.contract.kind == "FUT" else 1

    @property
    def book(self):
        return "Futures" if self.contract.kind == "FUT" else "Options"

    @classmethod
    def load(cls, obj: dict):
        return cls(**{**obj, "contract": Contract(**obj["contract"])})


def pnl(order: Order, price: float, settings: Settings):
    gross = round((price - order.entry) * order.qty * order.side, 2)
    buy, sell = (order.entry, price) if order.side == 1 else (price, order.entry)
    cost = charges(
        order.day, order.contract.kind, buy * order.qty, sell * order.qty, settings.brokerage
    )
    return gross, cost, round(gross - sum(cost.values()), 2)


def size_order(
    contract: Contract,
    day: str,
    minute: int,
    direction: int,
    bucket: str,
    reference: float,
    settings: Settings,
    *,
    cash: float,
    today: float,
    lots_limit: int | None = None,
    prediction: float | None = None,
    signal: str = "",
    slip: int | None = None,
):
    """Refuse any order that cannot fund a whole lot and its planned stop.

    Cash is current net liquidation value, today is realized net P&L in this book.
    Day's gains never increase the configured loss allowance.
    """
    if (
        direction not in (-1, 1)
        or contract.kind == "INDEX"
        or (contract.kind in ("CE", "PE") and contract.kind != ("CE" if direction > 0 else "PE"))
    ):
        raise ValueError("Only directional futures and long calls or puts are supported.")
    if contract.expiry < day or (contract.expiry == day and not settings.include_expiry):
        return None, "Ineligible expiry"
    if not (reference > 0 and isfinite(reference)):
        return None, "Missing price"
    budget = min(settings.per_trade, settings.daily_loss + min(0, today))
    if budget <= 0 or cash <= 0:
        return None, "Daily loss limit" if budget <= 0 else "Insufficient cash"
    future = contract.kind == "FUT"
    side = direction if future else 1
    slip = settings.slippage_ticks if slip is None else slip
    entry = fill_price(reference, side, contract.tick, slip)
    pct = settings.future_stop_pct if future else settings.option_stop_pct
    stop = fill_price(max(contract.tick, entry * (1 - side * pct / 100)), -side, contract.tick)
    if (entry - stop) * side <= 0:
        return None, "Price below stop resolution"
    stop_fill = fill_price(stop, -side, contract.tick, slip)
    max_lots = min(settings.max_lots, lots_limit if lots_limit is not None else settings.max_lots)
    reason = "Insufficient liquidity"
    for lots in range(max_lots, 0, -1):
        qty = contract.lot * lots
        order = Order(
            contract,
            day,
            minute,
            direction,
            bucket,
            reference,
            entry,
            stop,
            qty,
            0,
            0,
            prediction,
            signal,
        )
        _, costs, net = pnl(order, stop_fill, settings)
        order.risk = round(-net, 2)
        if order.risk > budget:
            reason = "Trade risk exceeds remaining budget"
            continue
        if future:
            reserve = (
                contract.margin * lots if contract.margin else entry * qty * settings.margin_pct / 100
            )
        else:
            reserve = entry * qty
        order.required = round(reserve + sum(costs.values()), 2)
        if order.required > cash or order.risk > cash:
            reason = "Insufficient margin" if future else "Insufficient premium"
            continue
        return order, ""
    return None, reason


def close_order(
    order: Order,
    minute: int,
    reference: float,
    reason: str,
    settings: Settings,
    *,
    slip: int | None = None,
):
    contract = order.contract
    exit_price = fill_price(
        reference, -order.side, contract.tick, settings.slippage_ticks if slip is None else slip
    )
    gross, costs, net = pnl(order, exit_price, settings)
    slippage = (abs(order.entry - order.reference) + abs(exit_price - reference)) * order.qty
    return {
        "date": order.day,
        "book": order.book,
        "contract": contract.key,
        "symbol": contract.symbol,
        "kind": contract.kind,
        "expiry": contract.expiry,
        "expiry_day": order.day == contract.expiry,
        "series": contract.series,
        "bucket": order.bucket,
        "side": "Long" if order.side > 0 else "Short",
        "entry_time": clock(order.minute),
        "exit_time": clock(minute),
        "entry": order.entry,
        "exit": exit_price,
        "stop": order.stop,
        "qty": order.qty,
        "lot": contract.lot,
        "risk": order.risk,
        "required": order.required,
        "gross": gross,
        "fees": round(sum(costs.values()), 2),
        "charges": costs,
        "slippage": round(slippage, 2),
        "net": net,
        "reason": reason,
        "predicted": order.prediction,
        "signal": order.signal,
    }


def position_view(order: Order, mark: float | None, settings: Settings):
    return {
        **asdict(order),
        "entry_time": clock(order.minute),
        "symbol": order.contract.symbol,
        "mark": mark,
        "net": pnl(order, mark, settings)[2] if mark else None,
        "side": "Long" if order.side > 0 else "Short",
    }
