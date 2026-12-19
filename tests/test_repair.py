"""Exercise an index-only Dhan import, failed exchange download and a local repair."""

import gzip
import io
import json
import zipfile

import httpx
import numpy as np
import pytest

from niftydesk import history, nse
from niftydesk.domain import C, Day, stamp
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
def test_sanitized_nse_diagnostics(tmp_path, monkeypatch, problem, detail):
    def handler(request):
        if request.url.path.endswith(".zip"):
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
    assert "contract master" in str(error.value) and detail in str(error.value)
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
    with pytest.raises(ValueError, match="Missing"):
        build(source, target)
    (source / master).write_bytes(gzip.compress(MASTER))
    assert build(source, target) == 1
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == [f"data/reference/{DAY}.json"]
    assert "Added 1" in nse.import_pack(target.read_bytes(), tmp_path / "reference")["message"]
