"""Deterministic, wholly artificial market for offline demonstrations and tests.

Generated from calendar dates and stochastic processes, never from broker data.
The simplified weekday calendar, option prices and spreads are not an NSE archive.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta

import numpy as np
from scipy.special import ndtr

from .domain import MINUTES, Contract, Day

START, END = "2024-12-01", "2026-11-30"


def dates(start: str = START, end: str = END):
    current = date.fromisoformat(max(start, START))
    finish = date.fromisoformat(min(end, END))
    while current <= finish:
        if current.weekday() < 5:
            yield current.isoformat()
        current += timedelta(days=1)


def _expiry(day: date):
    weekday = 3 if day < date(2025, 8, 29) else 1
    weekly = day + timedelta(days=(weekday - day.weekday()) % 7)
    last = day.replace(day=calendar.monthrange(day.year, day.month)[1])
    monthly = last - timedelta(days=(last.weekday() - weekday) % 7)
    if monthly < day:
        return weekly, _expiry(last + timedelta(days=1))[1]
    return weekly, monthly


def _lot(expiry: date):
    return 25 if expiry.year == 2024 else 75 if expiry.year == 2025 else 65


def _candles(levels, spread, tick, rng, lot):
    # levels contains observations at minute boundaries.
    rounded = np.maximum(tick, np.rint(levels / tick) * tick)
    opening, closing = rounded[:-1], rounded[1:]
    shape = opening.shape
    upper = np.ceil(rng.exponential(spread, size=shape) / tick) * tick
    lower = np.ceil(rng.exponential(spread, size=shape) / tick) * tick
    volume = rng.integers(3, 220, size=shape) * lot
    oi = np.maximum(0, 14000 + np.cumsum(rng.integers(-90, 95, size=shape), axis=0)) * lot
    return np.round(
        np.stack(
            (
                opening,
                np.maximum(opening, closing) + upper,
                np.maximum(tick, np.minimum(opening, closing) - lower),
                closing,
                volume,
                oi,
            ),
            axis=-1,
        ),
        3,
    )


def synthetic_day(iso: str) -> Day:
    day = date.fromisoformat(iso)
    rng = np.random.default_rng(day.toordinal() + 89473)
    weekly, monthly = _expiry(day)
    session = Day(iso, close=375)
    n = MINUTES
    start = 24100 + 1250 * np.sin(day.toordinal() / 109) + rng.normal(0, 140)
    vol = rng.uniform(5.2, 10.5)
    regime = rng.choice([-1, 0, 1], size=13, p=[0.3, 0.4, 0.3]).repeat(30)[:n]
    drift = regime * rng.uniform(0, 1.55)
    shape = 0.82 + 1.1 * np.exp(-np.arange(n) / 30) + 0.4 * (np.arange(n) > 320)
    shocks = rng.normal(0, vol, n) * shape
    increments = drift + shocks + np.r_[0.0, shocks[:-1]] * rng.uniform(-0.22, 0.16)
    spot = start + np.r_[0.0, np.cumsum(increments)]
    session.bars["INDEX"] = _candles(spot, 1.8, 0.05, rng, 1)
    # Preserve the random sequence used by saved option replays from v1.
    # Advance past the retired synthetic series without generating any bars.
    rng.normal(size=n + 1)
    rng.exponential(size=(2, n))
    rng.integers(3, 220, size=n)
    rng.integers(-90, 95, size=n)

    # Normal option value using a time-varying one-sigma range. Strikes are
    # fixed at the start of the day. A trade never changes its contract.
    strikes = np.arange(-12, 13) * 50 + round(start / 50) * 50
    legs = np.tile(strikes, 2)
    cp = np.repeat([1, -1], len(strikes))
    time_left = np.maximum(0.00001, (weekly - day).days + (375 - np.arange(n + 1)) / 375)
    sigma = vol * 19.5 * rng.uniform(0.84, 1.12) * np.sqrt(time_left)
    sigma *= np.exp(np.cumsum(rng.normal(0, 0.002, n + 1)))
    distance = (spot[:, None] - legs[None, :]) * cp
    z = distance / sigma[:, None]
    values = distance * ndtr(z) + sigma[:, None] * np.exp(-0.5 * z * z) / np.sqrt(2 * np.pi)
    values = np.maximum(0.05, values + rng.normal(0, 0.18, values.shape))
    prices = _candles(values, 0.65, 0.05, rng, _lot(weekly))
    for i, strike in enumerate(legs):
        contract = Contract(
            "CE" if cp[i] > 0 else "PE",
            weekly.isoformat(),
            int(strike),
            _lot(weekly),
            0.05,
            "M" if weekly == monthly else "W",
        )
        session.add(contract, prices[:, i])
    for bars in session.bars.values():
        bars[session.close :] = np.nan
    return session
