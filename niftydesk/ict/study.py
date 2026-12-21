"""Prepare immutable evidence for V1, run the supplied evaluator and index the result."""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, datetime
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Literal

from ..domain import IST, Day, Settings, Strict
from ..ict_v1 import __version__, evaluation, inputs
from ..ict_v1.config import FREEZE_HASH, V1, config_hash, default_settings, digest
from ..market import Market, write_parquet
from . import premium_study
from .premium import MAX_LOTS, STRATEGY

SCHEMA = 1
PREFIX = "ict1-"
StrategyChoice = Literal[
    "ranked", "raid", "raid_premium", "raid_ladder", "pm_sweep", "open_reclaim", "compare", "diagnose"
]
Progress = Callable[[float, str], None]


class StudyError(ValueError):
    """Safe to surface to the dashboard without paths or provider payloads."""


def encode(value) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def fingerprint(path: Path) -> str:
    with path.open("rb") as src:
        return file_digest(src, "sha256").hexdigest()


def validate_request(
    strategy, source, start, end, settings, verified, mode="strict", daily_target=None
):
    if strategy not in (*V1.series, "compare", "diagnose", STRATEGY) or source not in (
        "market",
        "demo",
    ):
        raise StudyError("Choose an ICT V1 setup, comparison or index diagnostics.")
    if strategy == STRATEGY:
        if settings.max_lots > MAX_LOTS:
            raise StudyError("The raid premium study accepts up to six whole lots.")
        premium_study.protocol(settings, daily_target)
    elif daily_target is not None:
        raise StudyError("Choose the raid premium study for a daily profit target.")
    if mode != "strict":
        raise StudyError("ICT always suspends an unpriced holding. Exploratory exits are unavailable.")
    if type(verified) is not bool or (verified and (source != "market" or strategy == "diagnose")):
        raise StudyError("Contract verification is only for a local ICT option study.")
    if start > end or start < "2024-04-01":
        raise StudyError("Select ordered dates from 1 April 2024 onwards.")
    if source == "demo" and (start < V1.demo_start or end > V1.demo_end):
        raise StudyError("Synthetic sessions span 1 Dec 2024 to 30 Nov 2026.")
    if source == "market" and end >= datetime.now(IST).date().isoformat():
        raise StudyError("Use completed prior market sessions only.")
    if strategy != "compare" and any(
        getattr(settings, k) != getattr(default_settings(), k) for k in ("strike_steps", "min_edge")
    ):
        raise StudyError("Only the ranked reference accepts forecast and strike-range overrides.")


def _load_day(folder: Path, iso: str, checksum: str) -> Day:
    try:
        if date.fromisoformat(iso).isoformat() != iso:
            raise ValueError
        path = folder / "sessions" / f"{iso}.parquet"
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError
        # Use the pack's own content and candle validation, also on replay.
        day = inputs._validated_snapshot(path, checksum)
        if day.date != iso:
            raise ValueError
        return day
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        raise StudyError("Frozen session data is missing or damaged. Start a new study.") from exc


def _freeze(folder, market, source, start, end, verified, progress):
    """Copy the selected market generation or materialize the entire seeded tape first."""
    sessions = folder / "sessions"
    sessions.mkdir()
    if source == "demo":
        try:
            with inputs.open_source(start=start, end=end) as demo:
                dates = demo.dates
        except ValueError as exc:
            raise StudyError("Include at least one weekday in the synthetic range.") from exc
    else:
        files = market.active_snapshots(start, end)
        dates = tuple(files)
        if not dates:
            raise StudyError("No saved sessions in this date range. Import local candles first.")
    hashes = {}
    for i, iso in enumerate(dates, 1):
        progress(0.21 * (i - 1) / len(dates), f"Freezing {iso} · {i} of {len(dates)}")
        if date.fromisoformat(iso).isoformat() != iso:
            raise StudyError("A saved session has an invalid trading date.")
        dest = sessions / f"{iso}.parquet"
        if source == "demo":
            write_parquet(demo.get(iso), dest)
        else:
            shutil.copyfile(files[iso], dest)
        try:
            if inputs._snapshot_date(dest) != iso:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
            raise StudyError(f"Invalid saved candles for {iso}. Check the source session.") from exc
        hashes[iso] = fingerprint(dest)

    def read(iso):
        return _load_day(folder, iso, hashes[iso])

    if source == "demo":
        return replace(demo, get=read), hashes
    return inputs.Source(
        "private_snapshots", dates, digest(hashes), read, verified, False, start, end
    ), hashes


def _index(path: Path, report: dict, progress: Progress):
    """Split large bodies by strategy and date. The initial response has no row journals."""
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE events(setup TEXT, day TEXT, items TEXT, PRIMARY KEY(setup,day));
            CREATE TABLE decisions(account TEXT, day TEXT, items TEXT, PRIMARY KEY(account,day));
            CREATE TABLE trades(account TEXT, day TEXT, entry TEXT, kind TEXT, net REAL, fees REAL,
                                balance REAL, detail TEXT, PRIMARY KEY(account,day,entry));
        """)
        for name, diag in report["diagnostics"].items():
            grouped = defaultdict(list)
            for event in diag.pop("events"):
                grouped[event["date"]].append(event)
            diag["days"] = {}
            for iso, items in grouped.items():
                counts = Counter(e["kind"] for e in items)
                diag["days"][iso] = {
                    "events": len(items),
                    "rejections": counts["reject"],
                    "signals": counts["signal"],
                }
                db.execute("INSERT INTO events VALUES(?,?,?)", (name, iso, encode(items)))
        for i, (name, account) in enumerate(report["accounts"].items()):
            progress(0.91 + 0.07 * i / len(report["accounts"]), f"Indexing {name}")
            decisions = defaultdict(list)
            for item in account.pop("decisions"):
                decisions[item["date"]].append(item)
            db.executemany(
                "INSERT INTO decisions VALUES(?,?,?)",
                ((name, day, encode(items)) for day, items in decisions.items()),
            )
            balance = report["settings"]["capital"]
            for row in account.pop("trades"):
                balance = round(balance + row["net"], 2)
                db.execute(
                    "INSERT INTO trades VALUES(?,?,?,?,?,?,?,?)",
                    (
                        name,
                        row["date"],
                        row["entry_time"],
                        row["kind"],
                        row["net"],
                        row["fees"],
                        row.get("balance", balance),
                        encode(row),
                    ),
                )


def prepare(
    folder: Path,
    run_id: str,
    market: Market,
    source: str,
    start: str,
    end: str,
    settings: Settings,
    strategy: str,
    verified: bool,
    progress: Progress,
    daily_target: float | None = None,
):
    """Build a complete private study in a new staging directory. Never publish from here."""
    premium = strategy == STRATEGY
    tape, hashes = _freeze(folder, market, source, start, end, verified, progress)
    index = {d: i for i, d in enumerate(tape.dates, 1)}

    def read(iso):
        i = index[iso]
        progress(
            0.21 + (0.52 if premium else 0.66) * (i - 1) / len(index),
            f"Evaluating {iso} · {i} of {len(index)}",
        )
        day = tape.get(iso)
        if i == len(index) and strategy == "compare" and tape.allow_options:
            progress(0.87, "Evaluating independent benchmark accounts")
        return day

    report = evaluation.evaluate(
        replace(tape, get=read),
        strategy="raid" if premium else strategy if strategy in V1.series else None,
        settings=settings,
        signals_only=strategy == "diagnose",
        reconcile=strategy == "compare",
    )
    if premium:
        premium_study.augment(report, tape, settings, daily_target, progress)
    progress(0.90, "Saving decisions and closed trades")
    _index(folder / "journal.sqlite", report, progress)
    report.update(
        schema=SCHEMA,
        kind="ict_v1",
        id=run_id,
        strategy=strategy,
        input_source=report["source"],
        source=source,
        start=start,
        end=end,
        verified_contracts=verified,
        custom_settings=settings != default_settings(),
        settings_hash=digest(report["settings"]),
        snapshot_hash=digest(hashes),
        setup_hashes={s: config_hash(s, settings) for s in report["diagnostics"]},
        created_at=datetime.now(IST).isoformat(timespec="seconds"),
    )
    body = gzip.compress(
        encode({"summary": report, "sessions": hashes}).encode(), compresslevel=3, mtime=0
    )
    (folder / "study.json.gz").write_bytes(body)
    return {
        **{
            k: report[k]
            for k in (
                "id",
                "schema",
                "strategy",
                "source",
                "version",
                "start",
                "end",
                "status",
                "custom_settings",
                "created_at",
                "option_evaluation",
            )
        },
        "summary_sha": sha256(body).hexdigest(),
        "journal_sha": fingerprint(folder / "journal.sqlite"),
    }


class Filters(Strict):
    run_id: str
    account: str
    setup: str | None = None
    day: date | None = None
    kind: Literal["CE", "PE"] | None = None
    result: Literal["win", "loss", "flat"] | None = None
    phase: Literal["holdout", "prior"] | None = None


@dataclass
class Study:
    folder: Path
    summary: dict
    hashes: dict[str, str]
    account: str

    @classmethod
    def open(cls, folder: Path, meta: dict, account: str | None = None):
        try:
            if any(
                p.is_symlink() for p in (folder, folder / "study.json.gz", folder / "journal.sqlite")
            ):
                raise ValueError
            body = (folder / "study.json.gz").read_bytes()
            if (
                sha256(body).hexdigest() != meta["summary_sha"]
                or fingerprint(folder / "journal.sqlite") != meta["journal_sha"]
            ):
                raise ValueError
            raw = json.loads(gzip.decompress(body))
            info = raw["summary"]
            if (
                info["schema"] != SCHEMA
                or info["kind"] != "ict_v1"
                or info["version"] != __version__
                or info["freeze_hash"] != FREEZE_HASH
                or info["id"] != meta["id"]
                or info["settings_hash"] != digest(info["settings"])
                or info["snapshot_hash"] != digest(raw["sessions"])
            ):
                raise ValueError
            if info["strategy"] == STRATEGY:
                premium_study.validate_saved(info)
                if info["accounts"] and account is None:
                    account = premium_study.PRIMARY
            choices = info["accounts"] or info["diagnostics"]
            return cls(folder, info, raw["sessions"], account or next(iter(choices))).select(account)
        except StudyError:
            raise
        except (OSError, ValueError, TypeError, KeyError, StopIteration, EOFError) as exc:
            raise StudyError(
                "This ICT study is damaged or incompatible. Choose another saved run."
            ) from exc

    @property
    def id(self):
        return self.summary["id"]

    @property
    def setup(self):
        return self.account.split(".")[0]

    def select(self, account):
        key = account if account is not None else self.account
        if key not in (self.summary["accounts"] or self.summary["diagnostics"]):
            raise StudyError("Choose an account in this ICT study.")
        return replace(self, account=key)

    def assert_current(self, run_id, account):
        if (run_id, account) != (self.id, self.account):
            raise StudyError("The selected run or account changed. Refresh before continuing.")

    def day(self, iso):
        return _load_day(self.folder, iso, self.hashes[iso])

    def _query(self, sql, params=()):
        try:
            uri = (self.folder / "journal.sqlite").as_uri() + "?mode=ro&immutable=1"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                return db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StudyError(
                "Saved ICT journal unavailable. Reopen the study or run it again."
            ) from exc

    def journal(self, filters: Filters, offset=0, limit=None):
        self.assert_current(filters.run_id, filters.account)
        terms = ["account=?"]
        args = [self.account]
        if filters.setup and self.setup != filters.setup:
            raise StudyError("Selected setup and account do not match.")
        if filters.day:
            terms.append("day=?")
            args.append(filters.day.isoformat())
        if filters.kind:
            terms.append("kind=?")
            args.append(filters.kind)
        if filters.result:
            terms.append({"win": "net>0", "loss": "net<0", "flat": "net=0"}[filters.result])
        if filters.phase:
            if not self.summary["full_chronology"]:
                raise StudyError("There is no separate holdout for this study.")
            terms.append("day>=?" if filters.phase == "holdout" else "day<?")
            args.append(self.summary["folds"][-1]["test_start"])
        query = " FROM trades WHERE " + " AND ".join(terms)
        n, net, fees = self._query("SELECT count(*),sum(net),sum(fees)" + query, args)[0]
        rows = self._query(
            "SELECT detail,balance" + query + " ORDER BY day DESC,entry DESC LIMIT ? OFFSET ?",
            [*args, limit if limit is not None else -1, offset],
        )
        return {
            "run_id": self.id,
            "account": self.account,
            "count": n,
            "net": round(net or 0, 2),
            "fees": round(fees or 0, 2),
            "rows": [{**json.loads(t), "balance": balance} for t, balance in rows],
        }

    def trace(self, iso: str):
        if iso not in self.summary["test_dates"]:
            raise StudyError("Choose a date in this study's evaluation period.")
        events = self._query("SELECT items FROM events WHERE setup=? AND day=?", (self.setup, iso))
        decisions = self._query(
            "SELECT items FROM decisions WHERE account=? AND day=?", (self.account, iso)
        )
        trades = self._query(
            "SELECT detail,balance FROM trades WHERE account=? AND day=? ORDER BY entry",
            (self.account, iso),
        )
        acct = self.summary["accounts"].get(self.account)
        return {
            "run_id": self.id,
            "account": self.account,
            "date": iso,
            "config_hash": acct["config_hash"] if acct else self.summary["setup_hashes"][self.setup],
            "events": json.loads(events[0][0]) if events else [],
            "decisions": json.loads(decisions[0][0]) if decisions else [],
            "trades": [{**json.loads(t), "balance": balance} for t, balance in trades],
            "unresolved": [u for u in acct["unresolved"] if u["date"] <= iso] if acct else [],
            "closing": next(c for c in acct["curve"] if c["date"] == iso) if acct else None,
        }
