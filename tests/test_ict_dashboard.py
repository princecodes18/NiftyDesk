"""The normal local HTTP service, with invented tapes and no connection to a feed."""

import csv
import io
import json
import threading
from contextlib import closing, contextmanager

import numpy as np
import pytest
from fastapi.testclient import TestClient

from niftydesk.app import create_app
from niftydesk.domain import Settings
from niftydesk.ict import study
from niftydesk.ict_v1 import evaluation
from niftydesk.ict_v1.examples import TODAY, history, reversal

DATES = (
    "2026-03-26",
    "2026-03-27",
    "2026-03-30",
    "2026-03-31",
    "2026-04-01",
    TODAY,
    "2026-04-03",
    "2026-04-06",
)
PE = "2026-04-07/PE/24000"
HEADER = {"X-NiftyDesk": "1"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*a, **kw):
        pytest.fail("A historical study must never request a broker connection or credential.")

    monkeypatch.setattr("niftydesk.runtime.configured", lambda: False)
    for name in (
        "niftydesk.app.Dhan",
        "niftydesk.runtime.feed.stream",
        "niftydesk.runtime.sync",
        "niftydesk.dhan.credentials",
        "niftydesk.app.check_candles",
        "niftydesk.app.check_contracts",
        "niftydesk.app.import_pack",
    ):
        monkeypatch.setattr(name, forbidden)


@contextmanager
def opened(root):
    with TestClient(create_app(root), base_url="http://127.0.0.1:4137", headers=HEADER) as c:
        yield c


@pytest.fixture
def client(tmp_path):
    with opened(tmp_path) as c:
        yield c


def populate(rt, hole=False, index_only=False, missing_prior=False, stop=False):
    days = []
    for iso in DATES:
        d = history()[0]
        if iso == TODAY:
            _, d = reversal()
            if hole:
                d.bars[PE][21] = np.nan
            if stop:
                d.bars[PE][21] = [20, 25, 18, 21, 650, 13000]
            if index_only:
                d.bars = {"INDEX": d.index}
        if missing_prior and iso == DATES[3]:
            d.index[43] = np.nan
        d.date = iso
        days.append(d)
    rt.market.save(days)
    # An invalid, unindexed file is never part of the selected generations.
    (rt.market.folder / "orphan.parquet").write_bytes(b"older")


def payload(**kwargs):
    return {
        "strategy": "raid",
        "source": "market",
        "settings": {},
        "start": DATES[0],
        "end": DATES[-1],
        **kwargs,
    }


def run(c, **kwargs):
    rt = c.app.state.runtime
    c.post("/api/research", json=payload(**kwargs)).raise_for_status()
    rt.task.join(30)
    assert rt.job["status"] == "complete", rt.job
    report = c.get("/api/report").raise_for_status().json()
    assert report["id"] == c.get("/api/state").json()["run_id"]
    return report


def params(r, account="raid"):
    return {"run_id": r["id"], "account": account}


def replay(c, r, account="raid", day=TODAY):
    return (
        c.post(
            "/api/ict/replay",
            json={**params(r, account), "date_iso": day, "play": False, "pause_on_fill": True},
        )
        .raise_for_status()
        .json()["ict"]["replay"]
    )


def control(c, p, action="step", **extra):
    data = {
        "run_id": p["run_id"],
        "account": p["account"],
        "replay_id": p["id"],
        "action": action,
        **extra,
    }
    return c.post("/api/ict/control", json=data).raise_for_status().json()["ict"]["replay"]


def test_defaults_legacy_and_invalid_strategies(client):
    c = client
    assert c.get("/api/state").json()["strategy"] == "ranked"
    assert c.get("/api/report").json()["strategy"] == "ranked"
    for wrong in (
        {"strategy": "trend"},
        {"strategy": None},
        {"strategy": "raid.common.2x"},
        {"strategy": "ranked", "verified_contracts": True},
        {"verified_contracts": "yes"},
        {"source": "demo", "verified_contracts": True},
        {"mode": "exploratory"},
        {"strategy": "diagnose", "verified_contracts": True},
        {"snapshots": "/untrusted"},
    ):
        assert c.post("/api/research", json=payload(**wrong)).status_code == 422
    assert c.post("/api/research", json=payload(settings={"min_edge": 500})).status_code == 400
    assert c.post("/api/stream", json={"strategy": "raid"}).status_code == 422
    assert c.post("/api/select", json={"id": "ict1-../demo"}).status_code == 400
    assert c.post("/api/select", json={"id": "demo", "account": "raid"}).status_code == 400
    assert c.get("/api/ict/trace", headers={"Host": "untrusted.invalid"}).status_code == 403
    for headers in ({"X-NiftyDesk": ""}, {"Origin": "http://untrusted.invalid"}):
        assert c.post("/api/ict/replay", headers=headers, json={}).status_code == 403


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("unverified", "CONTRACTS_NOT_VERIFIED"),
        ("diagnose", "SIGNALS_REQUESTED"),
        ("short", "FEWER_THAN_SIX_DATES"),
        ("index", "NO_PRICED_OPTIONS"),
        ("history", "NO_ELIGIBLE_TEST_SESSION"),
    ],
)
def test_index_only_withholding_and_trace(client, case, reason):
    rt = client.app.state.runtime
    populate(rt, index_only=case == "index", missing_prior=case == "history")
    opts = {}
    if case == "diagnose":
        opts["strategy"] = "diagnose"
    if case in ("short", "history"):
        opts.update(start=DATES[0] if case == "history" else DATES[2], end=TODAY)
    r = run(client, verified_contracts=case not in ("unverified", "diagnose"), **opts)
    assert not r["option_evaluation"] and not r["accounts"]
    assert r["status"] == reason
    assert r["diagnostics"]["raid"]["days"] and "events" not in r["diagnostics"]["raid"]
    if case != "short":
        trace = (
            client.get("/api/ict/trace", params={**params(r), "day": TODAY}).raise_for_status().json()
        )
        assert trace["events"] and not trace["trades"] and not trace["decisions"]
        p = replay(client, r)
        assert p["book"] is None and not p["trades"]
        assert "predicted" not in json.dumps(p)
        if case == "history":
            assert p["events"][0]["reason"] == "INSUFFICIENT_HISTORY"
        if case == "diagnose":
            with rt.lock:
                for _ in range(p["cutoff"]):
                    rt.ict.tick()
            done = client.get("/api/state").json()["ict"]["replay"]
            assert done["status"] == "finished" and done["events"] == trace["events"]
            assert not done["decisions"] and not done["trades"] and done["book"] is None
    assert client.get("/api/ict/journal", params=params(r)).json()["count"] == 0
    assert client.get("/api/ict/trades.csv", params=params(r)).text.count("\n") == 1


def test_switch_filtered_export_legacy_isolation_and_stream_guard(client, monkeypatch):
    rt = client.app.state.runtime
    populate(rt)
    rt.configure(Settings(capital=650000))
    rt.start_replay("2026-11-30", 1, True)
    rt.control("pause")
    paper = json.loads(json.dumps(rt.session))
    c = client
    r = run(c, strategy="compare", verified_contracts=True)
    assert r["schema"] == 1 and len(r["accounts"]) == 21 and r["reconciled_account_sessions"] == 64
    assert r["settings"]["capital"] == 500000 and not r["custom_settings"]
    assert r["accounts"]["ranked"]["all"]["status"] == "unavailable"
    assert r["accounts"]["ranked"]["all"]["metrics"] is None
    assert r["accounts"]["cash"]["all"]["metrics"]["net"] == 0
    assert r["accounts"]["open_reclaim"]["all"]["closed"] == 0
    assert r["accounts"]["raid"]["all"]["metrics"]["net"] == 255.71
    assert r["accounts"]["raid.2x"]["all"]["metrics"]["slippage"] == 13
    assert not {"decisions", "trades"}.intersection(r["accounts"]["raid"])
    assert rt.session == paper and rt.current == "demo" and rt.settings.capital == 650000
    assert rt.read("current", "demo") == "demo"
    assert not list(rt.runs.iterdir())
    key = params(r)
    for path in ("/api/trades.csv", "/api/gaps.csv"):
        assert c.get(path).status_code == 400
    for url, p in [
        ("settings", {}),
        ("replay", {}),
        ("control", {"action": "flatten"}),
        ("check", {}),
        ("sync", {"start": DATES[0], "end": DATES[-1]}),
        ("check/candles", {"date_iso": TODAY}),
        ("reference/check", {"date_iso": TODAY}),
    ]:
        assert c.post("/api/" + url, json=p).status_code == 400
    assert c.post("/api/reference/import", files={"file": ("x.zip", b"")}).status_code == 400
    monkeypatch.setattr("niftydesk.runtime.configured", lambda: pytest.fail("credential check reached"))
    assert c.post("/api/stream").status_code == 400 and rt.session == paper
    monkeypatch.setattr("niftydesk.runtime.configured", lambda: False)
    for filt, n in (
        ({}, 1),
        ({"day": TODAY, "setup": "raid", "kind": "PE", "result": "win"}, 1),
        ({"kind": "CE"}, 0),
        ({"day": DATES[-1]}, 0),
        ({"result": "loss"}, 0),
    ):
        q = {**key, **filt}
        result = c.get("/api/ict/journal", params=q).raise_for_status().json()
        exported = list(csv.DictReader(io.StringIO(c.get("/api/ict/trades.csv", params=q).text)))
        assert len(exported) == result["count"] == n
        if n:
            assert float(exported[0]["net"]) == result["rows"][0]["net"] == 255.71
            assert "predicted" not in exported[0]
    assert c.get("/api/ict/journal", params={**key, "kind": "FUT"}).status_code == 422
    trace = c.get("/api/ict/trace", params={**key, "day": TODAY}).json()
    assert trace["events"][-1]["minute"] <= 95 and trace["decisions"][0]["filled"]
    assert trace["trades"][0]["entry"] == 100.05 and trace["trades"][0]["balance"] == 500255.71
    assert "E04.no_shift" in trace["trades"][0]["evidence"]
    assert c.post("/api/select", json={"id": r["id"], "account": "invalid"}).status_code == 400
    c.post("/api/select", json={"id": r["id"], "account": "raid.common.2x"}).raise_for_status()
    assert c.get("/api/ict/journal", params=key).status_code == 400
    assert c.get("/api/ict/trades.csv", params=key).status_code == 400
    assert c.get("/api/report", params={"run_id": "demo"}).status_code == 400
    p = replay(c, r, "raid.common.2x")
    for _ in range(p["cutoff"]):
        rt.ict.tick()
    saved = rt.ict.player.view()
    assert saved["status"] == "finished" and saved["trades"][0]["reason"] == "Session close"
    c.post("/api/select", json={"id": r["id"], "account": "cash"}).raise_for_status()
    assert c.post("/api/ict/replay", json={**params(r, "cash"), "date_iso": TODAY}).status_code == 400
    c.post("/api/select", json={"id": "demo"}).raise_for_status()
    assert c.get("/api/ict/trace", params={**key, "day": TODAY}).status_code == 400
    assert c.get("/api/state").json()["ict"] is None
    assert rt.session == paper and rt.settings.capital == 650000
    another = run(c, settings={"capital": 550000})
    assert another["custom_settings"] and another["status"] == "CONTRACTS_NOT_VERIFIED"
    assert rt.settings.capital == 650000
    c.post("/api/select", json={"id": r["id"]}).raise_for_status()
    assert c.get("/api/state").json()["ict"]["account"] == "cash"
    with closing(rt.db()) as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM paper").fetchone() == (1,)


def test_restart_during_position_and_verified_prefix(tmp_path, monkeypatch):
    with opened(tmp_path) as c:
        rt = c.app.state.runtime
        populate(rt)
        r = run(c, verified_contracts=True)
        p = replay(c, r)
        assert p["history"] == list(DATES[2:5])
        assert p["time"] == "09:15" and not p["spot"]
        assert all(e["minute"] == 0 for e in p["events"])
        for i in range(20):
            p = control(c, p)
            assert p["minute"] == i + 1
            assert all(e["minute"] <= i + 1 for e in p["events"])
            assert len(p["spot"]) == i + 1
            assert not p["trades"]
            if i < 19:
                assert not p["decisions"]
        assert p["book"]["position"]["entry"] == 100.05
        assert p["book"]["position"]["mark"] == 99.95
        assert len(p["decisions"]) == 1
        p = control(c, p, "speed", speed=30)
        assert p["speed"] == 30
        for action in ("enable", "flatten", "pause_entries", "disconnect"):
            assert (
                c.post(
                    "/api/ict/control", json={**params(r), "replay_id": p["id"], "action": action}
                ).status_code
                == 422
            )
        # Replace active market data and corrupt that new price. Replay must use frozen candles.
        populate(rt, hole=True)
        assert not list(rt.ict.study.folder.glob("*.npz"))
    monkeypatch.setattr(evaluation, "evaluate", lambda *a, **k: pytest.fail("No refit on reload."))
    with opened(tmp_path) as c:
        rt = c.app.state.runtime
        assert c.get("/api/report").json() == r
        restored = c.get("/api/state").json()["ict"]["replay"]
        assert restored == p
        for _ in range(3):
            p = control(c, p)
        assert len(p["decisions"]) == len(p["trades"]) == 1
        assert p["trades"][0]["net"] == 255.71
        assert p["book"]["settled_equity"] == 500255.71
        again = control(c, p, "restart")
        assert again["id"] != p["id"] and again["minute"] == 0 and not again["trades"]
        assert (
            c.post(
                "/api/ict/control", json={**params(r), "action": "step", "replay_id": p["id"]}
            ).status_code
            == 400
        )
        assert not rt.paper_history() and rt.session is None
        (rt.ict.study.folder / "sessions" / (DATES[2] + ".parquet")).unlink()
    with opened(tmp_path) as c:
        status = c.get("/api/state").json()
        assert status["ict"]["replay"] is None and "Cannot verify" in status["ict_notice"]
        assert c.get("/api/report").json() == r
        assert c.post("/api/ict/replay", json={**params(r), "date_iso": TODAY}).status_code == 400


@pytest.mark.parametrize("outcome", ["unpriced", "daily_lock"])
def test_gap_carry_and_risk_lock(client, outcome):
    rt = client.app.state.runtime
    hole = outcome == "unpriced"
    populate(rt, hole=hole, stop=not hole)
    r = run(client, verified_contracts=True, settings={"per_trade": 1500, "daily_loss": 2000})
    book = r["accounts"]["raid"]
    p = replay(client, r)
    for _ in range(21):
        p = control(client, p)
    assert p["book"]["blocked"]
    if hole:
        assert book["all"]["metrics"] is None
        assert book["curve"][-1]["equity"] is None and book["all"]["status"] == "unresolved"
        assert p["book"]["equity"] is None and p["book"]["position"]["net"] is None
        assert p["unresolved"][0]["reason"] == "MISSING_HELD_OPEN"
        assert not p["trades"] and p["unresolved"][0]["net"] is None
    else:
        assert p["book"]["daily_lock"] and p["trades"][0]["net"] < -2000
        assert book["curve"][1]["daily_lock"]
    nxt = replay(client, r, day=DATES[-2])
    assert nxt["book"]["blocked"] == hole
    if hole:
        assert nxt["book"]["opening"] is None and nxt["book"]["equity"] is None
    else:
        assert nxt["book"]["opening"] == p["book"]["settled_equity"]
    with rt.lock:
        for _ in range(nxt["cutoff"]):
            rt.ict.tick()
        assert rt.ict.player.status == ("incomplete" if hole else "finished")


def test_cancel_concurrent_and_invalid_snapshot_are_atomic(client, monkeypatch):
    rt = client.app.state.runtime
    populate(rt)
    old = run(client, verified_contracts=True)
    before = rt.list_runs()
    entered = threading.Event()
    release = threading.Event()
    existing = study._load_day

    def wait_for_cancel(*args):
        entered.set()
        assert release.wait(10)
        return existing(*args)

    monkeypatch.setattr(study, "_load_day", wait_for_cancel)
    client.post("/api/research", json=payload()).raise_for_status()
    try:
        assert entered.wait(8)
        assert client.post("/api/research", json=payload(strategy="ranked")).status_code == 400
        assert client.post("/api/import", files={"file": ("x.csv", "bad")}).status_code == 400
        client.post("/api/cancel").raise_for_status()
    finally:
        release.set()
    rt.task.join(10)
    assert rt.job["status"] == "cancelled" and not list(rt.ict.root.glob(".preparing-*"))
    assert rt.list_runs() == before and client.get("/api/report").json() == old
    monkeypatch.setattr(study, "_load_day", existing)
    rt.market.active_snapshots(TODAY, TODAY)[TODAY].write_bytes(b"damaged-private-data")
    client.post("/api/research", json=payload(verified_contracts=True)).raise_for_status()
    rt.task.join(10)
    assert rt.job["status"] == "error" and str(rt.root) not in rt.job["message"]
    assert "damaged-private-data" not in rt.job["message"]
    assert client.get("/api/report").json() == old and rt.list_runs() == before
    assert not list(rt.ict.root.glob(".preparing-*"))
    client.post("/api/select", json={"id": "demo"}).raise_for_status()
    (rt.ict.root / old["id"] / "journal.sqlite").write_bytes(b"damaged")
    assert client.post("/api/select", json={"id": old["id"]}).status_code == 400
    assert client.get("/api/state").json()["run_id"] == "demo"


def test_unusable_dates_and_connected_session_keep_current_run(client):
    rt = client.app.state.runtime
    populate(rt)
    r = run(client, verified_contracts=True)
    rt.select("demo")
    assert client.post("/api/stream?strategy=raid").status_code == 422
    # Pretend that the existing application owns an active paper feed. No broker is invoked.
    rt.active_feed = object()
    try:
        assert client.post("/api/select", json={"id": r["id"]}).status_code == 400
        assert client.post("/api/research", json=payload()).status_code == 400
        assert client.get("/api/state").json()["run_id"] == "demo"
    finally:
        rt.active_feed = None
    rt.select(r["id"])
    for values, message in [
        ({"source": "demo", "start": "2026-03-28", "end": "2026-03-29"}, "weekday"),
        ({"start": "2026-02-02", "end": "2026-02-03"}, "No saved sessions"),
    ]:
        client.post("/api/research", json=payload(**values)).raise_for_status()
        rt.task.join(10)
        assert rt.job["status"] == "error" and message in rt.job["message"]
        assert client.get("/api/report").json() == r
    assert client.get("/api/ict/journal", params={**params(r), "setup": "pm_sweep"}).status_code == 400
    assert client.get("/api/ict/trades.csv", params={**params(r), "limit": 1}).status_code == 422
    assert client.get("/api/ict/trace", params={**params(r), "day": "2026-01-01"}).status_code == 400
    assert client.post("/api/ict/replay", json={**params(r), "date_iso": DATES[0]}).status_code == 400


def test_corrupt_checkpoint_isolated_and_recoverable(tmp_path):
    with opened(tmp_path) as c:
        rt = c.app.state.runtime
        populate(rt)
        r = run(c, verified_contracts=True)
        p = replay(c, r)
        for _ in range(20):
            p = control(c, p)
        assert p["book"]["position"] is not None
        with closing(rt.ict.connect()) as db, db:
            record = json.loads(db.execute("SELECT record FROM checkpoints").fetchone()[0])
            corrupted = {**record, "minute": record["minute"] + 1}
            db.execute("UPDATE checkpoints SET record=?", (json.dumps(corrupted),))
    with opened(tmp_path) as c:
        rt = c.app.state.runtime
        state = c.get("/api/state").json()
        assert "Cannot verify" in state["ict_notice"] and state["ict"]["replay"] is None
        assert c.get("/api/report").json() == r
        assert c.get("/api/ict/journal", params=params(r)).json()["count"] == 1
        with closing(rt.ict.connect()) as db, db:
            db.execute("UPDATE checkpoints SET record=?", (json.dumps(record),))
        state = c.post("/api/select", json={"id": r["id"]}).raise_for_status().json()
        assert state["ict"]["replay"] == p and not state["ict_notice"]
    (tmp_path / "ict-v1" / "index.sqlite").write_bytes(b"damaged")
    with opened(tmp_path) as c:
        assert c.get("/api/state").json()["run_id"] == "demo"
        assert c.get("/api/runs").json()[-1]["id"] == "demo"
        assert c.post("/api/select", json={"id": "demo"}).status_code == 200
        assert c.get("/api/report").json()["strategy"] == "ranked"


def test_custom_comparison_account_and_clock_persist_across_switches(tmp_path):
    with opened(tmp_path) as c:
        rt = c.app.state.runtime
        populate(rt)
        r = run(
            c,
            strategy="compare",
            verified_contracts=True,
            settings={"max_lots": 2, "slippage_ticks": 2},
        )
        assert r["custom_settings"] and r["settings_hash"] != r["freeze_hash"]
        assert r["accounts"]["raid.common.2x"]["slippage_ticks"] == 4
        native = control(c, replay(c, r))
        alternate = "raid.common.2x"
        rt.select(r["id"], alternate)
        assert rt.ict.player is None
        stress = control(c, replay(c, r, alternate))
        assert stress["config_hash"] != native["config_hash"]
        rt.select("demo")
        assert rt.ict.player is None and rt.settings.max_lots == 1
        rt.select(r["id"])
        assert c.get("/api/state").json()["ict"]["replay"] == stress
        assert (
            c.post(
                "/api/ict/control", json={**params(r), "replay_id": native["id"], "action": "step"}
            ).status_code
            == 400
        )
    with opened(tmp_path) as c:
        state = c.get("/api/state").json()
        assert state["ict"]["replay"] == stress
        assert c.get("/api/report").json()["selected_account"] == alternate
        assert (
            c.post("/api/select", json={"id": r["id"], "account": "raid"}).json()["ict"]["replay"]
            == native
        )
