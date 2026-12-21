"""The independent recomputation must fail on a changed accounting fact."""

import pytest

from niftydesk.domain import Settings
from niftydesk.ict_v1.audit import _check_day, _period
from niftydesk.ict_v1.examples import reversal
from niftydesk.ict_v1.replay import historical
from niftydesk.ict_v1.results import account_report


@pytest.mark.parametrize(
    ("field", "wrong"),
    [
        ("entry", 99),
        ("exit", 101),
        ("reason", "Stop loss"),
        ("qty", 130),
        ("stop", 70),
        ("expiry", "2026-07-07"),
        ("charges", {}),
        ("fees", 0),
        ("net", 0),
        ("balance", 500000),
    ],
)
def test_independent_fill_audit(field, wrong):
    h, d = reversal()
    ev, account = historical(d, h, "raid")
    entry = next(e for e in ev if e.kind == "signal")
    signals = {("raid", entry.date, entry.minute): entry.record()}
    _check_day(d, "raid", account.trades, 1, Settings(), 500000, signals)
    corrupt = {**account.trades[0], field: wrong}
    with pytest.raises(ValueError, match="Audit mismatch"):
        _check_day(d, "raid", [corrupt], 1, Settings(), 500000, signals)


def test_independent_period_audit():
    h, d = reversal()
    _, account = historical(d, h, "raid")
    part = account_report(
        account, {d.date: {"PE": 1}}, {}, capital=500000, cfg_hash="fixture", slippage=1
    )["all"]
    _period(part, account.trades, 500000)
    part["metrics"]["expectancy"] += 0.01
    with pytest.raises(ValueError, match="expectancy"):
        _period(part, account.trades, 500000)
