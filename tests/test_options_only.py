"""The options-only app can reuse local prices and results from mixed installations."""

import csv
import gzip
import json
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from niftydesk.app import create_app
from niftydesk.backtest import MIN_SAMPLES, Ledger, Models
from niftydesk.demo import synthetic_day
from niftydesk.domain import KINDS, C, Contract, Day, Settings, blank
from niftydesk.feed import LiveTape
from niftydesk.market import CSV_COLUMNS, Market
from niftydesk.runtime import Runtime, has_position
from niftydesk.strategy import FEATURES

DAY = "2026-04-02"
LEGACY_LIMITS = {"future_stop_pct": 0.2, "margin_pct": 20}


def test_mixed_csv_filters_before_constructing_sessions(tmp_path):
    market = Market(tmp_path)
    path = tmp_path / "legacy.csv"
    columns = CSV_COLUMNS.copy()
    columns.insert(columns.index("session_close"), "margin")
    retired = {"timestamp": "2026-04-01 09:15", "kind": "FUT", "margin": 175000}
    index = {
        "timestamp": DAY + " 09:15",
        "kind": "INDEX",
        "open": 23000,
        "high": 23001,
        "low": 22999,
        "close": 23000,
        "volume": 0,
    }
    option = {
        "timestamp": DAY + " 09:15",
        "kind": "CE",
        "expiry": "2026-04-07",
        "strike": 23000,
        "series": "W",
        "lot_size": 65,
        "tick_size": 0.05,
        "open": 101,
        "high": 102,
        "low": 100,
        "close": 101,
        "volume": 65,
    }

    def write(rows):
        with path.open("w", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        return market.import_csv(path)

    with pytest.raises(ValueError, match="No NIFTY index, call or put"):
        write([retired])
    assert not market.overview()
    assert write([retired, index, {**retired, "timestamp": index["timestamp"]}, option]) == (1, 2)
    assert [session["date"] for session in market.overview()] == [DAY]
    assert market.overview()[0]["bars"] == {"INDEX": 1, "CE": 1, "PE": 0}
    assert set(market.get(DAY).contracts) == {"INDEX", "2026-04-07/CE/23000"}
    with pytest.raises(ValueError, match="Use INDEX"):
        write([{**index, "kind": "OTHER"}])


def test_old_parquet_contract_ids_and_snapshot_preservation(tmp_path):
    market = Market(tmp_path)
    day = Day(DAY)
    day.index[0] = [23000, 23001, 22999, 23000, 0, 0]
    for kind, price in (("CE", 97), ("PE", 87)):
        bars = blank()
        bars[0] = [price, price, price, price, 65, 400]
        day.add(Contract(kind, "2026-04-07", 23000, 65, 0.05, "W"), bars)
    market.save([day])
    original = next(market.folder.glob("*.parquet"))
    table = pq.read_table(original)
    meta = json.loads(table.schema.metadata[b"session"])
    # A non-option row in the middle of the old catalogue must not shift CE and PE prices.
    for item in meta["contracts"]:
        item["margin"] = 0
    meta["contracts"].insert(
        1,
        {
            "kind": "FUT",
            "lot": 65,
            "tick": 0.1,
            "strike": 0,
            "expiry": "2026-04-28",
            "series": "M",
            "security_id": "777",
            "margin": 180000,
        },
    )
    meta["notes"] = [
        "FUT has 1 of 366 priced minutes.",
        "FUT: unavailable",
        "CE has 1 of 366 priced minutes.",
        "Dhan sync v2 • Futures,Options • depth 1",
    ]
    table = table.take([0, 0, 1, 2]).set_column(0, "contract", pa.array(range(4), pa.int32()))
    pq.write_table(table.replace_schema_metadata({"session": json.dumps(meta)}), original)
    raw = original.read_bytes()
    stats = market.overview()[0]
    stats["notes"] = meta["notes"]
    stats["bars"]["FUT"] = stats["priced"]["FUT"] = 1
    with closing(market.connection()) as db, db:
        db.execute("UPDATE sessions SET stats=?", (json.dumps(stats),))
        db.execute(
            "INSERT INTO sessions VALUES (?,?,?)",
            (
                "2026-04-01",
                "unused.parquet",
                json.dumps({"date": "2026-04-01", "bars": {"FUT": 1}}),
            ),
        )
    (row,) = market.overview()
    assert set(row["priced"]) == set(row["bars"]) == set(KINDS)
    assert row["notes"] == ["CE has 1 of 366 priced minutes.", "Dhan sync v3 • Options • depth 1"]
    restored = market.get(DAY)
    assert restored.notes == row["notes"]
    assert set(restored.contracts) == set(day.contracts)
    for key in day.bars:
        np.testing.assert_equal(day.bars[key], restored.bars[key])
    restored.bars["2026-04-07/PE/23000"][0, C] = 88
    market.save([restored])
    with closing(market.connection()) as db:
        assert db.execute("SELECT snapshot FROM legacy_sessions").fetchone() == (original.name,)
    assert original.read_bytes() == raw
    assert market.get(DAY).bars["2026-04-07/PE/23000"][0, C] == 88


def test_old_report_and_model_are_option_only_on_every_api_route(tmp_path):
    rt = Runtime(tmp_path)
    report = rt.report
    report.pop("mode")  # Saved before the two backtest modes were introduced.
    opts = report["accounts"]["Options"]
    report["accounts"]["Futures"] = {"trades": [{"symbol": "NIFTY FUT"}]}
    report["settings"].update(LEGACY_LIMITS)
    report["features"][report["features"].index("premium")] = "premium_or_basis"
    for fold in report["folds"]:
        fold["samples"]["Futures"] = 111
    for row in report["coverage"]:
        row["bars"]["FUT"] = row["priced"]["FUT"] = 0
        row["notes"] = ["No verified FUT candles."]
    selected = "a" * 32
    folder = rt.folder(selected)
    folder.mkdir()
    payload = gzip.compress(json.dumps(report).encode(), compresslevel=1)
    (folder / "report.json.gz").write_bytes(payload)
    # A legacy matrix with an unusable width must never reach fit() or predict().
    data = np.ones((MIN_SAMPLES, len(FEATURES) + 1))
    np.savez(folder / "replay.npz", Options=data, Futures=np.ones((MIN_SAMPLES, 1)))
    rt.write("current", selected)
    rt.write("settings", {**LEGACY_LIMITS, "daily_loss": 8500})
    rt.stop()

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:4137") as client:
        for encoding in ("gzip", "identity"):
            response = client.get("/api/report", headers={"Accept-Encoding": encoding})
            assert response.headers["x-run"] == selected
            assert "FUT" not in response.text and "Futures" not in response.text
            view = response.json()
            assert view["accounts"] == {"Options": opts}
            assert view["mode"] == "strict"
            assert view["features"] == list(FEATURES)
            assert view["settings"] == Settings().model_dump()
        assert client.get("/api/state").json()["settings"] == Settings(daily_loss=8500).model_dump()
        journal = list(csv.DictReader(client.get("/api/trades.csv").text.splitlines()))
        assert len(journal) == len(opts["trades"])
        assert {t["book"] for t in journal} == {"Options"}
        models = Models.read(folder / "replay.npz")
        assert models.sizes == {"Options": MIN_SAMPLES}
        assert set(models.models) == {"Options"}
        assert (folder / "report.json.gz").read_bytes() == payload
    with pytest.raises(ValueError, match="options account"):
        Ledger("Futures", Settings())


def test_old_open_orders_and_journal_keep_only_option_state(tmp_path):
    rt = Runtime(tmp_path)
    rt.start_replay("2026-11-30", 1, True)
    for _ in range(19):
        rt.control("step")
    rt.stop()
    prior = rt.session
    option = prior["books"]["Options"]
    assert option["order"]
    prior["settings"].update(LEGACY_LIMITS)
    option["order"]["contract"]["margin"] = 0
    option["blocked"] = True
    prior["books"]["Futures"] = {**deepcopy(option), "net": -32000}
    prior["books"]["Futures"]["order"]["contract"]["kind"] = "FUT"
    prior["signals"].append({"book": "Futures", "symbol": "NIFTY FUT"})
    prior["trades"].append({"book": "Futures", "net": -32000})
    rt.write("paper", prior)
    reopened = Runtime(tmp_path)
    assert has_position(reopened.session)
    assert set(reopened.session["books"]) == {"Options"}
    assert "margin" not in reopened.session["books"]["Options"]["order"]["contract"]
    assert reopened.session["books"]["Options"]["blocked"]
    assert reopened.session["books"]["Options"]["net"] == option["net"]
    assert "Futures" not in json.dumps(reopened.state())
    reopened.control("flatten")
    assert not has_position(reopened.session)
    trades = reopened.paper_history()[0]["trades"]
    assert len(trades) == 1 and trades[0]["book"] == "Options"
    with closing(reopened.db()) as db:
        original = db.execute("SELECT snapshot FROM legacy_paper WHERE id=?", (prior["id"],)).fetchone()
    assert json.loads(original[0]) == prior
    reopened.stop()


def test_live_subscriptions_and_demo_exclude_non_options():
    day = Day(DAY)
    for sid, kind in enumerate(("CE", "PE"), start=100):
        day.add(Contract(kind, "2026-04-07", 23000, 65, 0.05, "W", str(sid)))
        day.add(Contract(kind, "2026-04-28", 23000, 65, 0.05, "M", str(sid + 10)))
    tape = LiveTape(day, Settings())
    messages = []

    class Socket:
        def send(self, body):
            messages.append(json.loads(body))

    tape.subscribe(Socket())
    assert [q["RequestCode"] for q in messages] == [15, 21]
    assert messages[0]["InstrumentList"] == [{"ExchangeSegment": "IDX_I", "SecurityId": "13"}]
    assert {item["SecurityId"] for item in messages[1]["InstrumentList"]} == {"100", "101"}
    assert {c.kind for c in synthetic_day(DAY).contracts.values()} == {"INDEX", "CE", "PE"}
    assert all("margin" not in asdict(c) for c in day.contracts.values())
