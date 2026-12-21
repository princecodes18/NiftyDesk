"""Reproducible aggregate views. Store the underlying journal only at explicit local output."""

from __future__ import annotations

import json
from pathlib import Path


def _fmt(value) -> str:
    if value is None:
        return "—"
    return f"{value:,.2f}" if isinstance(value, float) else str(value)


def _table(head: list, rows: list) -> str:
    def row(values):
        return "| " + " | ".join(_fmt(x) for x in values) + " |"

    return "\n".join([row(head), row(["---"] + ["---:"] * (len(head) - 1)), *(row(x) for x in rows)])


def _reasons(counts: dict) -> str:
    return ", ".join(f"{k} × {v}" for k, v in sorted(counts.items())) or "—"


def _performance(books: dict, period: str) -> str:
    rows = []
    for name, book in books.items():
        part = book[period]
        if not part:
            continue
        m = part["metrics"] or {}
        flag = " *" if part["small_sample"] and name != "cash" else ""
        rows.append(
            [
                name + flag,
                part["signals"],
                part["fills"],
                f"{part['CE']}/{part['PE']}",
                part["closed"],
                part["unresolved"],
                m.get("gross"),
                m.get("fees"),
                m.get("slippage"),
                m.get("net"),
                m.get("expectancy"),
                m.get("win_pct"),
                m.get("profit_factor"),
                m.get("drawdown_inr"),
                m.get("drawdown"),
                part["status"],
            ]
        )
    return _table(
        [
            "Account",
            "Signals",
            "Fills",
            "CE/PE",
            "Closed",
            "Open",
            "Gross",
            "Fees",
            "Slip",
            "Net",
            "Mean",
            "Win %",
            "PF",
            "Max DD",
            "DD %",
            "Status",
        ],
        rows,
    )


def render(report: dict, *, detailed: bool = True) -> str:
    dates = report["test_dates"]
    evaluations = report["accounts"]
    synthetic = report["synthetic"]
    cov = report["coverage"]
    eligible = report["eligible_sessions"]
    n = sum(not c["index_complete"] for c in cov)
    a = sum(c["priced"]["CE"] == 0 for c in cov)
    b = sum(c["priced"]["PE"] == 0 for c in cov)
    incomplete = sum(any(x < c["expected"] for x in c["longest"].values()) for c in cov)
    title = "Synthetic mechanics only" if synthetic else "Private input study"
    msg = (
        "Artificial index and option bars. Real NIFTY option performance is unevaluated."
        if synthetic
        else "Source provenance and completeness depend on the supplied private copy."
    )
    parts = [
        f"# ICT Strategy Pack {report['version']} · {title}",
        f"**{report['status']}** · {msg}",
        (
            f"{report['source']} covers {report['sessions']} supplied sessions from {report['first']} "
            f"through {report['last']}. The observation window covers {len(dates)} sessions from "
            f"{dates[0]} through {dates[-1]}. {eligible} met the shared opening and history requirements."
        ),
        (
            f"There were {n} incomplete full-session index tapes, {a} dates without a priced front CE and "
            f"{b} without a priced front PE. On {incomplete} dates at least one instrument class lacked "
            "a single tape covering every minute through cutoff. Coverage cannot guarantee a specific fill. "
            f"Calendar gaps over 15 days total {len(report['calendar_gaps_over_15_days'])}."
        ),
        f"Config manifest `{report['freeze_hash']}`  \nInput fingerprint `{report['input_hash']}`",
    ]
    if report["folds"]:
        parts.append(
            "The last three months use one frozen holdout fit."
            if report["full_chronology"]
            else "Exploratory chronology only. No separate holdout qualifies."
        )
    if evaluations:
        cfg = report["settings"]
        parts.extend(
            [
                "## Independent options accounts",
                (
                    f"INR {cfg['capital']:,.2f} per account. Do not sum them. Base slippage is "
                    f"{cfg['slippage_ticks']} tick(s) per side. The .2x rows repeat with doubled slippage. "
                    "The .common rows replace the index exit by the next opposite completed 15m trend. "
                    "Ranked uses real breakout forecasts only where trained."
                ),
                (
                    "INR amounts except percentages, counts and profit factor (PF). Gross includes slip. "
                    "Fees reduce gross to net. Mean is net per closed trade. DD measures closed-equity drawdown. "
                    "A dash denotes an undefined or withheld measure. An asterisk flags fewer than 30 closes. "
                    "Unavailable and incomplete books have no complete performance totals."
                ),
                "### Entire evaluation",
                _performance(evaluations, "all"),
            ]
        )
        if report["full_chronology"]:
            held = report["folds"][-1]
            parts.extend(
                [
                    f"### Frozen holdout · {held['test_start']} to {held['test_end']}",
                    _performance(evaluations, "holdout"),
                ]
            )
        if report["reconciled_account_sessions"]:
            parts.append(
                f"Historical and incremental ICT journals, signals, rejections and balances matched "
                f"across {report['reconciled_account_sessions']:,} account-sessions."
            )
    else:
        parts.append("Index diagnostics only. No option performance was evaluated.")
    if not detailed and evaluations:
        return "\n\n".join(parts) + "\n"
    parts.extend(
        [
            "## Index decisions",
            (
                "A setup rejection occurs before the option account sees a signal. It includes expired patterns. "
                "Account rejections below occur after a signal. Counts include days with no trades."
            ),
            _table(
                ["Setup", "Bullish", "Bearish", "Setup rejections"],
                [
                    [
                        name,
                        obs["signals"].get("CE", 0),
                        obs["signals"].get("PE", 0),
                        _reasons(obs["rejections"]),
                    ]
                    for name, obs in report["diagnostics"].items()
                ],
            ),
        ]
    )
    if not evaluations:
        return "\n\n".join(parts) + "\n"
    parts.extend(
        [
            "## Execution and monthly stability",
            _table(
                ["Account", "Up / down / flat months", "Incomplete", "Rejections by reason"],
                [
                    [
                        name,
                        f"{book['positive_months']} / {book['negative_months']} / {book['flat_months']}",
                        book["incomplete_months"],
                        _reasons(book["all"]["rejected"]),
                    ]
                    for name, book in evaluations.items()
                ],
            ),
        ]
    )
    months = list(next(iter(evaluations.values()))["months"])
    for i in range(0, len(months), 6):
        period = months[i : i + 6]
        parts.append(
            _table(
                ["Net INR", *period],
                [
                    [name, *[(book["months"][m]["metrics"] or {}).get("net") for m in period]]
                    for name, book in evaluations.items()
                ],
            )
        )
    if report["folds"]:
        parts.extend(
            [
                "## Chronology",
                _table(
                    [
                        "Initial or expanding training period",
                        "Test period",
                        "Test dates",
                        "Ranked examples",
                        "Holdout",
                    ],
                    [
                        [
                            f"{f['train_start']} – {f['train_end']}",
                            f"{f['test_start']} – {f['test_end']}",
                            f["sessions"],
                            f.get("ranked_train_rows"),
                            "yes" if f["holdout"] else "no",
                        ]
                        for f in report["folds"]
                    ],
                ),
            ]
        )
    return "\n\n".join(parts) + "\n"


def write_report(report: dict, folder: Path) -> None:
    """Refuse to overwrite any earlier study. No source candles or raw quotes saved."""
    folder.mkdir(exist_ok=False, parents=True, mode=0o700)
    (folder / ".gitignore").write_text("*\n", encoding="utf8")
    with (folder / "study.json").open("x", encoding="utf8") as f:
        json.dump(report, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        f.write("\n")
    (folder / "summary.md").write_text(render(report), encoding="utf8")


def inspect_day(folder: Path, account: str, date: str) -> dict:
    report = json.loads((folder / "study.json").read_text(encoding="utf8"))
    if date not in report["test_dates"]:
        raise ValueError("Date outside this study's observation window.")
    name = account.split(".")[0]
    book = report["accounts"].get(account)
    if book is None and (report["accounts"] or account not in report["diagnostics"]):
        raise ValueError("Unknown account in this study.")

    def take(rows):
        return [x for x in rows if x["date"] == date]

    data = report["diagnostics"].get(name, {})
    out = {
        "source": report["source"],
        "status": report["status"],
        "account": account,
        "date": date,
        "events": take(data.get("events", [])),
        "coverage": take(report["coverage"]),
    }
    if book:
        out.update(
            config_hash=book["config_hash"],
            trades=take(book["trades"]),
            decisions=take(book["decisions"]),
            balance=take(book["curve"]),
            unresolved=take(book["unresolved"]),
        )
    return out
