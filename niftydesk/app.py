"""Loopback-only HTTP interface for the bundled dashboard."""

from __future__ import annotations

import gzip
import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StrictBool, model_validator

from .dhan import DataError, Dhan
from .domain import BUCKETS, BacktestMode, Settings, Strict
from .downloads import csv_download
from .history import check_candles
from .ict.api import router as ict_router
from .ict.premium import MAX_LOTS, STRATEGY
from .ict.study import StrategyChoice
from .market import CSV_COLUMNS
from .nse import PACK_LIMIT, import_pack
from .nse import check as check_contracts
from .runtime import PROJECT, Runtime


class ResearchRequest(Strict):
    source: Literal["demo", "market"]
    start: date
    end: date
    settings: Settings
    mode: BacktestMode = "strict"
    strategy: StrategyChoice = "ranked"
    verified_contracts: StrictBool = False
    daily_target: float | None = Field(default=None, gt=0, le=1e9, strict=True)

    @model_validator(mode="after")
    def check_strategy(self):
        if self.daily_target is not None and self.strategy != STRATEGY:
            raise ValueError("Only the raid premium study has a daily profit target.")
        if self.strategy == STRATEGY and self.settings.max_lots > MAX_LOTS:
            raise ValueError("The raid premium study accepts up to six lots.")
        if self.strategy == "ranked" and self.verified_contracts:
            raise ValueError("The ranked breakout does not use an ICT verification flag.")
        if self.strategy != "ranked" and self.mode != "strict":
            raise ValueError("ICT V1 cannot exclude an unpriced position.")
        if self.verified_contracts and (self.source != "market" or self.strategy == "diagnose"):
            raise ValueError("Verify exact contracts only for a local ICT option study.")
        return self


class Select(Strict):
    id: str
    account: str | None = None


class Stream(Strict):
    strategy: Literal["ranked"] = "ranked"


class Replay(Strict):
    date_iso: date | None = None
    speed: Literal[1, 5, 15, 30] = 5
    use_report: bool = True


class Command(Strict):
    action: Literal[
        "pause", "resume", "step", "speed", "pause_entries", "enable", "flatten", "disconnect"
    ]
    speed: Literal[1, 5, 15, 30] = 5


class SyncRequest(Strict):
    start: date
    end: date
    products: set[Literal["Options"]] = Field(default_factory=lambda: {"Options"}, min_length=1)
    depth: int = Field(default=3, ge=1, le=10)
    resume: bool = True
    repair_only: bool = False


class CheckDate(Strict):
    date_iso: date


def create_app(root: Path | None = None):
    @asynccontextmanager
    async def lifespan(app):
        rt = Runtime(root or Path(os.getenv("NIFTYDESK_HOME", PROJECT / "data")))
        app.state.runtime = rt
        rt.start()
        try:
            yield
        finally:
            rt.stop()

    app = FastAPI(title="NiftyDesk", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def protect(request, call_next):
        origin = request.headers.get("origin")
        allowed = {"localhost", "127.0.0.1", "::1"}
        if request.url.hostname not in allowed:
            return JSONResponse({"detail": "This dashboard is local only."}, 403)
        if request.method not in ("GET", "HEAD") and (
            request.headers.get("X-NiftyDesk") != "1"
            or (origin and urlsplit(origin).netloc != request.headers.get("host"))
        ):
            return JSONResponse({"detail": "Use the local dashboard to submit this request."}, 403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'"
        )
        return response

    @app.exception_handler(ValueError)
    @app.exception_handler(DataError)
    def bad_request(request, exc):
        return JSONResponse({"detail": str(exc)[:300]}, 400)

    @app.exception_handler(RequestValidationError)
    def invalid(request, exc):
        err = exc.errors()[0]
        return JSONResponse({"detail": f"{err['loc'][-1]} — {err['msg']}"}, 422)

    app.include_router(ict_router)

    @app.get("/api/state")
    def state():
        return app.state.runtime.state()

    @app.get("/api/report")
    def report(request: Request, run_id: str | None = None):
        # Market reports return only the appropriate view, never a mixed archive from disk.
        key, data = app.state.runtime.visible_report(run_id)
        payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
        headers = {"X-Run": key, "Vary": "Accept-Encoding"}
        if "gzip" in request.headers.get("accept-encoding", ""):
            headers["Content-Encoding"] = "gzip"
            payload = gzip.compress(payload, compresslevel=1, mtime=0)
        return Response(payload, media_type="application/json", headers=headers)

    @app.get("/api/runs")
    def runs():
        return app.state.runtime.list_runs()

    @app.post("/api/select")
    def select(params: Select):
        rt = app.state.runtime
        rt.select(params.id, params.account)
        return rt.state()

    @app.get("/api/market")
    def market():
        return app.state.runtime.market.overview()

    @app.get("/api/paper-history")
    def history():
        return app.state.runtime.paper_history()

    @app.get("/api/template.csv")
    def template():
        return csv_download([CSV_COLUMNS], "nifty-minute-template.csv")

    @app.get("/api/trades.csv")
    def journal(
        scope: Literal["model", "ATM", "ITM", "OTM", "paper"] = "model",
        book: Literal["Options", "all"] = "all",
    ):
        rt = app.state.runtime
        with rt.lock:
            rt.require_breakout()
            report = rt.report
        if scope == "paper":
            trades = [
                {**t, "backtest_mode": item["backtest_mode"]}
                for item in rt.paper_history()
                for t in item["trades"]
            ]
        elif scope == "model":
            trades = report["accounts"]["Options"]["trades"]
        else:
            trades = report["shadows"][scope]["trades"]
        fields = [
            "date",
            "entry_time",
            "exit_time",
            "book",
            "symbol",
            "side",
            "expiry_day",
            "series",
            "bucket",
            "qty",
            "entry",
            "stop",
            "exit",
            "predicted",
            "gross",
            "fees",
            "slippage",
            "net",
            "reason",
            "signal",
            "brokerage",
            "exchange_ipft",
            "sebi",
            "gst",
            "stt",
            "stamp",
            "holdout",
            "backtest_mode",
        ]
        rows = [fields]
        for t in sorted(trades, key=lambda x: (x["date"], x["entry_time"])):
            if book in ("all", t["book"]):
                row = {
                    **t,
                    **t["charges"],
                    "backtest_mode": t.get("backtest_mode", report["mode"]),
                }
                rows.append([row.get(k) for k in fields])
        return csv_download(rows, "nifty-trades.csv")

    @app.get("/api/gaps.csv")
    def gaps(run_id: str | None = None):
        """One row per unpriced position in each simulation. No fabricated exit or P&L."""
        rt = app.state.runtime
        with rt.lock:
            rt.require_breakout()
            if run_id is not None and run_id != rt.current:
                raise ValueError("The selected report changed. Refresh before exporting.")
            report = rt.report
        account = report["accounts"]["Options"]
        simulations = {
            "ML model": account["metrics"],
            "Double slippage": account["stress"],
            "Momentum": account["momentum"],
            **{b: report["shadows"][b]["metrics"] for b in BUCKETS},
        }
        fields = [
            "backtest_mode",
            "simulation",
            "status",
            "date",
            "entry_time",
            "gap_time",
            "symbol",
            "kind",
            "expiry",
            "strike",
            "series",
            "bucket",
            "qty",
            "lot",
            "entry",
            "stop",
            "risk",
            "holdout",
            "reason",
        ]
        rows = []
        for label, summary in simulations.items():
            for status in ("unresolved", "excluded"):
                for gap in summary.get(status, []):
                    rows.append(
                        {
                            **gap,
                            "backtest_mode": report["mode"],
                            "simulation": label,
                            "status": status,
                            "entry_time": gap["time"],
                            "holdout": report["full"] and gap["date"] >= report["replay_start"],
                        }
                    )
        rows.sort(key=lambda row: (row["date"], row["entry_time"]))
        return csv_download(
            [fields, *([row.get(key) for key in fields] for row in rows)],
            f"nifty-{report['mode']}-gaps.csv",
        )

    @app.post("/api/settings")
    def settings(params: Settings):
        rt = app.state.runtime
        rt.configure(params)
        return rt.state()

    @app.post("/api/research")
    def research(params: ResearchRequest):
        return app.state.runtime.research(
            params.source,
            params.start.isoformat(),
            params.end.isoformat(),
            params.settings,
            mode=params.mode,
            strategy=params.strategy,
            verified_contracts=params.verified_contracts,
            daily_target=params.daily_target,
        )

    @app.post("/api/check")
    def check():
        app.state.runtime.require_breakout()
        with Dhan() as client:
            client.profile()
        return {"message": "Token accepted. Use Test Dhan candles to check price data for one date."}

    @app.post("/api/check/candles")
    def probe_dhan(params: CheckDate):
        rt = app.state.runtime
        rt.require_breakout()
        if rt.job and rt.job["status"] == "running":
            raise ValueError("Wait for the current job to finish before testing Dhan.")
        return check_candles(params.date_iso.isoformat(), rt.root / "reference")

    @app.post("/api/sync")
    def sync(params: SyncRequest):
        return app.state.runtime.sync_job(params.model_dump(mode="json"))

    @app.post("/api/reference/check")
    def check_nse(params: CheckDate):
        rt = app.state.runtime
        rt.require_breakout()
        return check_contracts(params.date_iso.isoformat(), rt.root / "reference")

    @app.post("/api/reference/import")
    def load_nse(file: UploadFile):
        try:
            if not file.filename or not file.filename.lower().endswith(".zip"):
                raise ValueError("Choose a NiftyDesk reference pack or NSE F&O bhavcopy ZIP.")
            rt = app.state.runtime
            with rt.lock:
                rt.require_breakout()
                if rt.job and rt.job["status"] == "running":
                    raise ValueError("Wait for the current data or research job to finish.")
                return import_pack(
                    file.file.read(PACK_LIMIT + 1),
                    rt.root / "reference",
                    reconcile=rt.market.reconcile_references,
                )
        finally:
            file.file.close()

    @app.post("/api/import")
    def import_csv(file: UploadFile):
        rt = app.state.runtime
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise ValueError("Choose a .csv file.")
        path = rt.root / f"upload-{uuid.uuid4().hex}.csv"
        try:
            with path.open("xb") as writer:
                while block := file.file.read(1024 * 1024):
                    if writer.tell() + len(block) > 1024**3:
                        raise ValueError("Split the CSV into files smaller than 1 GiB each.")
                    writer.write(block)
            return rt.csv_job(path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        finally:
            file.file.close()

    @app.post("/api/cancel")
    def cancel():
        rt = app.state.runtime
        with rt.lock:
            if rt.job and rt.job["status"] == "running" and "result_id" not in rt.job:
                rt.cancel.set()
        return {"ok": True}

    @app.post("/api/replay")
    def replay(params: Replay):
        rt = app.state.runtime
        rt.start_replay(
            params.date_iso.isoformat() if params.date_iso else None, params.speed, params.use_report
        )
        return rt.state()

    @app.post("/api/control")
    def control(params: Command):
        rt = app.state.runtime
        rt.control(params.action, params.speed)
        return rt.state()

    @app.post("/api/stream")
    def stream(params: Stream | None = None, strategy: Literal["ranked"] | None = None):
        # Reject unsupported strategy choices before accessing even the credential flag.
        rt = app.state.runtime
        rt.start_stream()
        return rt.state()

    dist = PROJECT / "frontend" / "dist"
    app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False), name="assets")

    @app.get("/")
    def dashboard():
        if not (dist / "index.html").exists():
            return Response(
                "Run npm ci and npm run build in frontend/ before starting the dashboard.", 503
            )
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
