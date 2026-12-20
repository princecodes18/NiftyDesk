"""Dated NSE contracts for historical fills. No Dhan credentials enter this module."""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import ssl
import zlib
from dataclasses import asdict
from datetime import date, datetime, timedelta
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

import httpx

from .dhan import DataError
from .domain import IST, Contract, Day, Settings

ARCHIVES = (
    "https://nsearchives.nseindia.in/content/fo/",
    "https://nsearchives.nseindia.com/content/fo/",
    "https://archives.nseindia.com/content/fo/",
)
SAVE_LIMIT = 2 * 1024**2
PACK_LIMIT = 32 * 1024**2
# Version 1 intersected the session report with the post-close master. An
# expiring instrument may already have disappeared from the latter.
REFERENCE_VERSION = 2
BHAV_FILE = re.compile(r"BhavCopy_NSE_FO_0_0_0_([0-9]{8})_F_0000\.csv")
_INVALID_FILE = (
    BadZipFile,
    OSError,
    EOFError,
    ValueError,
    KeyError,
    StopIteration,
    csv.Error,
    zlib.error,
    OverflowError,
    TypeError,
)


class NSEError(DataError):
    """Unusable exchange source. Do not expose HTTP bodies or request context."""


class NSEAccessError(NSEError):
    """Stop unauthenticated exchange requests for this job after a refusal."""


def filenames(iso: str):
    d = date.fromisoformat(iso)
    return f"BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip", f"NSE_FO_contract_{d:%d%m%Y}.csv.gz"


def _nifty_rows(stream):
    # Filter non-index records before parsing wide rows in large contract files.
    lines = io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
    fields = [field.strip() for field in next(csv.reader([next(lines)]))]
    if not {"FinInstrmId", "TckrSymb"}.issubset(fields):
        raise NSEError("unrecognised CSV columns")
    reader = csv.DictReader(
        (line for line in lines if ",NIFTY," in line or ',"NIFTY",' in line), fieldnames=fields
    )
    return [r for r in reader if r["TckrSymb"] == "NIFTY"]


def _rows(payload: bytes, master: bool, iso: str):
    # Some HTTP servers deliver the file as Content-Encoding: gzip. In that case
    # HTTPX has already decoded it. Check the content, not the URL extension.
    try:
        if payload.startswith(b"PK"):
            with ZipFile(io.BytesIO(payload)) as archive:
                entry = next(i for i in archive.infolist() if i.filename.lower().endswith(".csv"))
                if entry.file_size > 256 * 1024**2 or entry.flag_bits & 1:
                    raise NSEError("invalid ZIP member")
                with archive.open(entry) as stream:
                    rows = _nifty_rows(stream)
        elif payload.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
                rows = _nifty_rows(stream)
        elif b"TckrSymb" in payload[:1024]:
            rows = _nifty_rows(io.BytesIO(payload))
        elif payload[:512].lstrip().startswith(b"<"):
            raise NSEError("received a web page instead of an archive")
        else:
            raise NSEError("empty or unrecognised file")
        if master:
            if rows and not {"BidIntrvl", "NewBrdLotQty"}.issubset(rows[0]):
                raise NSEError("unexpected contract columns")
        else:
            rows = [r for r in rows if r["TradDt"] == iso and r["FinInstrmTp"] in ("IDF", "IDO")]
        if not rows:
            raise NSEError(f"no matching NIFTY contracts for {iso}")
        return rows
    except (*_INVALID_FILE, RuntimeError):
        raise NSEError("invalid or truncated exchange file") from None


def _historical_tick(iso: str) -> float | None:
    """Verified NIFTY futures ticks, in rupees. Never extrapolate a monthly band.

    NSE/FAOP/67135 introduced monthly reviews on 15 April 2025. The 10-paise
    interval was checked against the monthly NSE masters through Dec 2026.
    The 5-paise index option tick is independent of the futures review.
    """
    if "2024-07-08" <= iso < "2025-04-15":
        return 0.05
    if "2025-04-15" <= iso < "2027-01-01":
        return 0.10
    return None


def _integer(value: str) -> int:
    number = float(value)
    if not number.is_integer():
        raise NSEError("Non-integral NSE strike or lot size.")
    return int(number)


def _month_end_tick(client, iso: str) -> float | None:
    """Use only a confirmed previous month-end close, never today's price.

    If the last calendar date was not a session, consult the dated master
    instead of inferring trading holidays or guessing which close to use.
    """
    end = date.fromisoformat(iso).replace(day=1) - timedelta(days=1)
    if end.weekday() >= 5:
        return None
    try:
        rows = _fetch(client, end.isoformat(), False)
        closes = {float(r["UndrlygPric"]) for r in rows if r["FinInstrmTp"] == "IDF"}
    except NSEAccessError:
        raise
    except (NSEError, KeyError, TypeError, ValueError):
        return None
    if len(closes) != 1:
        return None
    close = closes.pop()
    if not (isfinite(close) and close > 0):
        return None
    return 0.05 if close <= 15000 else 0.10 if close <= 30000 else 0.20


def _join(iso: str, rows: list[dict], master: list[dict] | None = None, *, tick_hint=None):
    # The bhavcopy describes the session just traded. The master may describe
    # the next session, so it must never decide which contracts existed.
    meta = {r["FinInstrmId"]: r for r in master or []}
    future_tick = _historical_tick(iso) or tick_hint
    if future_tick is None:
        # All NIFTY futures expiries share a tick. An expired ID can be
        # absent, but surviving monthly contracts must agree on the tick.
        ticks = {
            float(meta[r["FinInstrmId"]]["BidIntrvl"]) / 100
            for r in rows
            if r["FinInstrmTp"] == "IDF" and r["FinInstrmId"] in meta
        }
        if len(ticks) != 1:
            raise NSEError(f"Need a matching NSE contract master for the futures tick on {iso}.")
        future_tick = ticks.pop()
    monthly = {r["FininstrmActlXpryDt"] or r["XpryDt"] for r in rows if r["FinInstrmTp"] == "IDF"}
    contracts, prices = [], {}
    for row in rows:
        code = row["FinInstrmId"]
        ref = meta.get(code)
        expiry = row["FininstrmActlXpryDt"] or row["XpryDt"]
        if expiry < iso:
            raise NSEError("Invalid expiry in the NSE daily report.")
        future = row["FinInstrmTp"] == "IDF"
        if not future and row["OptnTp"] not in ("CE", "PE"):
            raise NSEError("Invalid option type in the NSE daily report.")
        strike = 0 if future else _integer(row["StrkPric"])
        lot = _integer(row["NewBrdLotQty"])
        tick = future_tick if future else 0.05
        if ref:
            if _integer(ref["NewBrdLotQty"]) != lot:
                raise NSEError("NSE reference files disagree on lot size.")
            if float(ref["BidIntrvl"]) / 100 != tick:
                raise NSEError("NSE reference files disagree on tick size.")
            if (
                not future
                and ref.get("OptnTp")
                and (ref["OptnTp"] != row["OptnTp"] or float(ref["StrkPric"]) != strike * 100)
            ):
                raise NSEError("NSE reference files disagree on strike or option type.")
        item = Contract(
            "FUT" if future else row["OptnTp"],
            expiry,
            strike,
            lot,
            tick,
            "M" if expiry in monthly else "W",
            code,
        )
        contracts.append(asdict(item))
        prices[item.key] = [float(row["LwPric"] or 0), float(row["HghPric"] or 0)]
    if not contracts:
        raise NSEError("NSE reference files contain no matching NIFTY contract IDs.")
    return {"version": REFERENCE_VERSION, "date": iso, "contracts": contracts, "ranges": prices}


def parse_nse(iso: str, bhav: bytes, master: bytes | None = None):
    return _join(iso, _rows(bhav, False, iso), _rows(master, True, iso) if master is not None else None)


def front_reference(data: dict, expected_date: str | None = None):
    """Save the same front instruments for online, offline and command-line imports."""
    iso = expected_date or data["date"]
    day = Day(iso)
    for obj in _validate(data, iso)["contracts"]:
        day.add(Contract(**obj))
    future, options, _ = day.listed(Settings())
    if future is None or {c.kind for c in options.values()} != {"CE", "PE"}:
        raise NSEError(f"Missing front contracts for {iso}.")
    selected = [future] + sorted(options.values(), key=lambda c: c.key)
    return {
        "version": REFERENCE_VERSION,
        "date": iso,
        "contracts": [asdict(c) for c in selected],
        "ranges": {c.key: data["ranges"][c.key] for c in selected},
    }


def _fetch(client: httpx.Client, iso: str, master: bool):
    name = filenames(iso)[int(master)]
    label = "contract master" if master else "daily bhavcopy"
    failures = []
    for base in ARCHIVES:
        host = httpx.URL(base).host
        try:
            response = client.get(base + name)
            response.raise_for_status()
            return _rows(response.content, master, iso)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = f"HTTP {status}"
            if status in (401, 403, 429):
                # Respect access denials and rate limits. An offline pack works
                # without any further exchange requests.
                raise NSEAccessError(
                    f"NSE {label} blocked by {host} ({reason}). Using cached contracts only for this sync."
                ) from None
        except httpx.TimeoutException:
            reason = "timeout"
        except httpx.ConnectError as exc:
            cause = exc.__cause__
            reason = "connection or DNS error"
            if isinstance(cause, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
                reason = "TLS certificate verification failed"
        except httpx.HTTPError as exc:
            reason = type(exc).__name__
        except NSEError as exc:
            reason = str(exc)
        failures.append(f"{host} {reason}")
    raise NSEError(f"NSE {label} unavailable for {iso} ({', '.join(failures)}).")


def _validate(data, iso: str):
    """Bind a complete, expiry-aware reference to its date and reject stale caches."""
    if not isinstance(data, dict) or data.get("date") != iso:
        raise ValueError
    if set(data) != {"version", "date", "contracts", "ranges"} or data["version"] != REFERENCE_VERSION:
        raise ValueError
    rows, prices = data["contracts"], data["ranges"]
    if not isinstance(rows, list) or not isinstance(prices, dict) or not 1 <= len(rows) <= 10000:
        raise ValueError
    seen, ids, kinds = set(), set(), set()
    future_tick = _historical_tick(iso)
    for row in rows:
        c = Contract(**row)
        if (
            c.kind not in {"CE", "PE", "FUT"}
            or c.expiry < iso
            or type(c.strike) is not int
            or type(c.lot) is not int
            or not 0 < c.tick <= 100
            or (c.kind == "FUT" and future_tick is not None and c.tick != future_tick)
            or (c.kind != "FUT" and c.tick != 0.05)
            or c.margin
            or not re.fullmatch(r"[0-9]{1,12}", c.security_id)
            or c.key in seen
            or c.security_id in ids
        ):
            raise ValueError
        bounds = prices[c.key]
        if not isinstance(bounds, list) or len(bounds) != 2:
            raise ValueError
        low, high = bounds
        if not (isfinite(low) and isfinite(high) and 0 <= low <= high):
            raise ValueError
        seen.add(c.key)
        ids.add(c.security_id)
        kinds.add(c.kind)
    if set(prices) != seen or kinds != {"FUT", "CE", "PE"}:
        raise ValueError
    return data


def _save(folder: Path, iso: str, ref: dict):
    folder.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=folder, suffix=".part", delete=False
    ) as temp:
        path = Path(temp.name)
        json.dump(ref, temp, allow_nan=False, separators=(",", ":"))
    try:
        path.replace(folder / f"{iso}.json")
    finally:
        path.unlink(missing_ok=True)


def cached_reference(folder: Path, iso: str):
    path = folder / f"{iso}.json"
    if not path.is_file():
        return None
    try:
        if path.stat().st_size > SAVE_LIMIT:
            return None
        return _validate(json.loads(path.read_bytes()), iso)
    except (*_INVALID_FILE, RecursionError):
        return None


def reference(iso: str, folder: Path, offline_reason: str = "", monthly_ticks=None):
    """Load a dated bhavcopy. Only request a master outside the verified tick schedule."""
    if date.fromisoformat(iso).isoformat() != iso:
        raise NSEError("Invalid NSE reference date.")
    if cached := cached_reference(folder, iso):
        return cached
    if offline_reason:
        raise NSEError(offline_reason)
    try:
        with httpx.Client(
            timeout=httpx.Timeout(25, connect=6),
            follow_redirects=True,
            headers={
                "Accept-Encoding": "identity",
                "Accept": "application/zip, application/gzip, text/csv, */*",
            },
        ) as client:
            rows = _fetch(client, iso, False)
            month = iso[:7]
            tick = _historical_tick(iso)
            if tick is None:
                tick = (monthly_ticks or {}).get(month) or _month_end_tick(client, iso)
            master = _fetch(client, iso, True) if tick is None else None
        result = front_reference(_join(iso, rows, master, tick_hint=tick))
        if monthly_ticks is not None and _historical_tick(iso) is None:
            monthly_ticks[month] = result["contracts"][0]["tick"]
    except _INVALID_FILE:
        raise NSEError(f"NSE files for {iso} failed contract validation.") from None
    try:
        _save(folder, iso, result)
    except OSError:
        # An inability to cache a file shouldn't prevent using verified contracts.
        pass
    return result


def check(iso: str, folder: Path):
    if iso < "2024-07-08" or iso >= datetime.now(IST).date().isoformat():
        raise NSEError("Choose a completed trading date since 8 July 2024.")
    ref = cached_reference(folder, iso)
    source = "Local cache" if ref else "NSE download"
    ref = ref or reference(iso, folder)
    contracts = ref["contracts"]
    future = min((c["expiry"] for c in contracts if c["kind"] == "FUT"), default="missing")
    expiry = min((c["expiry"] for c in contracts if c["kind"] in ("CE", "PE")), default="missing")
    count = sum(c["expiry"] == expiry and c["kind"] in ("CE", "PE") for c in contracts)
    return {
        "message": f"{source} for {iso} · front future {future} · {count} options expiring {expiry}. Dhan candle access is checked during sync."
    }


def _check_import_date(iso: str):
    if not date(2024, 7, 8) <= date.fromisoformat(iso) < datetime.now(IST).date():
        raise ValueError


def _read_pack(content: bytes):
    """Never extract arbitrary paths. Validate the entire archive before saving it."""
    pending = {}
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            files = archive.infolist()
            if not 1 <= len(files) <= 750 or sum(f.file_size for f in files) > 128 * 1024**2:
                raise ValueError
            # The user can also import the original NSE UDiFF ZIP from their
            # browser without preparing a NiftyDesk pack or extracting files.
            raw = BHAV_FILE.fullmatch(files[0].filename) if len(files) == 1 else None
            if raw:
                iso = date.fromisoformat(raw[1]).isoformat()
                _check_import_date(iso)
                return {iso: front_reference(parse_nse(iso, content))}
            for info in files:
                match = re.fullmatch(
                    r"data/reference/([0-9]{4}-[0-9]{2}-[0-9]{2})\.json", info.filename
                )
                if not match or info.file_size > SAVE_LIMIT or info.flag_bits & 1:
                    raise ValueError
                iso = match[1]
                _check_import_date(iso)
                if iso in pending:
                    raise ValueError
                data = json.loads(archive.read(info))
                if isinstance(data, dict) and "version" not in data:
                    raise NSEError(
                        "This older pack can omit expiring contracts. Use a new reference pack or the original NSE bhavcopy ZIP."
                    )
                pending[iso] = front_reference(data, iso)
    except (*_INVALID_FILE, RuntimeError, RecursionError):
        raise NSEError(
            "Invalid NSE reference. Choose a trusted reference pack or NSE F&O bhavcopy ZIP."
        ) from None
    return pending


def import_pack(content: bytes, folder: Path, *, reconcile=None):
    if len(content) > PACK_LIMIT:
        raise NSEError("NSE reference ZIP exceeds 32 MiB.")
    pending = _read_pack(content)
    fresh = {}
    for iso, data in pending.items():
        current = cached_reference(folder, iso)
        if not current:
            fresh[iso] = data
        elif current != data:
            raise NSEError(f"The imported contracts conflict with the verified NSE cache for {iso}.")
    for iso, data in fresh.items():
        _save(folder, iso, data)
    saved = len(fresh)
    corrected = reconcile(pending) if reconcile else 0
    unit = "session" if corrected == 1 else "sessions"
    update = f" Corrected the front expiry on {corrected} saved {unit}." if corrected else ""
    span = (
        f"{len(pending)} NSE dates from {min(pending)} to {max(pending)}"
        if len(pending) > 1
        else f"1 NSE date ({min(pending)})"
    )
    return {
        "message": f"Verified {span}. Added {saved} to the local cache.{update} Sync missing derivatives to fetch prices."
    }
