"""Resumable real data sync. NSE files are reference data, never intraday fills."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np

from .dhan import DataError, Dhan, RateLimit, SessionError, insert_bars, observations
from .domain import INDEX, IST, Contract, Day, O, Settings, blank
from .market import Market
from .nse import REFERENCE_VERSION, NSEAccessError, NSEError, cached_reference, parse_nse, reference

__all__ = ["check_candles", "parse_nse", "reference", "sync"]


def check_candles(iso: str, folder):
    """Probe each Dhan feed directly, without any exchange download or market writes."""
    today = datetime.now(IST).date().isoformat()
    if not "2024-07-08" <= iso < today or date.fromisoformat(iso).isoformat() != iso:
        raise ValueError("Choose a completed trading date since 8 July 2024.")
    ref = cached_reference(folder, iso)
    catalog = Day(iso)
    if ref:
        for obj in ref["contracts"]:
            catalog.add(Contract(**obj))
    settings = Settings()
    future, options, _ = catalog.listed(settings)
    cutoff = catalog.cutoff(settings)
    feeds = []

    def sample(name, detail, fetch, *, rolling=False):
        try:
            rows = {
                minute: bar
                for day, minute, _, bar in observations(
                    fetch(), derivative=name != "Index", rolling=rolling
                )
                if day == iso and minute <= cutoff
            }
        except (RateLimit, SessionError):
            raise
        except DataError as exc:
            feeds.append(
                {"feed": name, "status": "error", "minutes": None, "note": f"{detail} · {exc}"}
            )
            return {}
        feeds.append({"feed": name, "status": "sample", "minutes": len(rows), "note": detail})
        return rows

    with Dhan() as client:
        client.profile()
        index = sample("Index", "NIFTY 50", lambda: client.history(INDEX, iso, iso))
        if future:
            detail = future.symbol
            if future.expiry < today:
                detail += " · expired, verify contract history separately"
            sample("Futures", detail, lambda: client.history(future, iso, iso))
        else:
            feeds.append(
                {
                    "feed": "Futures",
                    "status": "skipped",
                    "minutes": None,
                    "note": "Check NSE files for a dated contract ID.",
                }
            )
        option = next(iter(options.values()), None)
        series = option.series if option else "W"
        for kind, label in (("CE", "Call"), ("PE", "Put")):
            strikes = [s for k, s in options if k == kind]
            if not option or option.expiry < today:
                # Rolling requests only need the underlying ID. This lets us
                # diagnose connectivity even when NSE archives are unavailable.
                period = "weekly" if series == "W" else "monthly"
                expiry = option.expiry if option else "expiry unverified"
                detail = f"Rolling ATM · nearest {period} · {expiry}"
                sample(label, detail, lambda k=kind: client.rolling(iso, series, k, 0), rolling=True)
            elif index and strikes:
                opening = index[min(index)][O]
                strike = min(strikes, key=lambda s: (abs(s - opening), s))
                contract = options[kind, strike]
                sample(label, contract.symbol, lambda c=contract: client.history(c, iso, iso))
            else:
                feeds.append(
                    {
                        "feed": label,
                        "status": "skipped",
                        "minutes": None,
                        "note": "An index price is needed to choose an active strike.",
                    }
                )
    return {"date": iso, "feeds": feeds, "expected": cutoff + 1}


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


def _missing_products(row, requested):
    """Retry incomplete books on saved index dates, never resync a complete book."""
    counts = row.get("priced", row["bars"])
    required = row.get("required", 366)
    missing = []
    if "Futures" in requested and counts["FUT"] < required:
        missing.append("Futures")
    if "Options" in requested and min(counts["CE"], counts["PE"]) < required:
        missing.append("Options")
    return missing


def sync(market: Market, start: str, end: str, *, products, depth, resume, progress, repair_only=False):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    today = datetime.now(IST).date().isoformat()
    if first > last or end >= today or start < "2024-07-08" or (last - first).days > 1825:
        raise ValueError("Choose completed sessions since 8 July 2024, up to five years per sync.")
    key = f"Dhan sync v{REFERENCE_VERSION} • {','.join(sorted(products))} • depth {depth}"
    stored = {d["date"]: d for d in market.overview() if start <= d["date"] <= end}
    complete = {iso for iso, d in stored.items() if key in d["notes"]} if resume else set()
    repairs = {}
    if repair_only:
        repairs = {
            iso: missing
            for iso, d in stored.items()
            if d["bars"]["INDEX"] > 0 and (missing := _missing_products(d, products))
        }
        if not repairs:
            raise ValueError(
                "No saved index dates with missing derivatives in that range. Use a full sync to download new dates or more strikes."
            )
    done = gaps = blocked = 0
    offline_reason = ""
    monthly_ticks = {}
    with Dhan() as client:
        client.profile()
        cursor = first
        total = (last - first).days + 1
        while cursor <= last:
            stop = min(cursor + timedelta(days=88), last)
            sessions = {}
            if repair_only:
                sessions = {
                    iso: None for iso in repairs if cursor.isoformat() <= iso <= stop.isoformat()
                }
            else:
                progress((cursor - first).days / total, f"Retrieving NIFTY 50 index through {stop}")
                block = client.history(INDEX, cursor.isoformat(), stop.isoformat())
                for iso, m, _, raw in observations(block, derivative=False):
                    if cursor.isoformat() <= iso <= stop.isoformat() and iso not in complete:
                        if iso not in sessions:
                            sessions[iso] = blank()
                        sessions[iso][m] = raw
            for iso in sorted(sessions):
                ratio = (date.fromisoformat(iso) - first).days / total
                progress(ratio, f"Looking up dated NSE contracts for {iso}")
                day = market.day_or_new(iso)
                if not repair_only:
                    missing = ~np.isfinite(day.index[:, 3])
                    missing[day.close :] = False
                    day.index[missing] = sessions[iso][missing]
                day.notes = [n for n in day.notes if n.startswith("Dhan sync")]
                try:
                    ref = reference(
                        iso, market.folder.parent / "reference", offline_reason, monthly_ticks
                    )
                    _fetch_day(
                        client,
                        day,
                        ref,
                        depth,
                        lambda text, ratio=ratio: progress(ratio, text),
                        today,
                        repairs[iso] if repair_only else products,
                    )
                except (RateLimit, SessionError):
                    raise
                except NSEError as exc:
                    if isinstance(exc, NSEAccessError):
                        offline_reason = str(exc)
                    blocked += 1
                    day.notes.append(
                        f"{exc} Dhan derivatives skipped. Check NSE files or import a reference pack."
                    )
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
                elif not repair_only and key not in day.notes:
                    # A repair can skip a book or a wider chain; never mark a
                    # partial fetch as a complete sync at a new depth.
                    day.notes.append(key)
                market.save([day])
                done += 1
            cursor = stop + timedelta(days=1)
    if not done and not complete:
        raise DataError("No index candles returned for these dates. Check market holidays and access.")
    noun = "session" if done == 1 else "sessions"
    outcome = f"{done} {noun} saved · {gaps} with coverage warnings."
    if blocked:
        return (
            outcome
            + f" NSE lookup failed on {blocked}. Dhan derivatives skipped for those dates. See Market data."
        )
    return outcome + (
        " Saved index candles were reused."
        if repair_only
        else " Previously completed sessions retained."
    )
