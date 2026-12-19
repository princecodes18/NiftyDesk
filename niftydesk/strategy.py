"""Point-in-time setup detection. This module never reads the fill candle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from math import isfinite, log1p

import numpy as np

from .domain import OI, C, Contract, Day, H, L, O, Settings, V, clock

FEATURES = (
    "minute",
    "direction",
    "return_1",
    "return_5",
    "return_15",
    "session_return",
    "range_5",
    "realized_vol_15",
    "break_distance",
    "trend_15",
    "days_to_expiry",
    "monthly",
    "moneyness",
    "premium_or_basis",
    "volume_lots",
    "open_interest_lots",
    "contract_change",
    "price_range",
    "time_value",
)


@dataclass(slots=True)
class Setup:
    minute: int  # entry is permitted at this minute's open
    direction: int
    spot: float
    features: tuple[float, ...]
    message: str


@dataclass(slots=True)
class Candidate:
    setup: Setup
    contract: Contract
    bucket: str
    price: float
    features: tuple[float, ...]

    @property
    def book(self):
        return "Futures" if self.contract.kind == "FUT" else "Options"


def trend_at(index: np.ndarray, minute: int) -> int:
    end = minute // 15 * 15
    if end < 15:
        return 0
    start = index[end - 15, O]
    last = index[end - 1, C]
    if not isfinite(start) or not isfinite(last):
        return 0
    return int(last > start) - int(last < start)


def setup_at(day: Day, minute: int, settings: Settings) -> Setup | None:
    """15-minute trend + the preceding 5-minute range + a fresh 1-minute break."""
    if minute < 15 or minute >= day.cutoff(settings) - 15:
        return None
    data = day.index
    direction = trend_at(data, minute)
    if not direction:
        return None
    range_end = (minute - 1) // 5 * 5
    previous = data[range_end - 5 : range_end]
    current, prior = data[minute - 1, C], data[minute - 2, C]
    # Never include the breakout bar in the range, including at a 5m boundary.
    boundary = previous[:, H].max() if direction > 0 else previous[:, L].min()
    if not ((current - boundary) * direction > 0 >= (prior - boundary) * direction):
        return None
    window = data[minute - 15 : minute]
    if not np.isfinite(window[:, :4]).all() or not isfinite(data[0, O]):
        return None
    trend_end = minute // 15 * 15
    trend = data[trend_end - 15 : trend_end]
    if not np.isfinite(trend[:, :4]).all():
        return None
    features = (
        minute,
        direction,
        *[(current / data[minute - length, O] - 1) * 1e4 for length in (1, 5, 15)],
        (current / data[0, O] - 1) * 1e4,
        (previous[:, H].max() - previous[:, L].min()) / current * 1e4,
        np.std(np.diff(np.log(window[:, C]))) * 1e4,
        abs(current - boundary) / current * 1e4,
        (trend[-1, C] / trend[0, O] - 1) * 1e4,
    )
    verb = "above" if direction == 1 else "below"
    message = (
        f"15m {'up' if direction == 1 else 'down'} · "
        f"1m close {current:,.2f} {verb} 5m {'high' if direction == 1 else 'low'} "
        f"{boundary:,.2f} at {clock(minute)} IST"
    )
    return Setup(minute, direction, float(current), tuple(map(float, features)), message)


def universe(listed, spot: float, direction: int, steps: int = 1):
    """Select listed strikes using known spot. Only a call or a put may be bought."""
    future, opts, strikes = listed
    if future is not None:
        yield future, ""
    if not strikes:
        return
    index = min(range(len(strikes)), key=lambda i: (abs(strikes[i] - spot), strikes[i]))
    # The near NIFTY 50 chain normally has a 50-point grid. A file containing
    # just one far strike must not relabel that contract as ATM. Preserve any
    # finer listed interval, but never skip a hole when walking the grid.
    step = min(50, min((b - a for a, b in pairwise(strikes)), default=50))
    atm = strikes[index]
    if abs(atm - spot) > step / 2:
        return
    kind = "CE" if direction == 1 else "PE"
    for rel in [0] + [k for distance in range(1, steps + 1) for k in (-distance, distance)]:
        strike = atm + rel * direction * step
        if (kind, strike) in opts:
            yield opts[kind, strike], "ATM" if rel == 0 else "ITM" if rel < 0 else "OTM"


def candidates(day: Day, setup: Setup, listed, settings: Settings) -> list[Candidate]:
    result = []
    for contract, bucket in universe(listed, setup.spot, setup.direction, settings.strike_steps):
        bars = day.bars.get(contract.key)
        if bars is None:
            continue
        last = bars[setup.minute - 1]
        if not isfinite(last[C]) or last[C] <= 0 or not last[V] > 0:
            continue
        dte = (date.fromisoformat(contract.expiry) - date.fromisoformat(day.date)).days
        future = contract.kind == "FUT"
        intrinsic = max(0, (setup.spot - contract.strike) * setup.direction)
        features = setup.features + (
            dte,
            int(contract.series == "M"),
            0 if future else (contract.strike / setup.spot - 1) * 1e4 * setup.direction,
            (last[C] / setup.spot - int(future)) * 1e4,
            log1p(last[V] / contract.lot),
            log1p(last[OI] / contract.lot) if isfinite(last[OI]) else np.nan,
            (last[C] / last[O] - 1) * 1e4,
            (last[H] - last[L]) / setup.spot * 1e4,
            0 if future else (last[C] - intrinsic) / setup.spot * 1e4,
        )
        result.append(Candidate(setup, contract, bucket, float(last[C]), tuple(map(float, features))))
    return result
