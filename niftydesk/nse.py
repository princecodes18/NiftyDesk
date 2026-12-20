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
from datetime import date, datetime
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

import httpx

from . import legacy
from .dhan import DataError
from .domain import IST, Contract

ARCHIVES = (
    "https://nsearchives.nseindia.in/content/fo/",
    "https://nsearchives.nseindia.com/content/fo/",
    "https://archives.nseindia.com/content/fo/",
)
SAVE_LIMIT = 2 * 1024**2
PACK_LIMIT = 32 * 1024**2
# Version 1 intersected the session report with the post-close master. An
# expiring instrument may already have disappeared from the latter.
# Version 3 stores just the nearest call/put chain. Expiry-aware version 2
# packs remain usable after projecting their option rows.
REFERENCE_VERSION = 3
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


def _integer(value: str) -> int:
    number = float(value)
    if not number.is_integer():
        raise NSEError("Non-integral NSE strike or lot size.")
    return int(number)


def _join(iso: str, rows: list[dict], master: list[dict] | None = None):
    # The bhavcopy describes the actual trading date, including expiry day.
    # IDF rows only identify which option expiries are monthly. No futures
    # contract, tick schedule, price or volume is needed by the strategy.
    meta = {r["FinInstrmId"]: r for r in master or []}
    monthly = {r["FininstrmActlXpryDt"] or r["XpryDt"] for r in rows if r["FinInstrmTp"] == "IDF"}
    contracts, prices = [], {}
    for row in rows:
        if row["FinInstrmTp"] != "IDO":
            continue
        code = row["FinInstrmId"]
        ref = meta.get(code)
        expiry = row["FininstrmActlXpryDt"] or row["XpryDt"]
        if expiry < iso:
            raise NSEError("Invalid expiry in the NSE daily report.")
        if row["OptnTp"] not in ("CE", "PE"):
            raise NSEError("Invalid option type in the NSE daily report.")
        strike = _integer(row["StrkPric"])
        lot = _integer(row["NewBrdLotQty"])
        tick = 0.05
        if ref:
            if _integer(ref["NewBrdLotQty"]) != lot:
                raise NSEError("NSE reference files disagree on lot size.")
            if float(ref["BidIntrvl"]) / 100 != tick:
                raise NSEError("NSE reference files disagree on tick size.")
            if ref.get("OptnTp") and (
                ref["OptnTp"] != row["OptnTp"] or float(ref["StrkPric"]) != strike * 100
            ):
                raise NSEError("NSE reference files disagree on strike or option type.")
        item = Contract(
            row["OptnTp"],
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


def _fetch(client: httpx.Client, iso: str):
    name = filenames(iso)[0]
    label = "daily bhavcopy"
    failures = []
    for base in ARCHIVES:
        host = httpx.URL(base).host
        try:
            response = client.get(base + name)
            response.raise_for_status()
            return _rows(response.content, False, iso)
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


def front_reference(data: dict, expected_date: str | None = None):
    """Validate and normalize the same nearest chain for downloads, caches and packs."""
    iso = expected_date or data["date"]
    if date.fromisoformat(iso).isoformat() != iso:
        raise ValueError
    if not isinstance(data, dict) or data.get("date") != iso:
        raise ValueError
    if set(data) != {"version", "date", "contracts", "ranges"} or data["version"] not in (
        2,
        REFERENCE_VERSION,
    ):
        raise ValueError
    rows, prices = data["contracts"], data["ranges"]
    if not isinstance(rows, list) or not isinstance(prices, dict) or not 1 <= len(rows) <= 10000:
        raise ValueError
    seen, ids, kinds = set(), set(), set()
    selected = []
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError
        if data["version"] == 2 and row.get("kind") == "FUT":
            key = f"{row['expiry']}/FUT/0"
            if key in seen:
                raise ValueError
            seen.add(key)
            continue
        if row.get("margin"):
            raise ValueError
        c = Contract(**legacy.contract(row))
        if (
            c.kind not in {"CE", "PE"}
            or c.expiry < iso
            or type(c.strike) is not int
            or type(c.lot) is not int
            or c.tick != 0.05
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
        selected.append(c)
    if set(prices) != seen or kinds != {"CE", "PE"}:
        raise ValueError
    expiry = min(c.expiry for c in selected)
    selected = sorted((c for c in selected if c.expiry == expiry), key=lambda c: c.key)
    if {c.kind for c in selected} != {"CE", "PE"} or len({c.series for c in selected}) != 1:
        raise ValueError
    return {
        "date": iso,
        "version": REFERENCE_VERSION,
        "contracts": [asdict(c) for c in selected],
        "ranges": {c.key: prices[c.key] for c in selected},
    }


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
        return front_reference(json.loads(path.read_bytes()), iso)
    except (*_INVALID_FILE, RecursionError):
        return None


def reference(iso: str, folder: Path, offline_reason: str = ""):
    """The dated bhavcopy contains the listed strikes, expiries and actual lots."""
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
            rows = _fetch(client, iso)
        result = front_reference(_join(iso, rows))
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
    expiry = min(c["expiry"] for c in contracts)
    count = sum(c["expiry"] == expiry for c in contracts)
    return {
        "message": f"{source} for {iso} · {count} options expiring {expiry}. Dhan candle access is checked during sync."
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
        "message": f"Verified {span}. Added {saved} to the local cache.{update} Sync missing options to fetch prices."
    }
