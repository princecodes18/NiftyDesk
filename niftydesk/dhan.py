"""Narrow DhanHQ v2 market data client, no order or account-changing methods."""

from __future__ import annotations

import csv
import io
import os
import re
import time
from datetime import date, datetime, timedelta
from math import isfinite

import httpx
import numpy as np

from .domain import IST, MINUTES, Contract, Day, blank, minute_of
from .market import validate_bar

BASE = "https://api.dhan.co/v2/"
DATA_ENDPOINTS = frozenset(("charts/intraday", "charts/rollingoption"))
MASTER_ENDPOINT = BASE + "instrument/NSE_FNO"


class DataError(Exception):
    """Sanitised errors which are safe for the local dashboard."""


class SessionError(DataError):
    pass


class RateLimit(DataError):
    pass


def credentials() -> tuple[str, str]:
    return os.getenv("DHAN_CLIENT_ID", "").strip(), os.getenv("DHAN_ACCESS_TOKEN", "").strip()


def configured():
    return all(credentials())


def parse_instruments(text: str, iso: str):
    """Dhan uses paise tick sizes in the NSE_FNO detailed instrument master."""
    instruments = []
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        if row["UNDERLYING_SYMBOL"] != "NIFTY" or row["EXCH_ID"] != "NSE":
            continue
        if row["INSTRUMENT"] != "OPTIDX" or row["SM_EXPIRY_DATE"] < iso:
            continue
        contract = Contract(
            row["OPTION_TYPE"],
            row["SM_EXPIRY_DATE"],
            int(float(row["STRIKE_PRICE"])),
            int(float(row["LOT_SIZE"])),
            float(row["TICK_SIZE"]) / 100,
            row["EXPIRY_FLAG"],
            row["SECURITY_ID"],
        )
        instruments.append(contract)
    expiry = min((c.expiry for c in instruments), default=None)
    if {c.kind for c in instruments if c.expiry == expiry} != {"CE", "PE"}:
        raise DataError("The nearest NIFTY option expiry needs both calls and puts.")
    return instruments


def public_instruments(iso: str):
    try:
        response = httpx.get(MASTER_ENDPOINT, timeout=40, follow_redirects=True)
        response.raise_for_status()
        return parse_instruments(response.text, iso)
    except (httpx.HTTPError, KeyError, ValueError):
        raise DataError("Cannot load the current Dhan instrument list.") from None


def following(iso: str) -> str:
    return (date.fromisoformat(iso) + timedelta(days=1)).isoformat()


class Dhan:
    def __init__(self, client=None):
        client_id, token = credentials()
        if not (client_id and token):
            raise SessionError(
                "Set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in the local server environment."
            )
        self._headers = {"access-token": token, "client-id": client_id, "Accept": "application/json"}
        self._client = client or httpx.Client(timeout=35, follow_redirects=False)
        self.next_call = 0.0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._headers.clear()
        self._client.close()

    def _read(self, route, body=None):
        if route not in DATA_ENDPOINTS and route != "profile":
            raise ValueError("Only read-only market data endpoints are available.")
        for attempt in range(4):
            # Dhan data requests share a 5/sec limit. This worker is serial.
            time.sleep(max(0.0, self.next_call - time.monotonic()))
            self.next_call = time.monotonic() + 0.23
            try:
                if route == "profile":
                    res = self._client.get(BASE + route, headers=self._headers)
                else:
                    res = self._client.post(BASE + route, headers=self._headers, json=body)
            except httpx.HTTPError:
                if attempt == 3:
                    raise DataError("Dhan data connection failed. Check connectivity.") from None
                time.sleep(2**attempt)
                continue
            if res.status_code in (401, 403):
                raise SessionError("Dhan rejected access. Check the token and Data API subscription.")
            if res.status_code == 429 or res.status_code >= 500:
                delay = res.headers.get("Retry-After", "")
                if attempt == 3:
                    raise RateLimit(
                        "Dhan is temporarily unavailable or rate-limited. Resume the sync later."
                    )
                time.sleep(max(2**attempt, int(delay) if delay.isdigit() else 0))
                continue
            try:
                data = res.json()
            except ValueError:
                raise DataError("Unreadable response from Dhan.") from None
            if not isinstance(data, dict):
                raise DataError("Unexpected Dhan response.")
            code = str(data.get("errorCode", ""))
            if code in ("DH-904", "805", "RL001"):
                raise RateLimit("Dhan rate limit reached. Resume the sync later.")
            if code in ("DH-901", "DH-902", "DH-903", "806", "807", "808", "809", "810"):
                raise SessionError("Dhan access denied. Check token validity and data entitlements.")
            if res.status_code != 200 or data.get("status") == "failure" or code:
                detail = f" · {code}" if re.fullmatch(r"(?:DH-|RL)?[0-9]{3}", code) else ""
                raise DataError(
                    f"Dhan returned no usable data for {route} (HTTP {res.status_code}{detail})."
                )
            return data
        raise DataError("No Dhan response.")

    def profile(self):
        self._read("profile")
        # Never return profile details to a client or a log.
        return True

    def history(self, contract: Contract, start: str, end: str):
        if (date.fromisoformat(end) - date.fromisoformat(start)).days not in range(90):
            raise ValueError("Dhan history requests must span 1–90 days.")
        return self._read(
            "charts/intraday",
            {
                "securityId": contract.security_id,
                "exchangeSegment": "IDX_I" if contract.kind == "INDEX" else "NSE_FNO",
                "instrument": {"INDEX": "INDEX", "CE": "OPTIDX", "PE": "OPTIDX"}[contract.kind],
                "interval": "1",
                "oi": "false" if contract.kind == "INDEX" else "true",
                "fromDate": start,
                "toDate": following(end),
            },
        )

    def rolling(self, iso, series, kind, offset):
        if kind not in ("CE", "PE") or series not in ("W", "M"):
            raise ValueError("Rolling requests require weekly or monthly calls or puts.")
        name = "ATM" + (f"{offset:+d}" if offset else "")
        response = self._read(
            "charts/rollingoption",
            {
                "exchangeSegment": "NSE_FNO",
                "interval": "1",
                "securityId": "13",
                "instrument": "OPTIDX",
                "expiryFlag": "WEEK" if series == "W" else "MONTH",
                "expiryCode": "1",
                "strike": name,
                "drvOptionType": "CALL" if kind == "CE" else "PUT",
                "requiredData": ["open", "high", "low", "close", "oi", "volume", "strike", "spot"],
                "fromDate": iso,
                "toDate": following(iso),
            },
        )
        data = response.get("data") or {}
        if not isinstance(data, dict) or not isinstance(data.get(kind.lower()) or {}, dict):
            raise DataError("Unexpected rolling option response from Dhan.")
        return data.get(kind.lower()) or {}


def observations(payload: dict, *, derivative: bool, rolling=False):
    """Validate parallel arrays once. Ignore provider placeholders for inactive minutes."""
    times = payload.get("timestamp") or []
    if not times:
        return
    if not isinstance(times, list):
        raise DataError("Invalid Dhan timestamp array.")
    cols = [payload.get(k) for k in ("open", "high", "low", "close", "volume")]
    if not derivative and not cols[4]:
        cols[4] = [0] * len(times)
    cols += [payload.get("open_interest") or payload.get("oi") or [None] * len(times)]
    strikes = payload.get("strike") if rolling else [0] * len(times)
    if any(not isinstance(a, list) or len(a) != len(times) for a in [*cols, strikes]):
        raise DataError("Mismatched Dhan column lengths.")
    for i, timestamp in enumerate(times):
        try:
            dt = datetime.fromtimestamp(int(timestamp), IST)
            minute = minute_of(dt)
            if not 0 <= minute < MINUTES or dt.second:
                continue
            raw = np.asarray([a[i] for a in cols], dtype=float)
            if derivative and (not raw[4] > 0 or not raw[3] > 0):
                continue
            validate_bar(raw, derivative=derivative)
            strike = float(strikes[i])
            if not isfinite(strike) or strike != int(strike):
                raise ValueError
        except (TypeError, ValueError, OverflowError, OSError):
            raise DataError("Dhan returned invalid candle data.") from None
        yield dt.date().isoformat(), minute, int(strike), raw


def insert_bars(day: Day, payload: dict, contract: Contract, *, rolling=False, before=MINUTES):
    """Use each row's actual strike, never a stitched rolling ATM series."""
    count = 0
    for iso, minute, strike, raw in observations(
        payload, derivative=contract.kind != "INDEX", rolling=rolling
    ):
        if iso != day.date or minute >= min(before, day.close):
            continue
        key = f"{contract.expiry}/{contract.kind}/{strike}" if rolling else contract.key
        if key not in day.contracts:
            continue
        if key not in day.bars:
            day.bars[key] = blank()
        existing = day.bars[key][minute]
        if np.isfinite(existing[3]):
            if not np.allclose(existing[:4], raw[:4], atol=1e-5, rtol=0):
                raise DataError(f"Conflicting prices for {day.contracts[key].symbol}.")
            continue
        day.bars[key][minute] = raw
        count += 1
    return count
