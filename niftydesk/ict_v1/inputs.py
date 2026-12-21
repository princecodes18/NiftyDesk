"""Explicit, read-only demo or private-copy inputs. No default application directory."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .. import demo
from ..domain import IST, MINUTES, Day, Settings, clock
from ..market import Market, read_parquet
from .config import V1, digest


@dataclass(frozen=True)
class Source:
    name: str
    dates: tuple[str, ...]
    sha256: str
    get: Callable[[str], Day]
    allow_options: bool
    synthetic: bool
    start: str
    end: str


def _iso(value: str) -> str:
    if date.fromisoformat(value).isoformat() != value or value < "2024-04-01":
        raise ValueError("Use YYYY-MM-DD from 2024-04-01 onwards.")
    return value


def _hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _snapshot_date(path: Path) -> str:
    """Guard against malformed copies before the original reader scatters rows."""
    table = pq.read_table(path, columns=["contract", "minute"], use_threads=False)
    meta = json.loads(table.schema.metadata[b"session"])
    iso = _iso(meta["date"])
    if not 6 <= meta["close"] <= MINUTES:
        raise ValueError(f"Invalid declared close on {iso}.")
    ids = table.column("contract").to_numpy()
    minutes = table.column("minute").to_numpy()
    if (
        not len(ids)
        or not np.issubdtype(ids.dtype, np.integer)
        or not np.issubdtype(minutes.dtype, np.integer)
        or (np.diff(ids.astype(np.int64)) < 0).any()
        or ids[0] < 0
        or ids[-1] >= len(meta["contracts"])
        or (minutes < 0).any()
        or (minutes >= meta["close"]).any()
    ):
        raise ValueError(f"Invalid snapshot contract or minute on {iso}.")
    keys = ids.astype(np.int64) * MINUTES + minutes
    if len(keys) != len(np.unique(keys)):
        raise ValueError(f"Duplicate contract minute on {iso}.")
    contracts = [
        (x["kind"], x.get("expiry", ""), x.get("strike", 0))
        for x in meta["contracts"]
        if x["kind"] != "FUT"
    ]
    if len(set(contracts)) != len(contracts):
        raise ValueError(f"Duplicate snapshot contract on {iso}.")
    return iso


def _validated_snapshot(path: Path, expected: str) -> Day:
    if _hash(path) != expected:
        raise ValueError("The snapshot changed during the study.")
    day = read_parquet(path)
    for key, tape in day.bars.items():
        present = ~np.isnan(tape).all(axis=1)
        rows = tape[present]
        if not len(rows):
            continue
        o, h, lo, c, v, oi = rows.T
        if (
            not np.isfinite(rows[:, :4]).all()
            or (lo <= 0).any()
            or (h < np.maximum(o, c)).any()
            or (lo > np.minimum(o, c)).any()
            or (v < 0).any()
            or (oi < 0).any()
            or np.isinf(rows).any()
            or (key != "INDEX" and not np.isfinite(v).all())
        ):
            raise ValueError(f"Invalid candle in {day.date}.")
    return day


@contextmanager
def open_source(
    *,
    csv: Path | None = None,
    snapshots: Path | None = None,
    verified_contracts: bool = False,
    start: str | None = None,
    end: str | None = None,
) -> Iterator[Source]:
    """A CSV import is staged in an isolated temporary Market and removed on exit."""
    if csv is not None and snapshots is not None:
        raise ValueError("Choose one input source.")
    if start:
        _iso(start)
    if end:
        _iso(end)
    if start and end and end < start:
        raise ValueError("Study end precedes its start.")
    if csv is None and snapshots is None:
        if verified_contracts:
            raise ValueError("Demo data are always artificial.")
        start, end = start or V1.demo_start, end or V1.demo_end
        if start < V1.demo_start or end > V1.demo_end:
            raise ValueError("The demo spans 2024-12-01 through 2026-11-30.")
        dates = tuple(demo.dates(start, end))
        if not dates:
            raise ValueError("No artificial weekdays in the interval.")
        key = digest(
            {
                "dates": dates,
                "generator": "niftydesk.demo.synthetic_day",
                "revision": "2bf4c40da6df9b5889dc7787ada70e6c6a910cf3",
            }
        )
        yield Source("synthetic_demo", dates, key, demo.synthetic_day, True, True, start, end)
        return

    with tempfile.TemporaryDirectory(prefix="ict-v1-") as folder:
        if csv is not None:
            root = Path(folder)
            copy = root / "input.csv"
            shutil.copyfile(csv, copy)
            key = _hash(copy)
            store = Market(root)
            store.import_csv(copy)
            dates = tuple(s["date"] for s in store.overview())
            get = store.get
            name = "private_csv"
        else:
            assert snapshots is not None
            files = {}
            hashes = {}
            for path in sorted(snapshots.glob("*.parquet")):
                iso = _snapshot_date(path)
                if iso in files:
                    raise ValueError(f"Multiple snapshots for {iso}. Supply one copy per session.")
                files[iso] = path
                hashes[iso] = _hash(path)
            dates = tuple(sorted(files))
            key = digest(hashes)
            name = "private_snapshots"

            def get(iso):
                return _validated_snapshot(files[iso], hashes[iso])

        dates = tuple(d for d in dates if (not start or d >= start) and (not end or d <= end))
        if not dates:
            raise ValueError("No local sessions in the interval.")
        if dates[-1] >= datetime.now(IST).date().isoformat():
            raise ValueError("Use only completed earlier dates.")
        yield Source(
            name, dates, key, get, verified_contracts, False, start or dates[0], end or dates[-1]
        )


def coverage(day: Day, cfg: Settings) -> dict:
    end = day.cutoff(cfg)
    priced, longest = day.coverage(end)
    return {
        "date": day.date,
        "session_close": clock(day.close),
        "cutoff": clock(end),
        "expected": end + 1,
        "index_complete": bool(np.isfinite(day.index[: day.close, :4]).all()),
        "has_open": bool(np.isfinite(day.index[0, :4]).all()),
        "priced": priced,
        "longest": longest,
        "warnings": len(day.notes),
    }
