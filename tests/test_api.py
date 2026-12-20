"""HTTP integration with local fixtures. These tests must never access a broker."""

import csv
import io
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from niftydesk.app import create_app
from niftydesk.demo import dates, synthetic_day
from niftydesk.domain import Settings, clock, minute_of
from niftydesk.market import CSV_COLUMNS
from niftydesk.runtime import Runtime

HEADERS = {"X-NiftyDesk": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    with TestClient(create_app(tmp_path), headers=HEADERS, base_url="http://127.0.0.1:4137") as test:
        yield test


def wait_job(c):
    for _ in range(300):
        status = c.get("/api/state").json()["job"]
        if status["status"] != "running":
            return status
        time.sleep(0.08)
    pytest.fail("Job timed out")


def test_local_protection_and_safe_configuration(client, monkeypatch):
    s = client.get("/api/state").json()
    assert s["run_id"] == "demo" and s["dhan_configured"] is False
    assert client.get("/api/state", headers={"Host": "example.com"}).status_code == 403
    assert client.post("/api/cancel", headers={"Origin": "https://example.com"}).status_code == 403
    assert client.post("/api/cancel", headers={"X-NiftyDesk": ""}).status_code == 403
    assert client.post("/api/settings", json={"per_trade": 12000}).status_code == 422
    assert client.post("/api/settings", json={"broker_token": "test"}).status_code == 422
    assert client.post("/api/stream").status_code == 400
    assert client.post("/api/check").status_code == 400
    assert client.post("/api/select", json={"id": "../bad"}).status_code == 400
    assert client.post("/api/control", json={"action": "place_order"}).status_code == 422
    monkeypatch.setenv("DHAN_CLIENT_ID", "placeholder")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "privatefixture")
    assert client.post("/api/stream").status_code == 400
    state = client.get("/api/state").text
    assert "privatefixture" not in state and "placeholder" not in state
    assert set(client.app.openapi()["paths"]).isdisjoint({"/api/order", "/api/orders", "/api/trade"})


def test_demo_reports_and_downloads(client):
    r = client.get("/api/report")
    assert r.headers["x-run"] == "demo"
    report = r.json()
    assert report["full"] and len(report["folds"]) == 10
    assert set(report["accounts"]) == {"Options"}
    assert all(set(fold["samples"]) == {"Options"} for fold in report["folds"])
    assert all(set(row["bars"]) == {"INDEX", "CE", "PE"} for row in report["coverage"])
    assert "FUT" not in r.text and "Futures" not in r.text
    assert client.get("/api/trades.csv?book=Futures").status_code == 422
    assert all(group["metrics"]["trades"] > 0 for group in report["shadows"].values())
    trades = report["accounts"]["Options"]["trades"]
    assert {t["kind"] for t in trades} == {"CE", "PE"}
    assert all(t["side"] == "Long" and t["qty"] == t["lot"] and t["risk"] <= 5000 for t in trades)
    assert {t["expiry_day"] for t in trades} == {True, False}
    assert {t["series"] for t in trades} == {"W", "M"}
    data = client.get("/api/trades.csv?scope=model&book=Options")
    assert "attachment" in data.headers["content-disposition"]
    records = list(csv.DictReader(io.StringIO(data.text)))
    assert len(records) == len(trades)
    assert float(records[0]["net"]) == trades[0]["net"]
    assert client.get("/api/template.csv").text.strip().split(",") == CSV_COLUMNS


def test_no_futures_requests_or_settings(client):
    payload = {"start": "2026-10-01", "end": "2026-10-02"}
    for products in [["Futures"], ["Futures", "Options"], []]:
        assert client.post("/api/sync", json={**payload, "products": products}).status_code == 422
    for field in ("margin_pct", "future_stop_pct"):
        assert client.post("/api/settings", json={field: 10}).status_code == 422
    assert "margin" not in client.get("/api/template.csv").text


def test_settings_and_research_jobs_persist(tmp_path, client):
    settings = Settings(per_trade=2450, daily_loss=4300)
    assert client.post("/api/settings", json=settings.model_dump()).status_code == 200
    payload = {
        "source": "demo",
        "start": "2026-09-01",
        "end": "2026-09-28",
        "settings": settings.model_dump(),
    }
    assert client.post("/api/research", json=payload).status_code == 200
    assert wait_job(client)["status"] == "complete"
    report = client.get("/api/report").json()
    assert report["settings"] == settings.model_dump() and not report["full"]
    assert report["mode"] == "strict"
    runs = client.get("/api/runs").json()
    assert len(runs) == 2 and all(run["mode"] == "strict" for run in runs)
    selected = Runtime(tmp_path)
    assert selected.settings == settings and selected.current == runs[0]["id"]
    assert client.post("/api/select", json={"id": "demo"}).status_code == 200
    assert client.get("/api/report").json()["full"]
    assert client.post("/api/select", json={"id": runs[0]["id"]}).status_code == 200
    assert client.post("/api/replay", json={"date_iso": "2026-09-01"}).status_code == 400
    assert client.post("/api/replay", json={"speed": 1}).status_code == 200
    assert client.post("/api/control", json={"action": "pause"}).json()["paper"]["status"] == "paused"
    prior = client.get("/api/state").json()["paper"]["minute"]
    stepped = client.post("/api/control", json={"action": "step"}).json()
    assert stepped["paper"]["minute"] == prior + 1
    assert len(client.get("/api/paper-history").json()) == 1


def test_async_import_and_cancel(client, tmp_path):
    header = ",".join(CSV_COLUMNS)
    csv_data = header + "\n2026-04-02 09:15,INDEX,,,,,,22700,22712,22699,22711,0,,,\n"
    assert client.post("/api/import", files={"file": ("a.csv", csv_data)}).status_code == 200
    assert wait_job(client)["status"] == "complete"
    assert client.get("/api/market").json()[0]["bars"]["INDEX"] == 1
    assert not list(tmp_path.glob("upload-*"))
    assert client.post("/api/import", files={"file": ("data.csv", "invalid")}).status_code == 200
    assert wait_job(client)["status"] == "error"
    assert client.post("/api/import", files={"file": ("data.txt", "text")}).status_code == 400
    job = client.post(
        "/api/research",
        json={"source": "demo", "start": "2024-12-01", "end": "2026-11-30", "settings": {}},
    )
    assert job.status_code == 200
    assert client.post("/api/cancel").status_code == 200
    assert wait_job(client)["status"] == "cancelled"
    assert client.get("/api/state").json()["run_id"] == "demo"


def test_backtest_modes_on_the_same_missing_candle_and_frozen_replay(tmp_path, client):
    """Remove one real fill-path candle in a deterministic synthetic market import."""
    rt = client.app.state.runtime
    sessions = list(dates())[:12]
    rt.market.save(synthetic_day(iso) for iso in sessions)
    params = {"source": "market", "start": sessions[0], "end": sessions[-1], "settings": {}}
    assert client.post("/api/research", json={**params, "mode": "ignore"}).status_code == 422
    assert client.post("/api/settings", json={"mode": "exploratory"}).status_code == 422

    def simulate(**extra):
        client.post("/api/research", json={**params, **extra}).raise_for_status()
        job = wait_job(client)
        assert job["status"] == "complete", job
        return rt.current, client.get("/api/report").json()

    _, control = simulate()
    assert control["mode"] == "strict" and not control["full"]
    assert not list(csv.DictReader(client.get("/api/gaps.csv").text.splitlines()))
    trade = next(
        t for t in control["accounts"]["Options"]["trades"] if t["exit_time"] > t["entry_time"]
    )
    iso = trade["date"]
    minute = minute_of(trade["entry_time"]) + 1
    day = rt.market.get(iso)
    day.bars[trade["contract"]][minute] = np.nan
    rt.market.save([day])

    strict_id, strict = simulate()
    explore_id, explore = simulate(mode="exploratory")
    assert strict["folds"] == explore["folds"] == control["folds"]
    assert strict["coverage"] == explore["coverage"]
    assert not explore["full"] and explore["mode"] == "exploratory"
    a, b = (r["accounts"]["Options"] for r in (strict, explore))
    (gap,) = b["metrics"]["excluded"]
    assert gap["gap_time"] == clock(minute) and gap["contract"] == trade["contract"]
    assert not gap["holdout"] and b["holdout"] is None
    assert a["metrics"]["unresolved"] == [gap] and not b["metrics"]["unresolved"]
    assert a["trades"] == b["trades"][: len(a["trades"])]
    assert any(t["date"] > iso for t in b["trades"])
    assert not any(t["date"] == iso and t["entry_time"] >= gap["time"] for t in b["trades"])
    for matrix in ("replay.npz", "forward.npz"):
        with np.load(rt.folder(strict_id) / matrix) as x, np.load(rt.folder(explore_id) / matrix) as y:
            np.testing.assert_array_equal(x["Options"], y["Options"])

    runs = client.get("/api/runs").json()
    assert runs[0]["mode"] == "exploratory" and runs[0]["excluded"] == 1
    assert runs[1]["mode"] == "strict" and runs[1]["suspended"]
    assert client.get("/api/gaps.csv", params={"run_id": strict_id}).status_code == 400
    response = client.get("/api/gaps.csv", params={"run_id": explore_id})
    assert "nifty-exploratory-gaps.csv" in response.headers["content-disposition"]
    rows = list(csv.DictReader(response.text.splitlines()))
    (ml,) = [row for row in rows if row["simulation"] == "ML model"]
    assert ml["backtest_mode"] == "exploratory" and ml["status"] == "excluded"
    assert ml["symbol"] == gap["symbol"] and ml["entry_time"] == gap["time"]
    assert ml["gap_time"] == clock(minute) and ml["reason"] == "Missing candle"
    assert {"net", "fees", "exit"}.isdisjoint(ml)
    journal = list(csv.DictReader(client.get("/api/trades.csv").text.splitlines()))
    assert all(t["backtest_mode"] == "exploratory" for t in journal)
    assert len(journal) == b["metrics"]["trades"]
    assert round(sum(float(t["net"]) for t in journal), 2) == b["metrics"]["net"]
    client.post("/api/select", json={"id": strict_id}).raise_for_status()
    strict_rows = list(csv.DictReader(client.get("/api/gaps.csv").text.splitlines()))
    assert all(row["status"] == "unresolved" for row in strict_rows)
    assert strict_rows[0]["backtest_mode"] == "strict"
    client.post("/api/select", json={"id": explore_id}).raise_for_status()

    # Repair the imported session. The selected report and its frozen replay keep the old gap.
    rt.market.save([synthetic_day(iso)])
    saved = Runtime(tmp_path)
    try:
        assert saved.current == explore_id and saved.report == explore
        saved.start_replay(iso, 1, True)
        for _ in range(saved.session["cutoff"] + 1):
            saved.engine.step()
        assert saved.session["status"] == "finished"
        assert saved.session["excluded"] == [{k: v for k, v in gap.items() if k != "holdout"}]
        assert saved.session["books"]["Options"]["blocked"]
        assert saved.engine.view()["books"]["Options"]["balance"] == next(
            d["equity"] for d in b["curve"] if d["date"] == iso
        )
        saved.persist_session()
        previous = client.get("/api/paper-history").json()[0]
        assert (
            previous["backtest_mode"] == "exploratory"
            and previous["excluded"] == saved.session["excluded"]
        )
        saved.start_replay(iso, 1, False)
        assert saved.session["backtest_mode"] == "strict"
        for _ in range(saved.session["cutoff"] + 1):
            saved.engine.step()
        assert saved.session["status"] == "incomplete" and not saved.session.get("excluded")
        assert (
            saved.session["books"]["Options"]["order"]
            and saved.session["books"]["Options"]["mark"] is None
        )
    finally:
        saved.stop()
