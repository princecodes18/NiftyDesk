"""Private-source interfaces exercised with invented data in temporary paths."""

import csv
import shutil

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from niftydesk.domain import clock
from niftydesk.ict_v1.evaluation import evaluate
from niftydesk.ict_v1.examples import history, reversal
from niftydesk.ict_v1.inputs import open_source
from niftydesk.market import CSV_COLUMNS, write_parquet


def copies():
    prior, d = reversal()
    before = history()[:2]
    before[0].date = "2026-03-26"
    before[1].date = "2026-03-27"
    return [*before, *prior, d]


def save_csv(path, *, options=True):
    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_COLUMNS)
        for d in copies():
            for key, contract in d.contracts.items():
                if not options and key != "INDEX":
                    continue
                for m, row in enumerate(d.bars[key][: d.close]):
                    writer.writerow(
                        [
                            d.date + " " + clock(m),
                            contract.kind,
                            contract.expiry,
                            contract.strike or "",
                            contract.series,
                            contract.lot,
                            contract.tick,
                            *(x if np.isfinite(x) else "" for x in row),
                            clock(d.close),
                            "",
                        ]
                    )


def test_index_only(tmp_path):
    path = tmp_path / "minutes.csv"
    save_csv(path, options=False)
    for verified in (True, False):
        with open_source(csv=path, verified_contracts=verified) as source:
            result = evaluate(source, strategy="raid")
        assert not result["accounts"] and not result["option_evaluation"]
        assert result["status"] == ("NO_PRICED_OPTIONS" if verified else "CONTRACTS_NOT_VERIFIED")
        assert result["diagnostics"]["raid"]["signals"] == {"PE": 1}
    assert list(tmp_path.iterdir()) == [path]


def test_csv_replay_isolated(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("NIFTYDESK_HOME", str(home))
    path = tmp_path / "copy.csv"
    save_csv(path)
    data = path.read_bytes()
    with open_source(csv=path) as source:
        unverified = evaluate(source, strategy="raid")
    assert unverified["status"] == "CONTRACTS_NOT_VERIFIED" and not unverified["accounts"]
    with open_source(csv=path, verified_contracts=True) as source:
        result = evaluate(source, strategy="raid", reconcile=True)
    assert result["status"] == "USER_ATTESTED_CONTRACTS"
    assert result["accounts"]["raid"]["all"]["metrics"]["net"] == 255.71
    assert not home.exists() and path.read_bytes() == data


def test_csv_duplicate(tmp_path):
    path = tmp_path / "bad.csv"
    save_csv(path, options=False)
    with path.open("a", encoding="utf8") as f:
        f.write(path.read_text().splitlines()[-1] + "\n")
    with pytest.raises(ValueError, match="Duplicate contract"), open_source(csv=path):
        pass


def test_native_copies(tmp_path):
    for i, d in enumerate(copies()):
        write_parquet(d, tmp_path / f"{i}.parquet")
    with open_source(snapshots=tmp_path, verified_contracts=True) as source:
        result = evaluate(source, strategy="raid", reconcile=True)
        assert result["accounts"]["raid"]["all"]["metrics"]["net"] == 255.71
        (tmp_path / "5.parquet").touch()
        with (tmp_path / "5.parquet").open("ab") as f:
            f.write(b"x")
        with pytest.raises(ValueError, match="changed"):
            source.get(d.date)
    write_parquet(d, tmp_path / "5.parquet")
    shutil.copy(tmp_path / "5.parquet", tmp_path / "6.parquet")
    with pytest.raises(ValueError, match="Multiple snapshots"), open_source(snapshots=tmp_path):
        pass


def test_duplicate_snapshot_minute(tmp_path):
    path = tmp_path / "test.parquet"
    write_parquet(copies()[0], path)
    t = pq.read_table(path)
    pq.write_table(pa.concat_tables([t.slice(0, 1), t]), path)
    with pytest.raises(ValueError, match="Duplicate contract minute"), open_source(snapshots=tmp_path):
        pass


def test_empty_or_disordered(tmp_path):
    with pytest.raises(ValueError), open_source(snapshots=tmp_path):
        pass
    with pytest.raises(ValueError), open_source(start="2025-02-28", end="2025-02-25"):
        pass
    with pytest.raises(ValueError), open_source(verified_contracts=True):
        pass
