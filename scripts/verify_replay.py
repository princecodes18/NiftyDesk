"""Check every included holdout session against the incremental paper engine."""

import tempfile
from pathlib import Path

from niftydesk.runtime import Runtime


def verify(root: Path):
    desk = Runtime(root)
    report = desk.report
    assert set(report["accounts"]) == {"Options"}
    fields = [
        "date",
        "contract",
        "book",
        "side",
        "entry_time",
        "exit_time",
        "entry",
        "exit",
        "qty",
        "stop",
        "risk",
        "required",
        "reason",
        "gross",
        "fees",
        "net",
        "slippage",
        "signal",
    ]

    def identity(trade):
        return tuple(trade[field] for field in fields)

    sessions, trades = 0, 0
    for d in report["coverage"]:
        iso = d["date"]
        if iso < report["replay_start"]:
            continue
        desk.start_replay(iso, 1, True)
        for _ in range(desk.session["cutoff"] + 1):
            desk.engine.step()
        assert desk.session["status"] == "finished", iso
        assert set(desk.session["books"]) == {"Options"}
        assert all(t["kind"] in ("CE", "PE") and t["side"] == "Long" for t in desk.session["trades"])
        for name, account in report["accounts"].items():
            expected = [identity(t) for t in account["trades"] if t["date"] == iso]
            actual = [identity(t) for t in desk.session["trades"] if t["book"] == name]
            assert expected == actual, (iso, name, expected, actual)
            equity = next(row["equity"] for row in account["curve"] if row["date"] == iso)
            assert desk.engine.view()["books"][name]["balance"] == equity, (iso, name, equity)
            trades += len(expected)
        sessions += 1
    desk.stop()
    assert sessions and trades
    print(
        f"Reconciled all {trades} trades and daily options balances across {sessions} synthetic holdout sessions."
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp))
