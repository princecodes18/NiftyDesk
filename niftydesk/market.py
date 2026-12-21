"""Validated one-minute CSV import and atomic replacement of daily Parquet snapshots."""

from __future__ import annotations

import csv
import json
import os
import sqlite3
import uuid
from contextlib import closing
from dataclasses import asdict
from datetime import date
from math import isfinite
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from . import legacy
from .domain import INDEX, KINDS, MINUTES, Contract, Day, Settings, blank, clock, minute_of

COLUMNS = ("open", "high", "low", "close", "volume", "open_interest")
CSV_COLUMNS = [
    "timestamp",
    "kind",
    "expiry",
    "strike",
    "series",
    "lot_size",
    "tick_size",
    *COLUMNS,
    "session_close",
    "security_id",
]
REQUIRED = {"timestamp", "kind", "open", "high", "low", "close", "volume"}


def validate_bar(bar: np.ndarray, *, derivative: bool):
    o, h, low, c, v, oi = bar
    if not all(isfinite(x) and x > 0 for x in (o, h, low, c)):
        raise ValueError("OHLC must be finite and positive.")
    if max(o, c) > h or min(o, c) < low:
        raise ValueError("High/low must contain open and close.")
    if derivative and not isfinite(v):
        raise ValueError("Derivative volume is required.")
    if any(not np.isnan(k) and (k < 0 or not isfinite(k)) for k in (v, oi)):
        raise ValueError("Volume and open interest must be nonnegative.")


def write_parquet(day: Day, path: Path):
    metadata = {
        "date": day.date,
        "close": day.close,
        "notes": day.notes,
        "contracts": [asdict(contract) for contract in day.contracts.values()],
    }
    keys, minutes, blocks = [], [], []
    for i, k in enumerate(day.contracts):
        if k not in day.bars:
            continue
        data = day.bars[k]
        live = np.flatnonzero(np.isfinite(data[:, 3]))
        if len(live):
            keys.append(np.full(len(live), i, np.int32))
            minutes.append(live.astype(np.int16))
            blocks.append(data[live])
    if not blocks:
        raise ValueError("Cannot save an empty session.")
    table = pa.table(
        {
            "contract": np.concatenate(keys),
            "minute": np.concatenate(minutes),
            **dict(zip(COLUMNS, np.concatenate(blocks).T)),
        }
    )
    table = table.replace_schema_metadata({"session": json.dumps(metadata, allow_nan=False)})
    pq.write_table(table, path, compression="zstd")


def read_parquet(path: Path):
    table = pq.read_table(path, use_threads=False)
    info = json.loads(table.schema.metadata[b"session"])
    day = Day(info["date"], close=info["close"], notes=legacy.notes(info["notes"]))
    ids = table.column("contract").to_numpy()
    minutes = table.column("minute").to_numpy()
    rows = np.stack([table.column(k).to_numpy() for k in COLUMNS], axis=1)
    # Original positions index the Parquet rows. Filtering the list before
    # enumeration would assign prices to the wrong strikes in older snapshots.
    for n, item in enumerate(info["contracts"]):
        if item["kind"] == "FUT":
            continue
        contract = Contract(**legacy.contract(item))
        day.add(contract)
        lo, hi = np.searchsorted(ids, [n, n + 1])
        if hi > lo:
            tape = blank()
            tape[minutes[lo:hi]] = rows[lo:hi]
            day.bars[contract.key] = tape
    return day


class Market:
    """One writer (the data-job worker). Readers always see a committed snapshot."""

    def __init__(self, root: Path):
        self.folder = root / "market"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = root / "market.sqlite"
        with closing(self.connection()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS sessions(day TEXT PRIMARY KEY, snapshot TEXT, stats TEXT)"
            )
            db.commit()

    def connection(self):
        return sqlite3.connect(self.db, timeout=15)

    def overview(self):
        with closing(self.connection()) as db:
            stats = (
                legacy.coverage(json.loads(x[0]))
                for x in db.execute("SELECT stats FROM sessions ORDER BY day")
            )
            return [row for row in stats if any(row["bars"].values())]

    def active_snapshots(self, start: str, end: str) -> dict[str, Path]:
        """Resolve only current, usable sessions in one read of the committed market index."""
        files = {}
        with closing(self.connection()) as db:
            for day, name, stats in db.execute(
                "SELECT day, snapshot, stats FROM sessions WHERE day BETWEEN ? AND ? ORDER BY day",
                (start, end),
            ):
                if not any(legacy.coverage(json.loads(stats))["bars"].values()):
                    continue
                path = self.folder / name
                if (
                    Path(name).name != name
                    or path.suffix != ".parquet"
                    or path.is_symlink()
                    or not path.is_file()
                    or path.resolve().parent != self.folder.resolve()
                ):
                    raise ValueError("An active market snapshot is missing or invalid.")
                files[day] = path
        return files

    def get(self, iso: str):
        with closing(self.connection()) as db:
            item = db.execute("SELECT snapshot FROM sessions WHERE day=?", (iso,)).fetchone()
        if not item:
            raise KeyError("That market session has not been imported.")
        return read_parquet(self.folder / item[0])

    def day_or_new(self, iso: str):
        try:
            return self.get(iso)
        except KeyError:
            return Day(iso)

    def reconcile_references(self, references: dict) -> int:
        """Keep historical bars, but flag a previously overlooked nearer expiry."""
        changed = []
        for row in self.overview():
            iso = row["date"]
            if iso not in references or not any(row["bars"][k] for k in ("CE", "PE")):
                continue
            day = self.get(iso)
            options, _ = day.listed(Settings())
            option_expiry = min((c.expiry for c in options.values()), default="")
            nearer = [
                Contract(**c)
                for c in references[iso]["contracts"]
                if c["kind"] in ("CE", "PE") and c["expiry"] < option_expiry
            ]
            if not nearer:
                continue
            for contract in nearer:
                day.add(contract)
            day.notes = [n for n in day.notes if not n.startswith("Dhan sync")]
            day.notes.append("Earlier option expiry found. Sync missing options for this session.")
            changed.append(day)
        return self.save(changed) if changed else 0

    def save(self, days):
        staged = []
        try:
            for day in days:
                name = uuid.uuid4().hex + ".parquet"
                counts = dict.fromkeys(KINDS, 0)
                for key, data in day.bars.items():
                    counts[day.contracts[key].kind] += int(np.isfinite(data[:, 3]).sum())
                cutoff = day.cutoff(Settings())
                distinct, _ = day.coverage(cutoff)
                stats = {
                    "date": day.date,
                    "bars": counts,
                    "notes": day.notes,
                    "close": clock(day.close),
                    "priced": distinct,
                    "has_open": bool(np.isfinite(day.index[0, 0])),
                    "required": cutoff + 1,
                }
                if any(np.isfinite(data[day.close :, 3]).any() for data in day.bars.values()):
                    raise ValueError(f"Bars on {day.date} extend past its declared close.")
                staged.append((day.date, name, json.dumps(stats)))
                write_parquet(day, self.folder / name)
            if not staged:
                raise ValueError("No data rows found.")
            with closing(self.connection()) as db, db:
                old = []
                for iso, _, _ in staged:
                    previous = db.execute(
                        "SELECT snapshot, stats FROM sessions WHERE day=?", (iso,)
                    ).fetchone()
                    if not previous:
                        continue
                    name, stats = previous
                    if json.loads(stats)["bars"].get("FUT"):
                        # Retain the original mixed snapshot when the first options-only
                        # update replaces it. It is never used for new simulations.
                        db.execute(
                            "CREATE TABLE IF NOT EXISTS legacy_sessions(day TEXT, snapshot TEXT PRIMARY KEY, stats TEXT)"
                        )
                        db.execute(
                            "INSERT OR IGNORE INTO legacy_sessions VALUES(?,?,?)", (iso, name, stats)
                        )
                    else:
                        old.append(name)
                db.executemany("INSERT OR REPLACE INTO sessions VALUES(?,?,?)", staged)
        except Exception:
            for _, name, _ in staged:
                (self.folder / name).unlink(missing_ok=True)
            raise
        for name in old:
            try:
                os.remove(self.folder / name)
            except OSError:
                pass
        return len(staged)

    def import_csv(self, path: Path, progress=lambda *_: None):
        """Merge index and option prices, ignoring retired rows in mixed exports."""
        skipped = 0

        def read():
            nonlocal skipped
            with path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                if not REQUIRED.issubset(reader.fieldnames or []):
                    raise ValueError("Expected CSV columns: " + ", ".join(CSV_COLUMNS))
                if len(set(reader.fieldnames)) != len(reader.fieldnames):
                    raise ValueError("Duplicate CSV headers.")
                session = None
                seen = set()
                session_close = ""
                for row in reader:
                    try:
                        if None in row or None in row.values():
                            raise ValueError("Wrong number of columns.")
                        kind = row["kind"].strip().upper()
                        if kind == "FUT":
                            skipped += 1
                            continue
                        if kind not in KINDS:
                            raise ValueError("Use INDEX, CE or PE for NIFTY 50 candles.")
                        if row.get("underlying", "NIFTY").upper() not in ("NIFTY", "NIFTY 50"):
                            raise ValueError("Only NIFTY 50 is supported.")
                        timestamp = row["timestamp"].strip()
                        iso = timestamp[:10]
                        if timestamp[10:11] not in ("T", " ") or timestamp[16:] not in (
                            "",
                            ":00",
                            "+05:30",
                            ":00+05:30",
                        ):
                            raise ValueError(
                                "Use a minute start timestamp in IST, e.g. 2026-04-02 09:15:00."
                            )
                        if session is None or session.date != iso:
                            if session is not None:
                                if iso < session.date:
                                    raise ValueError("Group rows by session date in ascending order.")
                                yield session
                            if date.fromisoformat(iso).isoformat() != iso or iso < "2024-04-01":
                                raise ValueError(
                                    "Unsupported date. Earliest supported date is 2024-04-01."
                                )
                            session = self.day_or_new(iso)
                            seen.clear()
                            session_close = ""
                            progress(0, f"Reading {iso} · row {reader.line_num:,}")
                        if close := row.get("session_close", ""):
                            if session_close and session_close != close:
                                raise ValueError("Conflicting session close times.")
                            session_close = close
                            session.close = minute_of(close)
                            if not 6 <= session.close <= MINUTES:
                                raise ValueError("Invalid session close.")
                        minute = minute_of(timestamp[11:16])
                        if not 0 <= minute < session.close:
                            raise ValueError("Bar falls outside the regular session.")
                        if kind == "INDEX":
                            contract = INDEX
                            if row.get("expiry") or row.get("strike", "") not in ("", "0"):
                                raise ValueError("Index rows must not contain expiry or strike.")
                        else:
                            contract = Contract(
                                kind,
                                row["expiry"],
                                int(row.get("strike") or 0),
                                int(row["lot_size"]),
                                float(row["tick_size"]),
                                row["series"].upper(),
                                row.get("security_id", ""),
                            )
                        existing = session.contracts.get(contract.key)
                        if existing and existing != contract:
                            # IDs are provider-specific. When filling gaps from a CSV, keep
                            # the existing ID, but never silently switch lots or expiries.
                            if (existing.tick, existing.lot, existing.series) != (
                                contract.tick,
                                contract.lot,
                                contract.series,
                            ):
                                raise ValueError("Conflicting lot sizes, series or tick sizes.")
                            contract = existing
                        session.add(contract)
                        if (contract.key, minute) in seen:
                            raise ValueError("Duplicate contract and minute.")
                        seen.add((contract.key, minute))
                        if contract.key not in session.bars:
                            session.bars[contract.key] = blank()
                        bar = np.array([float(row[k]) if row.get(k) else np.nan for k in COLUMNS])
                        validate_bar(bar, derivative=kind != "INDEX")
                        session.bars[contract.key][minute] = bar
                    except (ValueError, TypeError, IndexError, KeyError, OverflowError) as exc:
                        raise ValueError(f"CSV row {reader.line_num}: {exc}") from exc
                if session is not None:
                    yield session
                elif skipped:
                    raise ValueError("No NIFTY index, call or put rows found. Use INDEX, CE or PE.")

        sessions = self.save(read())
        return sessions, skipped
