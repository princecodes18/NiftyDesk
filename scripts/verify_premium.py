"""Replay and reconcile a saved premium study without opening the application or changing it."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from niftydesk.domain import Day
from niftydesk.ict.api import trades_csv
from niftydesk.ict.playback import Playback
from niftydesk.ict.premium import STRATEGY
from niftydesk.ict.study import PREFIX, Filters, Study


@dataclass
class Reader(Study):
    """Keep only the current session and three frozen prior sessions in memory."""

    read: Callable[[str], Day]

    def day(self, iso):
        return self.read(iso)


def read_only(home: Path, key: str | None = None):
    root = home.resolve() / "ict-v1"
    uri = (root / "index.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if key is None:
            row = db.execute("SELECT run FROM active WHERE slot=1").fetchone()
            if not row:
                raise ValueError("Choose a saved premium study, or supply --run.")
            key = row[0]
        if not re.fullmatch(PREFIX + r"[a-f0-9]{32}", key):
            raise ValueError("Use the full run ID in Saved inputs and fingerprints.")
        row = db.execute("SELECT meta FROM studies WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("Unknown run ID.")
        meta = json.loads(row[0])
    study = Study.open(root / key, meta)
    if (
        study.id != key
        or study.summary["strategy"] != STRATEGY
        or not study.summary["option_evaluation"]
    ):
        raise ValueError("Select a priced raid premium study.")
    return Reader(
        study.folder, study.summary, study.hashes, study.account, lru_cache(maxsize=4)(study.day)
    )


def check_export(book, day=None):
    """Reconcile every CSV cell with the saved ledger, even for filtered dates."""
    key = book.account
    filters = Filters(run_id=book.id, account=key, day=day)
    export = trades_csv(book, filters)
    reader = csv.DictReader(io.StringIO(export.body.decode("utf-8-sig")))
    columns = reader.fieldnames or []
    required = {
        "run_id",
        "account",
        "policy_hash",
        "config_hash",
        "input_hash",
        "date",
        "contract",
        "qty",
        "entry",
        "exit",
        "net",
        "balance",
        "fees",
        "brokerage",
        "entry_time",
        "exit_time",
        "daily_target",
        "partial",
        "trail_moves",
        "final_exit",
        "final_qty",
        "active_stop",
    }
    if len(columns) != len(set(columns)) or not required.issubset(columns):
        raise ValueError("CSV is missing required fields or has duplicate columns.")
    rows = list(reader)
    saved = book.summary["accounts"][key]
    spec = book.summary["premium"]["policies"][key]
    ledger = book.journal(filters)["rows"]
    for trade, line in zip(ledger, rows, strict=True):
        expected = {
            **trade,
            **trade["charges"],
            "strike": trade["contract"].rsplit("/", 1)[1],
            "daily_target": spec["daily_target"],
            "policy_hash": saved["policy_hash"],
            "run_id": book.id,
            "account": key,
            "strategy": book.setup,
            "config_hash": saved["config_hash"],
            "source": book.summary["source"],
            "version": book.summary["version"],
            "input_hash": book.summary["input_hash"],
        }
        for field, value in line.items():
            original = expected.get(field)
            if isinstance(original, (list, dict)):
                matches = json.loads(value) == original
            else:
                matches = value == ("" if original is None else str(original))
            if not field or not matches:
                raise ValueError(f"The {field} field differs from the saved ledger in {key}.")
    if not day and saved["all"]["metrics"]:
        net = round(sum(float(r["net"]) for r in rows), 2)
        if net != saved["all"]["metrics"]["net"] or len(rows) != saved["all"]["closed"]:
            raise ValueError("CSV does not reconcile to the account.")
    return len(rows)


def verify(study, account=None, day=None, *, verbose=True, csv_only=False):
    dates = study.summary["test_dates"]
    if day:
        if day not in dates:
            raise ValueError("Choose a date in this study's evaluation window.")
        dates = [day]
    accounts = [account] if account else study.summary["accounts"]
    books = {name: study.select(name) for name in accounts}
    totals = Counter()
    restored = set()
    if csv_only:
        return {"exported": sum(check_export(book, day) for book in books.values())}
    for iso in dates:
        for key, book in books.items():
            player = Playback(book, iso, 30, False)
            for _ in range(player.cutoff):
                player.advance()
                session = player.replay.session
                # Exercise each state once per account including a partial
                # position and a locked session, when these exist in this tape.
                states = {
                    "waiting": getattr(session, "waiting", None),
                    "partial": getattr(session, "partial", None),
                    "holding": session.order,
                    "profit_lock": getattr(session, "lock", None),
                    "unresolved": session.account.unresolved,
                }
                for kind, active in states.items():
                    if not active or (key, kind) in restored:
                        continue
                    proof = json.loads(json.dumps(player.checkpoint()))
                    replica = Playback.restore(book, proof)
                    if replica.view() != player.view():
                        raise ValueError(f"Checkpoint diverged on {iso} in {key} during {kind}.")
                    restored.add((key, kind))
                    totals[kind] += 1
                    player = replica
            # advance() reconciles the entire event, decision and accounting trace at cutoff.
            if player.status not in ("finished", "incomplete"):
                raise ValueError("Replay stopped before the scheduled close.")
            totals["sessions"] += 1
            totals["minutes"] += player.minute
            totals["closed"] += len(player.replay.session.account.trades)
        if verbose and (iso == dates[0] or totals["sessions"] % (30 * len(books)) == 0):
            print(f"Through {iso} · {totals['sessions']:,} account sessions checked", flush=True)

    totals["exported"] = sum(check_export(book, day) for book in books.values())
    if totals["exported"] != totals["closed"]:
        raise ValueError("Exported and replayed closures differ.")
    return dict(totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--home", type=Path, required=True, help="Data directory with saved ICT studies"
    )
    parser.add_argument("--run", help="Full study ID, default is the selected study")
    parser.add_argument("--account", help="Optional execution key, e.g. raid.trail_lock")
    parser.add_argument("--date", help="Optional evaluation date, YYYY-MM-DD")
    parser.add_argument(
        "--csv-only", action="store_true", help="Check the journal export without replaying candles"
    )
    args = parser.parse_args()
    try:
        study = read_only(args.home, args.run)
        print(json.dumps(verify(study, args.account, args.date, csv_only=args.csv_only), indent=2))
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
