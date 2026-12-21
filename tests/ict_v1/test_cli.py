"""Use the offline entry point without app initialization or access to user files."""

import json

import pytest

from niftydesk.ict_v1.__main__ import main
from niftydesk.ict_v1.examples import EXAMPLES


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("quotes", [False, True])
def test_trace_cli(name, quotes, capsys):
    assert main(["trace", name] + (["--quotes"] if quotes else [])) == 0
    data = json.loads(capsys.readouterr().out)
    [trade] = data["journal"]
    assert trade["price_source"] == ("quote" if quotes else "candle")
    assert trade["predicted"] is None and trade["config_hash"] == data["config_hash"]
    assert data["events"][-1]["kind"] == "signal"
    assert "Invented" in data["provenance"] and not data["unresolved"]


def test_write_and_inspect(tmp_path, capsys):
    folder = tmp_path / "study"
    args = [
        "run",
        "raid",
        "--start",
        "2024-12-02",
        "--end",
        "2024-12-10",
        "--reconcile",
        "--output",
        str(folder),
    ]
    assert main(args) == 0
    assert "SYNTHETIC_MECHANICS" in capsys.readouterr().out
    source = (folder / "study.json").read_bytes()
    obj = json.loads(source)
    assert obj["reconciled_account_sessions"] == 3
    assert "Monthly" in (folder / "summary.md").read_text(encoding="utf8").title()
    iso = obj["test_dates"][0]
    assert main(["inspect", str(folder), "raid", iso]) == 0
    view = json.loads(capsys.readouterr().out)
    assert view["date"] == iso and all(e["date"] == iso for e in view["events"])
    assert view["balance"][0] == obj["accounts"]["raid"]["curve"][0]
    with pytest.raises(SystemExit):
        main(args)
    assert (folder / "study.json").read_bytes() == source


def test_settings(tmp_path, capsys):
    overrides = tmp_path / "risk.json"
    overrides.write_text('{"real_money":true}', encoding="utf8")
    args = ["diagnose", "--end", "2024-12-03", "--settings", str(overrides)]
    with pytest.raises(SystemExit):
        main(args)
    overrides.write_text('{"cutoff":"15:10","max_lots":1}', encoding="utf8")
    assert main(args) == 0
    assert "Index diagnostics only" in capsys.readouterr().out


def test_simulated_feed_stays_offline(monkeypatch):
    from niftydesk import dhan, feed
    from niftydesk.ict_v1.trace import trace

    def forbidden(*args, **kwargs):
        pytest.fail("Trace must never use any connected source")

    for module, names in (
        (dhan, ("credentials", "Dhan")),
        (feed, ("credentials", "Dhan", "connect", "stream", "live_session")),
    ):
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    result = trace("raid", quotes=True)
    assert result["orders"][0]["prior_premium"] == 100.95
    assert result["journal"][0]["entry"] == 101
    assert result["journal"][0]["exit"] == 100.95
