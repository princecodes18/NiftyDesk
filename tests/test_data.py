import csv
import gzip
import io
import json
import struct
import zipfile

import httpx
import numpy as np
import pytest

from niftydesk.dhan import DataError, Dhan, SessionError, insert_bars, observations, parse_instruments
from niftydesk.domain import INDEX, C, Contract, Day, Settings, V, stamp
from niftydesk.feed import LiveTape, Tick, packets
from niftydesk.history import _fetch_day, parse_nse
from niftydesk.market import CSV_COLUMNS, Market


def csv_file(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def index_row(minute, price=23000):
    return {
        "timestamp": f"2026-04-02 09:{minute:02d}",
        "kind": "INDEX",
        "open": price,
        "high": price + 1,
        "low": price - 1,
        "close": price,
        "volume": 0,
    }


def test_csv_to_parquet_reopen_update_and_atomic_validation(tmp_path):
    m = Market(tmp_path)
    rows = [index_row(15), index_row(16)]
    rows.append(
        {
            **index_row(16),
            "kind": "PE",
            "strike": 23000,
            "expiry": "2026-04-28",
            "series": "M",
            "lot_size": "65",
            "tick_size": 0.05,
            "volume": 130,
        }
    )
    path = tmp_path / "test.csv"
    assert m.import_csv(csv_file(path, rows)) == (1, 0)
    assert m.overview()[0]["bars"] == {"INDEX": 2, "CE": 0, "PE": 1}
    session = Market(tmp_path).get("2026-04-02")
    assert np.isnan(session.index[2]).all()
    put = session.contracts["2026-04-28/PE/23000"]
    assert put.strike == 23000 and put.lot == 65
    m.import_csv(csv_file(path, [index_row(16, 23500)]))
    assert m.get(session.date).index[1, C] == 23500
    assert m.get(session.date).bars[put.key][1, V] == 130
    for bad in [
        [index_row(15), index_row(15)],
        [{**index_row(15), "high": 1}],
        [index_row(16), {**index_row(15), "timestamp": "2026-04-03 09:15", "low": 25400}],
        [{**index_row(15), "timestamp": "2026-04-01 09:00"}],
        [{**index_row(15), "timestamp": "2026-04-01T09:15:00Z"}],
        [{**rows[-1], "expiry": "2026-03-31"}],
    ]:
        with pytest.raises(ValueError):
            m.import_csv(csv_file(path, bad))
        assert m.get(session.date).index[1, C] == 23500
        assert len(m.overview()) == 1
    assert len(list(m.folder.glob("*.parquet"))) == 1


def rolling(iso, prices, strikes):
    return {
        "timestamp": [int(stamp(iso, i).timestamp()) for i in range(len(prices))],
        "open": prices,
        "high": prices,
        "low": prices,
        "close": prices,
        "strike": strikes,
        "volume": [65] * len(prices),
        "oi": [30000] * len(prices),
    }


def test_rolling_option_rows_reconstructed_by_exact_strike():
    d = Day("2026-04-02")
    a = Contract("CE", "2026-04-07", 24000, 65, 0.05, "W")
    b = Contract("CE", "2026-04-07", 24050, 65, 0.05, "W")
    d.add(a)
    d.add(b)
    atm = rolling(d.date, [110, 95], [24000, 24050])
    adjacent = rolling(d.date, [80, 125], [24050, 24000])
    insert_bars(d, atm, a, rolling=True)
    assert np.isnan(d.bars[a.key][1, C])
    insert_bars(d, adjacent, a, rolling=True)
    assert list(d.bars[a.key][:2, C]) == [110, 125]
    assert list(d.bars[b.key][:2, C]) == [80, 95]
    assert insert_bars(d, adjacent, a, rolling=True) == 0
    assert insert_bars(d, rolling("2026-04-01", [100], [24050]), a, rolling=True) == 0
    with pytest.raises(DataError):
        insert_bars(d, rolling(d.date, [90], [24000]), a, rolling=True)
    with pytest.raises(DataError):
        list(observations({**atm, "volume": [1]}, derivative=True))


def test_instrument_master_has_correct_size_and_segment():
    header = "EXCH_ID,UNDERLYING_SYMBOL,INSTRUMENT,SM_EXPIRY_DATE,OPTION_TYPE,STRIKE_PRICE,LOT_SIZE,TICK_SIZE,EXPIRY_FLAG,SECURITY_ID\n"
    text = header + (
        "NSE,NIFTY,FUTIDX,2025-12-30,XX,-0.01,75.0,10.0000,M,100\n"
        "NSE,NIFTY,FUTIDX,2026-01-27,XX,-0.01,65.0,10.0000,M,101\n"
        "NSE,NIFTY,OPTIDX,2025-12-23,CE,25000.000,75.0,5.0000,W,102\n"
        "NSE,NIFTY,OPTIDX,2025-12-23,PE,25000.000,75.0,5.0000,W,103\n"
        "NSE,BANKNIFTY,FUTIDX,2025-12-30,XX,-0.01,30.0,10.0000,M,104\n"
    )
    rows = parse_instruments(text, "2025-12-22")
    assert [(c.kind, c.security_id) for c in rows] == [("CE", "102"), ("PE", "103")]
    assert all(c.tick == 0.05 and c.lot == 75 for c in rows)
    with pytest.raises(DataError):
        parse_instruments(text.replace(",PE,", ",CE,"), "2025-12-22")


def reference_data():
    bhav = (
        b"TradDt,FinInstrmId,TckrSymb,FinInstrmTp,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,NewBrdLotQty,LwPric,HghPric\n"
        b"2026-04-02,1,NIFTY,IDF,2026-04-28,2026-04-28,,,65,22000,24000\n"
        b"2026-04-02,2,NIFTY,IDO,2026-04-07,2026-04-07,23000,PE,65,60,120\n"
        b"2026-04-02,3,NIFTY,IDO,2026-04-28,2026-04-28,23000,PE,65,60,120\n"
    )
    master = b"FinInstrmId,TckrSymb,NewBrdLotQty,BidIntrvl\n1,NIFTY,65,10\n2,NIFTY,65,5\n3,NIFTY,65,5\n"
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("session.csv", bhav)
    return parse_nse("2026-04-02", raw.getvalue(), gzip.compress(master))


def test_nse_dated_contracts_and_no_futures_substitution():
    ref = reference_data()
    assert [x["series"] for x in ref["contracts"]] == ["W", "M"]
    assert ref["contracts"][0]["tick"] == 0.05
    day = Day("2026-04-02")

    class Client:
        def history(self, *_):
            pytest.fail("No direct contract requests for expired options")

        def rolling(self, *_):
            return rolling(day.date, [90], [23000])

    _fetch_day(Client(), day, ref, 1, lambda *_: None, "2026-09-01")
    assert "2026-04-28/FUT/0" not in day.bars
    assert day.bars["2026-04-07/PE/23000"][0, C] == 90
    assert not any("mismatch" in msg for msg in day.notes)


def test_dhan_request_allowlist_token_redaction_and_no_redirect(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "test-fixture-private")
    monkeypatch.setenv("DHAN_CLIENT_ID", "test-id")
    seen = []

    def respond(request):
        assert request.url.host == "api.dhan.co"
        assert request.headers["access-token"] == "test-fixture-private"
        seen.append(request.url.path)
        if request.url.path.endswith("profile"):
            return httpx.Response(200, json={"secret": "test-fixture-private"})
        body = json.loads(request.content)
        assert body["toDate"] == "2026-04-03"
        if request.url.path.endswith("intraday"):
            assert body["exchangeSegment"] == "IDX_I" and body["securityId"] == "13"
            return httpx.Response(302, headers={"Location": "https://example.com"})
        assert body["strike"] == "ATM-1" and body["drvOptionType"] == "PUT"
        return httpx.Response(403, json={"reason": "test-fixture-private"})

    with Dhan(httpx.Client(transport=httpx.MockTransport(respond))) as d:
        assert d.profile() is True
        with pytest.raises(DataError):
            d.history(INDEX, "2026-04-02", "2026-04-02")
        with pytest.raises(SessionError) as exc:
            d.rolling("2026-04-02", "W", "PE", -1)
        assert "test-fixture-private" not in str(exc)
        with pytest.raises(ValueError):
            d._read("orders", {})
    assert seen == ["/v2/profile", "/v2/charts/intraday", "/v2/charts/rollingoption"]


def test_live_wire_format_ohlc_staleness_and_duplicates():
    d = Day("2026-04-02")
    c = Contract("CE", "2026-04-28", 23000, 65, 0.05, "M", "66691")
    d.add(c)
    tape = LiveTape(d, Settings())
    timestamp = int(stamp(d.date, 10).timestamp())
    ticker = struct.pack("<BHBI fI", 2, 16, 0, 13, 23000, timestamp)
    packet = bytearray(162)
    struct.pack_into("<BHBI fHI", packet, 0, 8, 162, 2, 66691, 23100, 65, timestamp)
    struct.pack_into("<I", packet, 22, 2000)
    struct.pack_into("<I", packet, 34, 54000)
    struct.pack_into("<IIHHff", packet, 62, 130, 65, 2, 1, 23099.8, 23100.1)
    first, deriv = list(packets(ticker + bytes(packet)))
    assert first.code == "INDEX" and deriv.oi == 54000
    assert deriv.quote.bid == 23099.8 and deriv.quote.ask == 23100.1
    assert deriv.quote.valid(timestamp, 1, 65)
    assert not deriv.quote.valid(timestamp, 1, 130)
    assert not deriv.quote.valid(timestamp + 6, 1, 65)
    assert tape.update(first, timestamp + 6) is None
    assert tape.update(first, timestamp) == "INDEX"
    tape.update(deriv, timestamp)
    tape.update(Tick("66691", 23104, timestamp + 2, 2130, 54065), timestamp + 2)
    tape.update(Tick("66691", 23104, timestamp + 2, 2130, 54065), timestamp + 2)
    assert list(d.bars[c.key][10]) == [23100, 23104, 23100, 23104, 130, 54065]
    tape.finalized = 10
    assert tape.update(Tick("66691", 23002, timestamp + 3, 2530, 54065), timestamp + 3) is None
    assert list(packets(b"bad")) == []
    with pytest.raises(SessionError):
        list(packets(struct.pack("<BHBIH", 50, 10, 2, 0, 807)))


def test_end_to_end_sync_checks_coverage_resumes_and_keeps_imported_rows(monkeypatch, tmp_path):
    from dataclasses import asdict

    from niftydesk import history

    iso = "2026-04-02"
    metadata = reference_data()
    call = Contract("CE", "2026-04-07", 23000, 65, 0.05, "W", "41")
    metadata["contracts"].append(asdict(call))
    metadata["ranges"][call.key] = [50, 125]
    requests = []
    settled = [False]

    class FixtureClient:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def profile(self):
            requests.append("profile")

        def history(self, contract, begin, end):
            assert begin == end == iso
            requests.append(contract.kind)
            assert contract == INDEX
            return rolling(iso, [23001] * 375, [0] * 375)

        def rolling(self, when, series, kind, offset):
            assert when == iso and series == "W"
            requests.append((kind, offset))
            if kind == "CE" and not settled[0]:
                raise DataError("Missing option candles")
            if offset:
                return {}
            return rolling(iso, [83] * 375, [23000] * 375)

    monkeypatch.setattr(history, "reference", lambda *_: metadata)
    monkeypatch.setattr(history, "Dhan", FixtureClient)
    m = Market(tmp_path)
    m.import_csv(csv_file(tmp_path / "partial.csv", [index_row(15)]))

    def sync():
        return history.sync(m, iso, iso, depth=1, resume=True, progress=lambda *_: None)

    assert "1 with coverage warnings" in sync()
    assert m.overview()[0]["priced"] == {"INDEX": 366, "CE": 0, "PE": 366}
    assert len([v for v in requests if isinstance(v, tuple)]) == 6
    assert m.get(iso).index[0, C] == 23000
    assert m.get(iso).index[1, C] == 23001
    settled[0] = True
    assert "0 with coverage warnings" in sync()
    assert m.overview()[0]["priced"] == {"INDEX": 366, "CE": 366, "PE": 366}
    assert m.get(iso).bars[call.key][372, C] == 83
    n = len(requests)
    assert "0 sessions saved" in sync()
    assert requests[n:] == ["profile", "INDEX"]
    assert len(list(m.folder.glob("*.parquet"))) == 1


def test_coverage_requires_price_and_volume_on_the_same_contract():
    day = Day("2026-04-02")
    for strike, mins in [(23000, [0, 1, 3]), (23050, [2, 3])]:
        c = Contract("CE", "2026-04-07", strike, 65, 0.05, "W")
        insert_bars_source = rolling(day.date, [100, 102, 101, 100], [strike] * 4)
        day.add(c)
        insert_bars_source["volume"] = [65 if i in mins else 0 for i in range(4)]
        insert_bars(day, insert_bars_source, c)
    union, single = day.coverage(3)
    assert union["CE"] == 4
    assert single["CE"] == 3
    assert day.close == 390
    assert np.isnan(day.bars[c.key][0, C])
