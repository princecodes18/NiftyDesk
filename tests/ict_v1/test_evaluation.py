"""End-to-end checks, including the checkout's independent reference implementation."""

import json

import numpy as np
import pytest
from threadpoolctl import threadpool_limits

from niftydesk.backtest import run_research, splits
from niftydesk.domain import Settings
from niftydesk.ict_v1.config import V1
from niftydesk.ict_v1.evaluation import evaluate
from niftydesk.ict_v1.examples import history, reversal
from niftydesk.ict_v1.inputs import Source, open_source

DATES = (
    "2026-03-26",
    "2026-03-27",
    "2026-03-30",
    "2026-03-31",
    "2026-04-01",
    "2026-04-02",
    "2026-04-03",
    "2026-04-06",
)


def fixture_source(*, hole=False):
    def day(iso):
        if iso == DATES[5]:
            _, d = reversal()
            if hole:
                d.bars["2026-04-07/PE/24000"][21] = np.nan
        else:
            d = history()[0]
            d.date = iso
        return d

    return Source("synthetic_fixture", DATES, "fixture", day, True, True, DATES[0], DATES[-1])


def test_comparison():
    source = fixture_source()
    result = evaluate(source, reconcile=True)
    assert result["status"] == "SYNTHETIC_MECHANICS"
    assert len(result["accounts"]) == 21 and not result["full_chronology"]
    assert not result["real_performance_evaluated"]
    assert not any(t["holdout"] for t in result["folds"])
    assert result["reconciled_account_sessions"] == 64
    accounts = result["accounts"]
    for name, book in accounts.items():
        assert [d["date"] for d in book["curve"]] == list(DATES[-4:])
        assert book["all"]["opening"] == 500000
        assert book["holdout"] is None
        assert book["all"]["signals"] == book["all"]["fills"] + sum(book["all"]["rejected"].values())
        if name.startswith("ranked"):
            assert book["all"]["status"] == "unavailable"
            assert book["all"]["metrics"] is None
    assert accounts["cash"]["all"]["metrics"]["net"] == 0
    assert accounts["cash"]["all"]["metrics"]["profit_factor"] is None
    r = accounts["raid"]
    assert r["all"]["fills"] == r["all"]["PE"] == 1 and r["all"]["small_sample"]
    assert r["all"]["metrics"]["net"] == 255.71
    assert r["all"]["metrics"]["fees"] == 62.79
    assert r["all"]["metrics"]["profit_factor"] is None
    assert r["all"]["metrics"]["expectancy"] == 255.71
    assert r["months"]["2026-04"]["metrics"]["net"] == r["all"]["metrics"]["net"]
    assert accounts["raid.2x"]["all"]["metrics"]["slippage"] == 13
    assert accounts["raid.common"]["trades"][0]["reason"] == "Session close"
    json.dumps(result, allow_nan=False)
    assert evaluate(source, strategy="raid")["accounts"] == {"raid": r}


def test_missing_exposure_is_not_zero():
    study = evaluate(fixture_source(hole=True), strategy="raid", reconcile=True)
    arm = study["accounts"]["raid"]
    assert arm["all"]["status"] == "unresolved" and arm["all"]["metrics"] is None
    assert arm["all"]["fills"] == 1 and arm["all"]["closed"] == 0
    assert arm["unresolved"][0]["net"] is None
    assert not arm["trades"] and arm["incomplete_months"] == 1
    incomplete = [x for x in arm["curve"] if x["incomplete"]]
    assert len(incomplete) == 3
    assert all(x["equity"] is None and x["net"] is None for x in incomplete)
    assert incomplete[0]["settled_net"] == 0 and incomplete[0]["settled_equity"] == 500000
    assert arm["months"]["2026-04"]["metrics"] is None


def test_frozen_dates():
    with open_source() as source:
        folds, full = splits(list(source.dates), source.start, source.end)
    assert full and len(source.dates) == 521 and len(folds) == 10
    assert len(folds[0][0]) == 260
    assert folds[0][1][0] == V1.test_start
    assert sum(len(t) for _, t, _ in folds) == 261
    assert folds[-1][1][0] == V1.holdout_start
    assert len(folds[-1][1]) == 65 and folds[-1][2]
    assert all(max(train) < min(test) for train, test, _ in folds)


def test_reference_parity():
    # Tiny, fixed software check inside the initial seed period only.
    with open_source(start="2024-12-01", end="2024-12-12") as source, threadpool_limits(limits=1):
        days = [source.get(d) for d in source.dates]
        reference = run_research(
            days, source.start, source.end, Settings(), source="demo", count=len(days)
        )
        study = evaluate(source)
        twice = run_research(
            days, source.start, source.end, Settings(slippage_ticks=2), source="demo", count=len(days)
        )
    a = reference["accounts"]["Options"]
    assert a["trained"]
    actual = study["accounts"]
    assert actual["ranked"]["trades"] == a["trades"]
    for arm, expected in (
        ("ranked", a["metrics"]),
        ("ranked.2x", a["stress"]),
        ("momentum", a["momentum"]),
        ("momentum.2x", twice["accounts"]["Options"]["momentum"]),
    ):
        got = actual[arm]["all"]["metrics"]
        for key in ("net", "gross", "fees", "slippage", "trades", "drawdown", "win_pct", "expectancy"):
            assert got[key] == expected[key], (arm, key)


def test_short_sample():
    with open_source(start="2024-12-02", end="2024-12-05") as source:
        result = evaluate(source, strategy="raid")
    assert result["status"] == "FEWER_THAN_SIX_DATES"
    assert not result["option_evaluation"] and not result["accounts"]
    assert result["diagnostics"]["raid"]["rejections"]["INSUFFICIENT_HISTORY"] == 3


def test_duplicate_dates_are_rejected():
    source = Source("test", ("2025-04-01",) * 6, "test", None, True, True, "2025-04-01", "2025-04-01")
    with pytest.raises(ValueError, match="unique"):
        evaluate(source)
