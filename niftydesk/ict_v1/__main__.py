"""Offline CLI. Run with python -m niftydesk.ict_v1 --help."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .config import V1, default_settings
from .report import inspect_day, render, write_report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m niftydesk.ict_v1",
        description="NIFTY 50 research only. No broker or production app access.",
    )
    cmds = p.add_subparsers(dest="command", required=True)
    for name, desc in (
        ("run", "One native setup"),
        ("compare", "All V1 comparisons"),
        ("diagnose", "Index events only on every supplied date"),
    ):
        sub = cmds.add_parser(name, help=desc)
        if name == "run":
            sub.add_argument("strategy", choices=V1.series)
        inputs = sub.add_mutually_exclusive_group()
        inputs.add_argument("--csv", type=Path, help="A private copy in NiftyDesk minute format")
        inputs.add_argument(
            "--snapshots", type=Path, help="A directory of copied NiftyDesk daily Parquet files"
        )
        sub.add_argument(
            "--verified-contracts",
            action="store_true",
            help="I verified the supplied option tapes, identity, lots and front chain",
        )
        sub.add_argument("--start", help="First supplied date, YYYY-MM-DD, inclusive")
        sub.add_argument("--end", help="Last supplied date, YYYY-MM-DD, inclusive")
        sub.add_argument("--settings", type=Path, help="JSON object overriding V1's frozen Settings")
        sub.add_argument(
            "--output", type=Path, help="New private directory for summary.md and study.json"
        )
        if name != "diagnose":
            sub.add_argument(
                "--reconcile",
                action="store_true",
                help="Check each ICT account against incremental replay",
            )
    sub = cmds.add_parser("trace", help="One invented fixture from candles to journal")
    sub.add_argument("strategy", choices=V1.series, nargs="?", default="raid")
    sub.add_argument("--quotes", action="store_true", help="Process a simulated price and depth feed")
    sub = cmds.add_parser("inspect", help="Extract a dated trace from a saved local study")
    sub.add_argument("folder", type=Path)
    sub.add_argument("account", help="For example raid or pm_sweep.common")
    sub.add_argument("date", help="One evaluation date in YYYY-MM-DD")
    sub = cmds.add_parser(
        "audit", help="Recompute prices and totals for a full demo compare --reconcile study"
    )
    sub.add_argument("folder", type=Path)
    return p


def main(argv: list[str] | None = None) -> int:
    p = parser()
    args = p.parse_args(argv)
    try:
        if args.command == "audit":
            from .audit import audit

            obj = audit(args.folder)
        elif args.command == "inspect":
            obj = inspect_day(args.folder, args.account, args.date)
        elif args.command == "trace":
            from .trace import trace

            obj = trace(args.strategy, quotes=args.quotes)
        else:
            from ..domain import Settings
            from .evaluation import evaluate
            from .inputs import open_source

            if args.output and args.output.exists():
                raise ValueError("Output directory already exists. Use a fresh destination.")
            cfg = default_settings()
            if args.settings:
                updates = json.loads(args.settings.read_text(encoding="utf-8-sig"))
                if not isinstance(updates, dict):
                    raise ValueError("Settings must be a JSON object.")
                cfg = Settings.model_validate({**cfg.model_dump(), **updates}, strict=True)
            with open_source(
                csv=args.csv,
                snapshots=args.snapshots,
                verified_contracts=args.verified_contracts,
                start=args.start,
                end=args.end,
            ) as source:
                report = evaluate(
                    source,
                    strategy=getattr(args, "strategy", None),
                    settings=cfg,
                    signals_only=args.command == "diagnose",
                    reconcile=getattr(args, "reconcile", False),
                )
            if args.output:
                write_report(report, args.output)
            print(render(report, detailed=False))
            return 0
        print(json.dumps(obj, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
