"""Resumable real data sync. NSE files are reference data, never intraday fills."""

from __future__ import annotations

import csv
import gzip
import io
import json
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import httpx
import numpy as np

from .dhan import DataError, Dhan, RateLimit, SessionError, insert_bars, observations
from .domain import INDEX, IST, Contract, Day, Settings, blank
from .market import Market

ARCHIVE = "https://nsearchives.nseindia.com/content/fo/"


def _nifty_rows(source):
    # Filter before CSV parsing: daily contract files contain many non-index rows.
    lines = io.TextIOWrapper(source, encoding="utf-8-sig")
    header = next(lines)
    reader = csv.DictReader(
        (line for line in lines if ",NIFTY," in line), fieldnames=next(csv.reader([header]))
    )
    return [r for r in reader if r["TckrSymb"] == "NIFTY"]


def parse_nse(iso: str, bhav: bytes, master: bytes):
    with ZipFile(io.BytesIO(bhav)) as archive:
        name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
        with archive.open(name) as stream:
            rows = [
                r
                for r in _nifty_rows(stream)
                if r["TradDt"] == iso and r["FinInstrmTp"] in ("IDF", "IDO")
            ]
    with gzip.GzipFile(fileobj=io.BytesIO(master)) as stream:
        meta = {r["FinInstrmId"]: r for r in _nifty_rows(stream)}
    monthly = {r["FininstrmActlXpryDt"] or r["XpryDt"] for r in rows if r["FinInstrmTp"] == "IDF"}
    contracts = []
    prices = {}
    for row in rows:
        code = row["FinInstrmId"]
        ref = meta.get(code)
        if not ref:
            continue
        expiry = row["FininstrmActlXpryDt"] or row["XpryDt"]
        if expiry < iso:
            continue
        future = row["FinInstrmTp"] == "IDF"
        if not future and row["OptnTp"] not in ("CE", "PE"):
            continue
        strike = 0 if future else int(float(row["StrkPric"]))
        lot = int(float(row["NewBrdLotQty"]))
        if int(float(ref["NewBrdLotQty"])) != lot:
            raise DataError("NSE reference files disagree on lot size.")
        item = Contract(
            "FUT" if future else row["OptnTp"],
            expiry,
            strike,
            lot,
            float(ref["BidIntrvl"]) / 100,
            "M" if expiry in monthly else "W",
            code,
        )
        contracts.append(asdict(item))
        prices[item.key] = [float(row["LwPric"] or 0), float(row["HghPric"] or 0)]
    if not contracts:
        raise DataError("No NIFTY contracts in the NSE archive.")
    return {"contracts": contracts, "ranges": prices}


def reference(iso: str, folder: Path):
    """Cache only compact NIFTY metadata. No Dhan headers on these public requests."""
    folder.mkdir(exist_ok=True, parents=True)
    cache = folder / f"{iso}.json"
    if cache.is_file():
        return json.loads(cache.read_text())
    day = date.fromisoformat(iso)
    try:
        with httpx.Client(timeout=40, follow_redirects=True) as client:
            bhav = client.get(ARCHIVE + f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip")
            bhav.raise_for_status()
            master = client.get(ARCHIVE + f"NSE_FO_contract_{day:%d%m%Y}.csv.gz")
            master.raise_for_status()
        result = parse_nse(iso, bhav.content, master.content)
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        KeyError,
        StopIteration,
        EOFError,
        BadZipFile,
        csv.Error,
    ):
        raise DataError(
            "NSE session reference unavailable. Import contract metadata and bars by CSV."
        ) from None
    tmp = cache.with_suffix(".part")
    tmp.write_text(json.dumps(result))
    tmp.replace(cache)
    return result


def _fetch_day(client, day, ref, depth, progress, today, products):
    catalog = [Contract(**obj) for obj in ref["contracts"]]
    future = min((c for c in catalog if c.kind == "FUT"), key=lambda c: c.expiry, default=None)
    expiry = min((c.expiry for c in catalog if c.kind in ("CE", "PE")), default=None)
    options = [c for c in catalog if c.kind in ("CE", "PE") and c.expiry == expiry]

    def register(contract):
        existing = day.contracts.get(contract.key)
        if not existing:
            day.add(contract)
        elif (existing.tick, existing.lot, existing.series) != (
            contract.tick,
            contract.lot,
            contract.series,
        ):
            raise DataError("CSV and NSE metadata disagree. Check lot size, tick size and series.")

    if "Futures" in products and future:
        register(future)
    if "Options" in products:
        for instrument in options:
            register(instrument)

    def ingest(instrument, payload, rolling=False):
        # Isolate a source until accepted. Existing CSV data take precedence.
        stage = Day(day.date, contracts=day.contracts.copy(), close=day.close)
        insert_bars(stage, payload, instrument, rolling=rolling)
        for key, tape in stage.bars.items():
            if key == "INDEX":
                continue
            # Recycled futures IDs must not join a different security. This
            # integrity check rejects bad data; EOD fields are never features.
            low, high = ref["ranges"][key]
            eps = day.contracts[key].tick * 1.5
            if not (
                high > 0
                and low > 0
                and np.nanmin(tape[:, 2]) >= low - eps
                and np.nanmax(tape[:, 1]) <= high + eps
            ):
                day.notes.append(f"Price/contract mismatch for {day.contracts[key].symbol}")
                continue
            if key not in day.bars:
                day.bars[key] = tape
            else:
                missing = ~np.isfinite(day.bars[key][:, 3])
                day.bars[key][missing] = tape[missing]

    def attempt(item, offset=None):
        try:
            progress(
                f"{day.date} · {item.kind} " + (f"ATM{offset:+}" if offset is not None else item.symbol)
            )
            if offset is None:
                ingest(item, client.history(item, day.date, day.date))
            else:
                ingest(item, client.rolling(day.date, item.series, item.kind, offset), True)
        except (SessionError, RateLimit):
            raise
        except DataError as exc:
            msg = f"{item.kind}: {exc}"
            if msg not in day.notes:
                day.notes.append(msg)

    if "Futures" in products:
        if future is not None:
            attempt(future)
        if future is None or future.key not in day.bars:
            day.notes.append("No verified futures candles. Fill this session by CSV.")
    if "Options" in products:
        if not options:
            day.notes.append("No verified option chain.")
            return
        if expiry < today:
            for kind in ("CE", "PE"):
                item = next((c for c in options if c.kind == kind), None)
                if item:
                    for offset in [0] + [v for n in range(1, depth + 1) for v in (-n, n)]:
                        attempt(item, offset)
        else:
            # Active contracts are addressed directly. The range here only
            # determines which files to fetch, never which strikes can trade.
            strikes = sorted({c.strike for c in options})
            lo = max(0, int(np.searchsorted(strikes, np.nanmin(day.index[:, 2]))) - depth - 1)
            hi = int(np.searchsorted(strikes, np.nanmax(day.index[:, 1]))) + depth + 1
            for item in options:
                if item.strike in strikes[lo:hi]:
                    attempt(item)
        for kind in ("CE", "PE"):
            if not any(x.kind == kind and x.key in day.bars for x in options):
                day.notes.append(f"No verified {kind} candles.")


def sync(market: Market, start: str, end: str, *, products, depth, resume, progress):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    today = datetime.now(IST).date().isoformat()
    if first > last or end >= today or start < "2024-07-08" or (last - first).days > 1825:
        raise ValueError("Choose completed sessions since 8 July 2024, up to five years per sync.")
    key = f"Dhan sync • {','.join(sorted(products))} • depth {depth}"
    complete = {d["date"] for d in market.overview() if key in d["notes"]} if resume else set()
    done = 0
    gaps = 0
    with Dhan() as client:
        client.profile()
        cursor = first
        total = (last - first).days + 1
        while cursor <= last:
            stop = min(cursor + timedelta(days=88), last)
            progress((cursor - first).days / total, f"Retrieving NIFTY 50 index through {stop}")
            block = client.history(INDEX, cursor.isoformat(), stop.isoformat())
            sessions = {}
            for iso, m, _, raw in observations(block, derivative=False):
                if cursor.isoformat() <= iso <= stop.isoformat() and iso not in complete:
                    if iso not in sessions:
                        sessions[iso] = blank()
                    sessions[iso][m] = raw
            for iso in sorted(sessions):
                ratio = (date.fromisoformat(iso) - first).days / total
                progress(ratio, f"Looking up dated NSE contracts for {iso}")
                day = market.day_or_new(iso)
                missing = ~np.isfinite(day.index[:, 3])
                missing[day.close :] = False
                day.index[missing] = sessions[iso][missing]
                day.notes = [n for n in day.notes if n.startswith("Dhan sync")]
                try:
                    ref = reference(iso, market.folder.parent / "reference")
                    _fetch_day(
                        client,
                        day,
                        ref,
                        depth,
                        lambda text, ratio=ratio: progress(ratio, text),
                        today,
                        products,
                    )
                except (RateLimit, SessionError):
                    raise
                except DataError as exc:
                    day.notes.append(str(exc))
                cutoff = day.cutoff(Settings())
                minutes, _ = day.coverage(cutoff)
                kinds = ["INDEX"]
                if "Futures" in products:
                    kinds.append("FUT")
                if "Options" in products:
                    kinds.extend(("CE", "PE"))
                for kind in kinds:
                    if minutes[kind] < cutoff + 1:
                        day.notes.append(f"{kind} has {minutes[kind]} of {cutoff + 1} priced minutes.")
                if any(not note.startswith("Dhan sync") for note in day.notes):
                    gaps += 1
                elif key not in day.notes:
                    day.notes.append(key)
                market.save([day])
                done += 1
            cursor = stop + timedelta(days=1)
    if not done and not any(start <= d <= end for d in complete):
        raise DataError("No index candles returned for these dates. Check market holidays and access.")
    noun = "session" if done == 1 else "sessions"
    return (
        f"{done} {noun} saved · {gaps} with coverage warnings · previously completed sessions retained."
    )
