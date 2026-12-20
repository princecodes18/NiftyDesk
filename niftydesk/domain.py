"""Shared exchange clock, contract identity and risk settings.

Bars are labelled by the *start* of their minute in Asia/Kolkata. A decision
using row i is made at the start of minute i+1. Missing prices stay NaN.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

IST = ZoneInfo("Asia/Kolkata")
OPEN = 9 * 60 + 15
MINUTES = 15 * 60 + 45 - OPEN  # NSE F&O data capacity. Use the effective close for shorter days.
O, H, L, C, V, OI = range(6)
BOOKS = ("Options",)
BUCKETS = ("ATM", "ITM", "OTM")
KINDS = ("INDEX", "CE", "PE")
BacktestMode = Literal["strict", "exploratory"]


def clock(minute: int) -> str:
    h, m = divmod(OPEN + minute, 60)
    return f"{h:02d}:{m:02d}"


def minute_of(value: str | datetime) -> int:
    if isinstance(value, str):
        value = datetime.strptime(value, "%H:%M")
    return value.hour * 60 + value.minute - OPEN


def stamp(day: str, minute: int) -> datetime:
    return datetime.fromisoformat(f"{day}T09:15").replace(tzinfo=IST) + timedelta(minutes=minute)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Settings(Strict):
    capital: float = Field(500000, ge=1000, le=1e9)
    per_trade: float = Field(5000, gt=0, le=1e7)
    daily_loss: float = Field(10000, gt=0, le=1e8)
    option_stop_pct: float = Field(20, gt=0, le=100)
    max_lots: int = Field(1, ge=1, le=10)
    slippage_ticks: int = Field(1, ge=0, le=50)
    min_edge: float = Field(0, ge=0, le=100000)
    strike_steps: int = Field(1, ge=1, le=3)
    include_expiry: bool = True
    cutoff: str = Field("15:20", pattern=r"^\d{2}:\d{2}$")
    brokerage: float = Field(20, ge=0, le=1000)

    @model_validator(mode="after")
    def validate_risk(self):
        if not self.per_trade <= self.daily_loss <= self.capital:
            raise ValueError("Trade risk must be at most daily risk, and daily risk at most capital.")
        if not 30 <= minute_of(self.cutoff) <= 365:
            raise ValueError("Choose an exit cutoff between 09:45 and 15:20 IST.")
        return self


@dataclass(frozen=True, slots=True)
class Contract:
    kind: Literal["INDEX", "CE", "PE"]
    expiry: str = ""
    strike: int = 0
    lot: int = 1
    tick: float = 0.05
    series: str = ""
    security_id: str = ""

    def __post_init__(self):
        if self.kind not in KINDS or self.lot < 1 or self.tick <= 0 or not isfinite(self.tick):
            raise ValueError("Invalid instrument, lot or tick.")
        if self.kind == "INDEX":
            if self.expiry or self.strike:
                raise ValueError("Index rows must not contain expiry or strike.")
            return
        if date.fromisoformat(self.expiry).isoformat() != self.expiry:
            raise ValueError("Use YYYY-MM-DD expiry dates.")
        if self.strike < 1 or self.series not in ("W", "M"):
            raise ValueError("Options require strike and series W or M.")

    @property
    def key(self):
        return "INDEX" if self.kind == "INDEX" else f"{self.expiry}/{self.kind}/{self.strike}"

    @property
    def symbol(self):
        if self.kind == "INDEX":
            return "NIFTY 50"
        expiry = date.fromisoformat(self.expiry).strftime("%d %b %y").upper()
        return f"NIFTY {expiry} {self.strike} {self.kind}"


INDEX = Contract("INDEX", security_id="13")


def blank():
    return np.full((MINUTES, 6), np.nan, dtype=np.float64)


@dataclass(slots=True)
class Day:
    date: str
    contracts: dict[str, Contract] = field(default_factory=dict)
    bars: dict[str, np.ndarray] = field(default_factory=dict)
    close: int = MINUTES
    # Catalog can include listed strikes without candles. This prevents choosing
    # a further strike/expiry merely because a candle is missing.
    notes: list[str] = field(default_factory=list)

    def __post_init__(self):
        if date.fromisoformat(self.date).isoformat() != self.date or not 6 <= self.close <= MINUTES:
            raise ValueError("Invalid session date or close.")
        self.contracts.setdefault("INDEX", INDEX)
        self.bars.setdefault("INDEX", blank())

    def add(self, contract: Contract, data: np.ndarray | None = None):
        if contract.expiry and contract.expiry < self.date:
            raise ValueError("Expired contract in trading session.")
        current = self.contracts.get(contract.key)
        if current is not None and current != contract:
            raise ValueError(f"Conflicting metadata for {contract.symbol}.")
        self.contracts[contract.key] = contract
        if data is not None:
            if data.shape != (MINUTES, 6):
                raise ValueError("Expected one row per possible session minute.")
            self.bars[contract.key] = data

    @property
    def index(self):
        return self.bars["INDEX"]

    def cutoff(self, settings: Settings):
        return min(self.close - 5, minute_of(settings.cutoff))

    def coverage(self, cutoff: int):
        """Count distinct priced minutes and the longest coverage of one instrument.

        Availability is not liquidity. Two adjacent rolling strikes cannot jointly
        prove that one of them could be held. Exclude zero-volume derivatives.
        """
        union = {kind: np.zeros(cutoff + 1, dtype=bool) for kind in KINDS}
        longest = dict.fromkeys(KINDS, 0)
        # A later expiry can still have prices after a reference correction or
        # a multi-expiry CSV import. It cannot fill gaps in the front contract.
        options, _ = self.listed(Settings())
        eligible = {"INDEX", *(option.key for option in options.values())}
        for key, tape in self.bars.items():
            if key not in eligible:
                continue
            kind = self.contracts[key].kind
            priced = np.isfinite(tape[: cutoff + 1, C])
            if kind != "INDEX":
                priced &= tape[: cutoff + 1, V] > 0
            union[kind] |= priced
            longest[kind] = max(longest[kind], int(priced.sum()))
        return {k: int(v.sum()) for k, v in union.items()}, longest

    def listed(self, settings: Settings):
        chain = [x for x in self.contracts.values() if x.kind in ("CE", "PE")]
        expiry = min((x.expiry for x in chain), default="")
        # Skipping expiry day never switches a trade to a farther series.
        if not settings.include_expiry and expiry == self.date:
            return {}, []
        options = {(x.kind, x.strike): x for x in chain if x.expiry == expiry}
        return options, sorted({strike for _, strike in options})


@dataclass(frozen=True, slots=True)
class Quote:
    bid: float
    ask: float
    bid_size: int
    ask_size: int
    timestamp: float

    def valid(self, now: float, side: int, quantity: int) -> bool:
        return (
            0 < self.bid <= self.ask
            and isfinite(self.ask)
            and -1.0 <= now - self.timestamp <= 5.0
            and (self.ask_size if side > 0 else self.bid_size) >= quantity
        )

    def price(self, side: int) -> float:
        return self.ask if side > 0 else self.bid
