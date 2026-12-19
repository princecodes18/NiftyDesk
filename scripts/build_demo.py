"""Recompute the default synthetic report with the same engine as the UI."""

import gzip
import json
import time
from pathlib import Path

from niftydesk.backtest import run_research
from niftydesk.demo import END, START, dates, synthetic_day
from niftydesk.domain import Settings

if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "demo"
    now = time.monotonic()
    report = run_research(
        map(synthetic_day, dates()),
        START,
        END,
        Settings(),
        source="demo",
        count=len(list(dates())),
        output=path,
    )
    for book, account in report["accounts"].items():
        print(book, account["metrics"])
    print("Elapsed seconds", round(time.monotonic() - now, 1))
    target = path / "report.json.gz"
    target.write_bytes(
        gzip.compress(json.dumps(report, allow_nan=False, separators=(",", ":")).encode(), mtime=0)
    )
    # Synthetic samples are never used to fit a streaming paper model.
    (path / "forward.npz").unlink(missing_ok=True)
