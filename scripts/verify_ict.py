"""Compare a fresh dashboard study to an independently generated V1 CLI comparison."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from niftydesk.app import create_app
from niftydesk.ict_v1.config import default_settings

CSV_FIELDS = [
    "run_id",
    "account",
    "strategy",
    "version",
    "source",
    "config_hash",
    "input_hash",
    "date",
    "holdout",
    "symbol",
    "contract",
    "kind",
    "expiry",
    "strike",
    "lot",
    "qty",
    "entry_time",
    "exit_time",
    "entry",
    "stop",
    "exit",
    "gross",
    "fees",
    "slippage",
    "net",
    "balance",
    "risk",
    "required",
    "reason",
    "signal",
    "decision",
    "entry_reference",
    "exit_reference",
    "exits",
    "index_levels",
    "evidence",
    "brokerage",
    "exchange_ipft",
    "gst",
    "sebi",
    "stamp",
    "stt",
]


def verify_export(response, run_id, expected, name):
    """Verify every exported cell, including the derived balances of the reference accounts."""
    reader = csv.DictReader(io.StringIO(response.text))
    assert reader.fieldnames == CSV_FIELDS
    rows = list(reader)
    account = expected["accounts"][name]
    previous = expected["settings"]["capital"]
    for trade, row in zip(account["trades"], reversed(rows), strict=True):
        previous = round(previous + trade["net"], 2)
        assert trade.get("balance", previous) == previous
        values = {
            **trade,
            **trade["charges"],
            "run_id": run_id,
            "account": name,
            "strategy": name.partition(".")[0],
            "version": expected["version"],
            "source": "demo",
            "config_hash": account["config_hash"],
            "input_hash": expected["input_hash"],
            "strike": trade["contract"].rsplit("/", 1)[1],
            "balance": previous,
        }
        assert len(row) == len(CSV_FIELDS)
        for key in CSV_FIELDS:
            value = values.get(key)
            if isinstance(value, (dict, list)):
                assert json.loads(row[key]) == value, (name, key)
            else:
                assert row[key] == ("" if value is None else str(value)), (name, key)
    return len(rows)


def verify(home: Path, reference: Path):
    if any(home.iterdir()):
        raise ValueError("Verification requires an empty temporary application home.")
    expected = json.loads((reference / "study.json").read_text(encoding="utf-8"))
    assert expected["synthetic"] and expected["reconciled_account_sessions"] > 0
    with TestClient(
        create_app(home), base_url="http://127.0.0.1:4137", headers={"X-NiftyDesk": "1"}
    ) as client:
        client.post(
            "/api/research",
            json={
                "source": "demo",
                "strategy": "compare",
                "start": expected["requested"][0],
                "end": expected["requested"][1],
                "settings": default_settings().model_dump(),
            },
        ).raise_for_status()
        rt = client.app.state.runtime
        rt.task.join(600)
        assert rt.job["status"] == "complete", rt.job
        report = client.get("/api/report").raise_for_status().json()
        assert report["kind"] == "ict_v1" and report["strategy"] == "compare"
        assert set(report["accounts"]) == set(expected["accounts"])
        assert set(report["diagnostics"]) == set(expected["diagnostics"])
        for k, v in expected.items():
            if k not in ("accounts", "diagnostics"):
                assert report["input_source" if k == "source" else k] == v, k
        checked = 0
        with closing(sqlite3.connect(rt.ict.study.folder / "journal.sqlite")) as db:
            for key, diag in expected["diagnostics"].items():
                rows = db.execute("SELECT items FROM events WHERE setup=? ORDER BY day", (key,))
                events = [e for row in rows for e in json.loads(row[0])]
                saved = report["diagnostics"][key]
                assert "events" not in saved
                assert {**{k: v for k, v in saved.items() if k != "days"}, "events": events} == diag, (
                    key
                )
            for key, book in expected["accounts"].items():
                rows = db.execute("SELECT items FROM decisions WHERE account=? ORDER BY day", (key,))
                decisions = [d for row in rows for d in json.loads(row[0])]
                rows = db.execute(
                    "SELECT detail FROM trades WHERE account=? ORDER BY day,entry", (key,)
                )
                trades = [json.loads(row[0]) for row in rows]
                saved = report["accounts"][key]
                assert not {"decisions", "trades"}.intersection(saved)
                assert {**saved, "decisions": decisions, "trades": trades} == book, key
                checked += len(trades)
                print(key, book["all"]["closed"], book["all"]["metrics"]["net"])
        for name in expected["accounts"]:
            client.post("/api/select", json={"id": report["id"], "account": name}).raise_for_status()
            args = {"run_id": report["id"], "account": name}
            result = client.get("/api/ict/journal", params=args).raise_for_status().json()
            assert result["count"] == len(expected["accounts"][name]["trades"])
            csv_response = client.get("/api/ict/trades.csv", params=args).raise_for_status()
            assert verify_export(csv_response, report["id"], expected, name) == result["count"]
        print(
            "All dashboard accounts, settings, metrics, dated events, decisions and curves match the CLI."
        )
        print(f"Verified {checked:,} stored and exported trades including repeated variants.")
        print(f"Verified all {len(CSV_FIELDS)} CSV columns for all accounts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Output folder from ICT V1 compare --reconcile")
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("DHAN_"):
            del os.environ[key]
    with TemporaryDirectory(prefix="ict-check-") as folder:
        verify(Path(folder), args.reference)
