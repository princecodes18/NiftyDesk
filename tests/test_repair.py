"""Exercise an index-only Dhan import, failed exchange download and a local repair."""

import gzip
import io
import json
import zipfile

import httpx
import numpy as np
import pytest

from niftydesk import history, nse
from niftydesk.domain import C, Contract, Day, Settings, stamp
from niftydesk.market import Market

DAY = "2026-04-02"
RAW = (
    b"TradDt,FinInstrmId,TckrSymb,FinInstrmTp,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,NewBrdLotQty,LwPric,HghPric\n"
    b"2026-04-02,11,NIFTY,IDF,2026-04-28,2026-04-28,,,65,22000,24000\n"
    b"2026-04-02,12,NIFTY,IDO,2026-04-07,2026-04-07,23000,PE,65,60,120\n"
    b"2026-04-02,13,NIFTY,IDO,2026-04-07,2026-04-07,23000,CE,65,50,125\n"
)
MASTER = (
    b"FinInstrmId,TckrSymb,NewBrdLotQty,BidIntrvl,OptnTp,StrkPric\n"
    b"11,NIFTY,65,10,XX,-1\n12,NIFTY,65,5,PE,2300000\n13,NIFTY,65,5,CE,2300000\n"
)


def zipped(entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return data.getvalue()


def pack():
    return zipped({f"data/reference/{DAY}.json": json.dumps(nse.parse_nse(DAY, RAW, MASTER))})


def mock_public(monkeypatch, handler):
    client = httpx.Client
    monkeypatch.setattr(
        nse.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )


def test_each_nse_file_can_use_a_different_host_and_decoded_gzip(tmp_path, monkeypatch):
    # Exercise the master fallback for a month outside the verified schedule.
    monkeypatch.setattr(nse, "_historical_tick", lambda iso: None)
    monkeypatch.setattr(nse, "_month_end_tick", lambda client, iso: None)
    seen = []

    def respond(request):
        assert "access-token" not in request.headers and "client-id" not in request.headers
        seen.append((request.url.host, request.url.path))
        if request.url.path.endswith(".zip"):
            return httpx.Response(200, content=zipped({"priced.csv": RAW}))
        if request.url.host.endswith(".in"):
            return httpx.Response(200, text="<html>no archive</html>")
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=gzip.compress(MASTER))

    mock_public(monkeypatch, respond)
    (tmp_path / f"{DAY}.json").write_text("partial")
    result = nse.reference(DAY, tmp_path)
    assert len(result["contracts"]) == 3
    assert result["contracts"][0]["tick"] == 0.1
    assert [host for host, _ in seen] == [
        "nsearchives.nseindia.in",
        "nsearchives.nseindia.in",
        "nsearchives.nseindia.com",
    ]
    assert "Local cache" in nse.check(DAY, tmp_path)["message"]
    assert len(seen) == 3


@pytest.mark.parametrize(
    "problem, detail",
    [
        ("timeout", "timeout"),
        ("dns", "DNS"),
        ("ssl", "TLS certificate"),
        ("missing", "HTTP 404"),
        ("denied", "HTTP 403"),
        ("broken", "truncated"),
        ("html", "web page"),
    ],
)
@pytest.mark.parametrize("master", [False, True])
def test_sanitized_nse_diagnostics(tmp_path, monkeypatch, problem, detail, master):
    if master:
        monkeypatch.setattr(nse, "_historical_tick", lambda iso: None)
        monkeypatch.setattr(nse, "_month_end_tick", lambda client, iso: None)

    def handler(request):
        if master and request.url.path.endswith(".zip"):
            return httpx.Response(200, content=RAW)
        if problem == "timeout":
            raise httpx.ReadTimeout("private message")
        if problem == "dns":
            raise httpx.ConnectError("private message")
        if problem == "ssl":
            raise httpx.ConnectError("CERTIFICATE_VERIFY_FAILED private message")
        if problem == "html":
            return httpx.Response(200, text="<html>private message</html>")
        if problem == "broken":
            return httpx.Response(200, content=b"\x1f\x8bprivate message")
        return httpx.Response(403 if problem == "denied" else 404, text="private message")

    mock_public(monkeypatch, handler)
    with pytest.raises(nse.NSEError) as error:
        nse.reference(DAY, tmp_path)
    assert ("contract master" if master else "daily bhavcopy") in str(error.value)
    assert detail in str(error.value)
    assert "private message" not in str(error.value)
    assert not list(tmp_path.glob("*.json"))


def test_import_pack_rejects_invalid_paths_date_mismatch_and_reused_ids(tmp_path):
    ref = nse.parse_nse(DAY, RAW, MASTER)
    good = f"data/reference/{DAY}.json"
    for name in ("../bad.json", "data/reference/2026-04-01.json", "data/reference/no.json"):
        with pytest.raises(nse.NSEError):
            nse.import_pack(zipped({good: json.dumps(ref), name: json.dumps(ref)}), tmp_path)
        assert not list(tmp_path.iterdir())
    ref["contracts"][0]["security_id"] = ref["contracts"][1]["security_id"]
    with pytest.raises(nse.NSEError):
        nse.import_pack(zipped({good: json.dumps(ref)}), tmp_path)
    assert not list(tmp_path.iterdir())
    assert "Added 1" in nse.import_pack(pack(), tmp_path)["message"]
    assert "Added 0" in nse.import_pack(pack(), tmp_path)["message"]
    assert "2 options expiring 2026-04-07" in nse.check(DAY, tmp_path)["message"]


def _bars(price):
    values = [price] * 375
    return {
        "timestamp": [int(stamp(DAY, m).timestamp()) for m in range(375)],
        "open": values,
        "close": values,
        "high": values,
        "low": values,
        "volume": [65] * 375,
        "strike": [23000] * 375,
    }


def test_failed_nse_then_repair_without_refetching_index_or_complete_product(tmp_path, monkeypatch):
    market = Market(tmp_path)
    requests = []

    class Broker:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def profile(self):
            return True

        def history(self, instrument, start, end):
            assert start == end == DAY
            requests.append(instrument.kind)
            return _bars(23000 if instrument.kind == "INDEX" else 23010)

        def rolling(self, iso, series, kind, offset):
            assert iso == DAY and series == "W"
            requests.append(kind)
            return _bars(99) if not offset else {}

    monkeypatch.setattr(history, "Dhan", Broker)
    mock_public(monkeypatch, lambda req: httpx.Response(403))

    def run(repair=True):
        return history.sync(
            market,
            DAY,
            DAY,
            products=["Futures", "Options"],
            resume=True,
            depth=1,
            progress=lambda *_: None,
            repair_only=repair,
        )

    assert "NSE lookup failed on 1" in run(False)
    assert requests == ["INDEX"]
    old = market.get(DAY)
    old.index[0, :4] = 23050
    market.save([old])
    warnings = market.overview()[0]["notes"]
    assert "HTTP 403" in warnings[0] and "Dhan derivatives skipped" in warnings[0]
    nse.import_pack(pack(), tmp_path / "reference")
    assert "0 with coverage warnings" in run()
    assert requests == ["INDEX", "FUT", "CE", "CE", "CE", "PE", "PE", "PE"]
    new = market.get(DAY)
    np.testing.assert_equal(new.index, old.index)
    assert new.index[0, C] == 23050
    assert market.overview()[0]["priced"] == dict.fromkeys(["INDEX", "FUT", "CE", "PE"], 366)
    assert not new.notes
    with pytest.raises(ValueError, match="No saved index"):
        run()
    new.bars["2026-04-28/FUT/0"][14] = np.nan
    new.bars["2026-04-28/FUT/0"][15, :4] = 23090
    market.save([new])
    requests.clear()
    assert "0 with coverage warnings" in run()
    assert requests == ["FUT"]
    assert market.get(DAY).bars["2026-04-28/FUT/0"][15, C] == 23090


def test_no_archived_prices_used_as_model_data(tmp_path):
    market = Market(tmp_path)
    day = Day(DAY)
    day.index[305:366] = [23000, 23050, 22900, 23000, 0, 0]
    market.save([day])
    nse.import_pack(pack(), tmp_path / "reference")
    status = market.overview()[0]
    assert status["priced"] == {"INDEX": 61, "FUT": 0, "CE": 0, "PE": 0}
    assert not status["has_open"]
    assert set(market.get(DAY).bars) == {"INDEX"}


def test_reference_endpoints_do_not_need_dhan(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from niftydesk.app import create_app

    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)
    headers = {"X-NiftyDesk": "1"}
    with TestClient(create_app(tmp_path), headers=headers, base_url="http://127.0.0.1:4137") as c:
        assert not c.get("/api/state").json()["dhan_configured"]
        assert c.post("/api/reference/import", files={"file": ("x.zip", b"bad zip")}).status_code == 400
        added = c.post("/api/reference/import", files={"file": ("test.zip", pack())})
        assert added.status_code == 200 and "Verified 1 NSE date" in added.json()["message"]
        checked = c.post("/api/reference/check", json={"date_iso": DAY})
        assert checked.status_code == 200 and "Local cache" in checked.json()["message"]
        assert c.post("/api/reference/check", json={"date_iso": "2999-12-25"}).status_code == 400
        assert c.post("/api/reference/check", json={"date_iso": "../outside"}).status_code == 422
        assert c.get("/api/market").json() == []
        assert (
            c.post(
                "/api/sync",
                json={"start": DAY, "end": DAY, "products": ["Futures"], "repair_only": True},
            ).status_code
            == 200
        )
        c.app.state.runtime.task.join(timeout=5)
        job = c.get("/api/state").json()["job"]
        assert job["status"] == "error" and "No saved index" in job["message"]


def test_exchange_throttle_only_uses_cached_dates_after_refusal(tmp_path, monkeypatch):
    market = Market(tmp_path)
    dates = ["2026-03-31", "2026-04-01", DAY]
    for iso in dates:
        day = Day(iso)
        day.index[:375] = [23000, 23001, 22999, 23000, 0, 0]
        market.save([day])
    nse.import_pack(pack(), tmp_path / "reference")
    requested = []

    def throttle(req):
        requested.append(req.url.host)
        return httpx.Response(429)

    mock_public(monkeypatch, throttle)

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def profile(self):
            return True

        def history(self, instrument, start, end):
            assert instrument.kind == "FUT" and start == end == DAY
            return _bars(23000)

    monkeypatch.setattr(history, "Dhan", Client)
    msg = history.sync(
        market,
        dates[0],
        DAY,
        products=["Futures"],
        depth=1,
        repair_only=True,
        resume=True,
        progress=lambda *_: None,
    )
    assert "NSE lookup failed on 2" in msg
    assert len(requested) == 1
    assert market.overview()[-1]["priced"]["FUT"] == 366
    assert all("HTTP 429" in row["notes"][0] for row in market.overview()[:2])


def test_build_private_reference_pack_from_downloaded_archives(tmp_path):
    from scripts.reference_pack import build

    source = tmp_path / "downloads"
    source.mkdir()
    bhav, master = nse.filenames(DAY)
    (source / bhav).write_bytes(zipped({"nse.csv": RAW}))
    (source / "unrelated.txt").write_text("ignored")
    target = tmp_path / "test.zip"
    assert build(source, target) == 1
    first = nse._read_pack(target.read_bytes())
    (source / master).write_bytes(gzip.compress(MASTER))
    assert build(source, target) == 1
    assert nse._read_pack(target.read_bytes()) == first
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == [f"data/reference/{DAY}.json"]
    assert "Added 1" in nse.import_pack(target.read_bytes(), tmp_path / "reference")["message"]


def test_bhav_alone_resolves_front_and_refreshes_unversioned_cache(tmp_path, monkeypatch):
    legacy = nse.parse_nse(DAY, RAW, MASTER)
    legacy.pop("version")
    (tmp_path / f"{DAY}.json").write_text(json.dumps(legacy))
    seen = []

    def serve(req):
        assert "access-token" not in req.headers and "client-id" not in req.headers
        assert req.url.path.endswith(".zip"), "The contract master is unavailable"
        seen.append(req.url.path)
        return httpx.Response(200, content=zipped({"session.csv": RAW}))

    mock_public(monkeypatch, serve)
    result = nse.reference(DAY, tmp_path)
    assert result["version"] == 2 and result["contracts"][0]["tick"] == 0.10
    assert nse.reference(DAY, tmp_path, "offline") == result
    assert "Local cache" in nse.check(DAY, tmp_path)["message"]
    assert len(seen) == 1


def expiring_rows():
    # Both front products expire today. The post-close master only lists the
    # further contracts, including a different lot on the further future.
    return RAW + (
        b"2026-04-02,21,NIFTY,IDF,2026-04-03,2026-04-02,,,75,22500,23500\n"
        b"2026-04-02,22,NIFTY,IDO,2026-04-03,2026-04-02,23000,PE,75,10,201\n"
        b"2026-04-02,23,NIFTY,IDO,2026-04-03,2026-04-02,23000,CE,75,10,200\n"
    )


def test_expiry_day_uses_actual_expiry_even_when_ids_were_removed():
    expected = nse.front_reference(nse.parse_nse(DAY, expiring_rows()))
    assert expected == nse.front_reference(nse.parse_nse(DAY, expiring_rows(), MASTER))
    assert {x["security_id"] for x in expected["contracts"]} == {"21", "22", "23"}
    assert {(x["expiry"], x["series"], x["lot"]) for x in expected["contracts"]} == {(DAY, "M", 75)}
    assert expected["ranges"][f"{DAY}/CE/23000"] == [10, 200]
    assert len(expected["ranges"]) == 3


def test_raw_bhav_import_requires_exact_session_and_v2_packs(tmp_path):
    name = nse.filenames(DAY)[0].removesuffix(".zip")
    old = nse.parse_nse(DAY, RAW, MASTER)
    old.pop("version")
    with pytest.raises(nse.NSEError, match="older pack"):
        nse.import_pack(zipped({f"data/reference/{DAY}.json": json.dumps(old)}), tmp_path)
    for entries in (
        {name.replace("20260402", "20260401"): RAW},
        {name: RAW, "other.csv": RAW},
        {f"../{name}": RAW},
        {name: RAW.replace(b"23000,PE", b"23000.25,PE")},
        {name: RAW.replace(b"65,60,120", b"65,121,120")},
        {name: RAW.replace(b",12,NIFTY", b",11,NIFTY")},
    ):
        with pytest.raises(nse.NSEError):
            nse.import_pack(zipped(entries), tmp_path)
        assert not list(tmp_path.iterdir())
    assert "Added 1" in nse.import_pack(zipped({name: RAW}), tmp_path)["message"]
    assert "Added 0" in nse.import_pack(pack(), tmp_path)["message"]
    with pytest.raises(nse.NSEError, match="conflict"):
        nse.import_pack(zipped({name: RAW.replace(b",12,NIFTY", b",42,NIFTY")}), tmp_path)
    assert {r["security_id"] for r in nse.reference(DAY, tmp_path)["contracts"]} == {"11", "12", "13"}


def test_import_repairs_old_front_coverage_preserves_bars_and_allows_retry(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from niftydesk.app import create_app

    market = Market(tmp_path)
    day = Day(DAY)
    day.index[:375] = [23000, 23001, 22999, 23000, 0, 0]
    legacy = nse.parse_nse(DAY, RAW, MASTER)
    legacy.pop("version")
    nse._save(tmp_path / "reference", DAY, legacy)
    for obj in legacy["contracts"]:
        c = Contract(**obj)
        day.add(c)
        tape = day.index.copy()
        tape[:375, :4] = 23010 if c.kind == "FUT" else 75
        tape[:375, 4] = 65
        day.bars[c.key] = tape
    day.notes = ["Dhan sync • Futures,Options • depth 1"]
    market.save([day])
    assert market.overview()[0]["priced"] == dict.fromkeys(["INDEX", "FUT", "CE", "PE"], 366)
    name = nse.filenames(DAY)[0].removesuffix(".zip")
    upload = {"file": ("report.csv.zip", zipped({name: expiring_rows()}))}
    with TestClient(
        create_app(tmp_path), headers={"X-NiftyDesk": "1"}, base_url="http://127.0.0.1:4137"
    ) as app:
        msg = app.post("/api/reference/import", files=upload)
        assert (
            msg.status_code == 200
            and "Corrected the front expiry on 1 saved session." in msg.json()["message"]
        )
        assert "Added 0" in app.post("/api/reference/import", files=upload).json()["message"]
    saved = market.get(DAY)
    assert not any(x.startswith("Dhan sync") for x in saved.notes)
    for key in day.bars:
        np.testing.assert_equal(saved.bars[key], day.bars[key])
    assert saved.listed(Settings(include_expiry=False)) == (None, {}, [])
    assert market.overview()[0]["priced"] == {"INDEX": 366, "FUT": 0, "CE": 0, "PE": 0}
    calls = []

    class Broker:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def profile(self):
            return True

        def history(self, instrument, start, end):
            assert instrument.expiry == start == end == DAY
            calls.append(instrument.security_id)
            return _bars(23020)

        def rolling(self, iso, series, kind, offset):
            assert iso == DAY and series == "M"
            calls.append(kind)
            return {} if offset else _bars(98)

    monkeypatch.setattr(history, "Dhan", Broker)
    assert "0 with coverage warnings" in history.sync(
        market,
        DAY,
        DAY,
        products=["Futures", "Options"],
        depth=1,
        resume=True,
        progress=lambda *_: None,
        repair_only=True,
    )
    assert calls == ["21", "CE", "CE", "CE", "PE", "PE", "PE"]
    new = market.get(DAY)
    assert new.bars[f"{DAY}/FUT/0"][0, C] == 23020
    assert new.bars[f"{DAY}/CE/23000"][0, C] == 98
    assert new.bars["2026-04-07/CE/23000"][0, C] == 75


def test_dated_tick_and_conflict_validation(monkeypatch):
    assert nse._historical_tick("2025-04-11") == 0.05
    assert nse._historical_tick("2025-04-15") == 0.10
    assert nse._historical_tick("2027-01-01") is None
    for invalid in (
        MASTER.replace(b",10,XX", b",20,XX"),
        MASTER.replace(b"12,NIFTY,65", b"12,NIFTY,75"),
        MASTER.replace(b",PE,", b",CE,"),
    ):
        with pytest.raises(nse.NSEError, match="disagree"):
            nse.parse_nse(DAY, RAW, invalid)
    monkeypatch.setattr(nse, "_historical_tick", lambda _: None)
    with pytest.raises(nse.NSEError, match="contract master"):
        nse.parse_nse(DAY, RAW)
    refs = nse.front_reference(nse.parse_nse(DAY, expiring_rows(), MASTER))
    assert refs["contracts"][0]["security_id"] == "21" and refs["contracts"][0]["tick"] == 0.10


@pytest.mark.parametrize("last,tick", [(15000, 0.05), (15000.01, 0.1), (30000, 0.1), (30000.01, 0.2)])
def test_later_months_use_prior_close_once_for_all_expiries(tmp_path, monkeypatch, last, tick):
    requests = []

    def provider(client, iso, master):
        assert not master
        requests.append(iso)
        if iso == "2026-12-31":
            return [{"FinInstrmTp": "IDF", "UndrlygPric": str(last)}]
        return nse._rows(
            RAW.replace(b"2026-04", b"2027-01").replace(b"2027-01-02", iso.encode()), False, iso
        )

    monkeypatch.setattr(nse, "_fetch", provider)
    monthly = {}
    for iso in ["2027-01-04", "2027-01-05"]:
        ref = nse.reference(iso, tmp_path, monthly_ticks=monthly)
        assert ref["contracts"][0]["tick"] == tick
        assert {r["tick"] for r in ref["contracts"][1:]} == {0.05}
    assert requests == ["2027-01-04", "2026-12-31", "2027-01-05"]


def test_probe_reaches_dhan_without_nse_then_reports_missing_futures(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from niftydesk.app import create_app

    token = "private-candle-test"
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", token)
    monkeypatch.setenv("DHAN_CLIENT_ID", "test")
    requests = []

    def broker(req):
        assert req.url.host == "api.dhan.co" and req.headers["access-token"] == token
        if req.url.path.endswith("/profile"):
            return httpx.Response(200, json={"private": token})
        body = json.loads(req.content)
        assert body["fromDate"] == DAY and body["toDate"] == "2026-04-03"
        requests.append(body)
        if body["instrument"] == "INDEX":
            return httpx.Response(200, json=_bars(23000))
        if body["instrument"] == "FUTIDX":
            assert body["securityId"] == "11"
            return httpx.Response(200, json={})
        assert req.url.path.endswith("/rollingoption") and body["strike"] == "ATM"
        assert body["expiryFlag"] == "WEEK" and body["securityId"] == "13"
        if body["drvOptionType"] == "CALL":
            candles = _bars(99)
            candles["volume"][10] = 0
            return httpx.Response(200, json={"data": {"ce": candles, "pe": None}})
        return httpx.Response(400, json={"errorCode": "DH-905", "errorMessage": token})

    dhan = history.Dhan
    monkeypatch.setattr(
        history, "Dhan", lambda: dhan(httpx.Client(transport=httpx.MockTransport(broker)))
    )
    monkeypatch.setattr(nse, "_fetch", lambda *_: pytest.fail("No NSE requests during Dhan check"))
    headers = {"X-NiftyDesk": "1"}
    with TestClient(create_app(tmp_path), headers=headers, base_url="http://127.0.0.1:4137") as app:

        def probe():
            response = app.post("/api/check/candles", json={"date_iso": DAY})
            assert response.status_code == 200 and token not in response.text
            assert response.json()["expected"] == 366
            return response.json()["feeds"]

        uncached = probe()
        assert [r["feed"] for r in uncached] == ["Index", "Futures", "Call", "Put"]
        assert [r["minutes"] for r in uncached] == [366, None, 365, None]
        assert [r["status"] for r in uncached] == ["sample", "skipped", "sample", "error"]
        assert "expiry unverified" in uncached[2]["note"]
        assert "DH-905" in uncached[3]["note"]
        assert len(requests) == 3
        assert (
            app.post("/api/reference/import", files={"file": ("test.zip", pack())}).status_code == 200
        )
        cached = probe()
        assert [r["minutes"] for r in cached] == [366, 0, 365, None]
        assert "expired" in cached[1]["note"] and "unverified" not in cached[2]["note"]
        assert len(requests) == 7
        assert app.get("/api/market").json() == []
        assert app.post("/api/check/candles", json={"date_iso": "2999-12-25"}).status_code == 400
        assert app.post("/api/check/candles", json={"date_iso": "../outside"}).status_code == 422
        assert len(requests) == 7


def test_dhan_probe_selects_active_fixed_strikes_and_stops_on_access_denial(tmp_path, monkeypatch):
    from niftydesk.dhan import SessionError

    ref = nse.parse_nse(
        DAY, RAW.replace(b"2026-04-28", b"2099-04-28").replace(b"2026-04-07", b"2099-04-07")
    )
    nse._save(tmp_path, DAY, ref)
    seen = []

    class Broker:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def profile(self):
            return True

        def history(self, contract, start, end):
            assert start == end == DAY
            seen.append(contract.kind)
            return _bars(23000 if contract.kind == "INDEX" else 80)

    monkeypatch.setattr(history, "Dhan", Broker)
    check = history.check_candles(DAY, tmp_path)
    assert seen == ["INDEX", "FUT", "CE", "PE"]
    assert all(r["minutes"] == 366 for r in check["feeds"])
    assert "23000 CE" in check["feeds"][2]["note"]

    def denied(*args):
        raise SessionError("Access denied")

    monkeypatch.setattr(Broker, "profile", denied)
    with pytest.raises(SessionError, match="denied"):
        history.check_candles(DAY, tmp_path)
    assert len(seen) == 4
