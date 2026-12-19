"""DhanHQ v2 WebSocket feed: ticker for NIFTY, full best bid/ask for derivatives."""

from __future__ import annotations

import json
import logging
import math
import struct
import time
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from websockets.sync.client import connect

from .dhan import Dhan, SessionError, credentials, insert_bars, public_instruments
from .domain import INDEX, IST, MINUTES, Day, Quote, Settings, blank, minute_of

# The feed authenticates in its query string. Do not log the request target.
SILENT = logging.getLogger("niftydesk.dhan.connection")
SILENT.disabled = True
SILENT.propagate = False
SILENT.addHandler(logging.NullHandler())


@dataclass(slots=True)
class Tick:
    code: str
    price: float
    timestamp: int
    volume: int = 0
    oi: int = 0
    quote: Quote | None = None


def packets(payload: bytes):
    """Handle individual packets as well as multiple complete packets in a frame."""
    if not isinstance(payload, bytes):
        return
    pos = 0
    while pos + 8 <= len(payload):
        mode, length, segment, sid = struct.unpack_from("<BHBI", payload, pos)
        if length < 8 or pos + length > len(payload):
            return
        frame = memoryview(payload)[pos : pos + length]
        pos += length
        if mode == 50:
            raise SessionError("Dhan disconnected the session. Verify access and connection limits.")
        if mode in (1, 2) and sid == 13 and segment == 0 and length >= 16:
            price, timestamp = struct.unpack_from("<fI", frame, 8)
            yield Tick("INDEX", round(price, 2), timestamp)
        elif mode == 8 and segment == 2 and length >= 162:
            price = struct.unpack_from("<f", frame, 8)[0]
            timestamp = struct.unpack_from("<I", frame, 14)[0]
            volume = struct.unpack_from("<I", frame, 22)[0]
            oi = struct.unpack_from("<I", frame, 34)[0]
            bid_qty, ask_qty, bid, ask = struct.unpack_from("<II4xff", frame, 62)
            yield Tick(
                str(sid),
                round(price, 2),
                timestamp,
                volume,
                oi,
                Quote(round(bid, 2), round(ask, 2), bid_qty, ask_qty, timestamp),
            )


class LiveTape:
    def __init__(self, day: Day, cfg: Settings):
        self.day = day
        future, options, _ = day.listed(cfg)
        listed = list(options.values()) + ([future] if future else [])
        self.keys = {c.security_id: c.key for c in listed if c.security_id}
        self.last = {}
        self.volume = {}
        self.last_index = 0
        self.finalized = -1

    def subscribe(self, ws):
        ws.send(
            json.dumps(
                {
                    "RequestCode": 15,
                    "InstrumentCount": 1,
                    "InstrumentList": [{"ExchangeSegment": "IDX_I", "SecurityId": "13"}],
                }
            )
        )
        ids = list(self.keys)
        for start in range(0, len(ids), 100):
            chunk = ids[start : start + 100]
            ws.send(
                json.dumps(
                    {
                        "RequestCode": 21,
                        "InstrumentCount": len(chunk),
                        "InstrumentList": [
                            {"ExchangeSegment": "NSE_FNO", "SecurityId": s} for s in chunk
                        ],
                    }
                )
            )

    def update(self, tick: Tick, now: float):
        key = "INDEX" if tick.code == "INDEX" else self.keys.get(tick.code)
        if not key or tick.price <= 0 or not math.isfinite(tick.price):
            return None
        if tick.timestamp < self.last.get(key, 0) or not -1 <= now - tick.timestamp <= 5:
            return None
        when = datetime.fromtimestamp(tick.timestamp, IST)
        minute = minute_of(when)
        if (
            when.date().isoformat() != self.day.date
            or not 0 <= minute < MINUTES
            or minute <= self.finalized
        ):
            return None
        self.last[key] = tick.timestamp
        if key == "INDEX":
            self.last_index = tick.timestamp
        if key not in self.day.bars:
            self.day.bars[key] = blank()
        bar = self.day.bars[key][minute]
        delta = max(0, tick.volume - self.volume.get(key, tick.volume))
        self.volume[key] = max(tick.volume, self.volume.get(key, 0))
        if not math.isfinite(bar[0]):
            bar[:] = tick.price, tick.price, tick.price, tick.price, delta, tick.oi
        else:
            bar[1] = max(tick.price, bar[1])
            bar[2] = min(tick.price, bar[2])
            bar[3] = tick.price
            bar[4] += delta
            bar[5] = tick.oi
        return key


def live_session(iso: str, cfg: Settings):
    """Warm up the underlying from fully closed bars, never backfill orders."""
    session = Day(iso)
    for contract in public_instruments(iso):
        session.add(contract)
    with Dhan() as client:
        client.profile()
        minute = minute_of(datetime.now(IST))
        if minute >= 1:
            insert_bars(session, client.history(INDEX, iso, iso), INDEX, before=minute)
    return LiveTape(session, cfg)


def stream(tape: LiveTape, update, stopped):
    """Pass ticks and clock heartbeats to the application under its state lock."""
    client_id, token = credentials()
    if not client_id or not token:
        raise SessionError("Dhan credentials are missing.")
    uri = "wss://api-feed.dhan.co?" + urlencode(
        {"version": "2", "token": token, "clientId": client_id, "authType": "2"}
    )
    with connect(uri, open_timeout=12, close_timeout=3, logger=SILENT, max_size=2**20) as ws:
        tape.subscribe(ws)
        while not stopped():
            try:
                payload = ws.recv(timeout=0.4)
            except TimeoutError:
                payload = b""
            now = time.time()
            update(tape, list(packets(payload)), now)
