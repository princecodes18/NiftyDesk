"""ICT-only, local routes. All mutations pass through the app's origin and header middleware."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import Field, StrictBool, model_validator

from ..domain import Strict
from ..downloads import csv_download
from .study import Filters, encode

router = APIRouter(prefix="/api/ict")
Speed = Literal[1, 5, 15, 30]


class JournalPage(Filters):
    offset: int = Field(default=0, ge=0, le=10_000_000)
    limit: int = Field(default=20, ge=1, le=100)


class Start(Strict):
    run_id: str
    account: str
    date_iso: date
    speed: Speed = 5
    pause_on_fill: StrictBool = False
    play: StrictBool = True


class Control(Strict):
    run_id: str
    account: str
    replay_id: str
    action: Literal["pause", "resume", "step", "speed", "restart"]
    speed: Speed | None = None

    @model_validator(mode="after")
    def check_speed(self):
        if (self.action == "speed") != (self.speed is not None):
            raise ValueError("Use a speed only for the speed command.")
        return self


def selected(request: Request, run_id, account):
    rt = request.app.state.runtime
    with rt.lock:
        study = rt.ict.current()
        study.assert_current(run_id, account)
        return study


@router.get("/journal")
def journal(request: Request, params: Annotated[JournalPage, Query()]):
    study = selected(request, params.run_id, params.account)
    return study.journal(params, params.offset, params.limit)


@router.get("/trace")
def trace(request: Request, run_id: str, account: str, day: date):
    return selected(request, run_id, account).trace(day.isoformat())


@router.get("/trades.csv")
def export(request: Request, params: Annotated[Filters, Query()]):
    study = selected(request, params.run_id, params.account)
    return trades_csv(study, params)


def trades_csv(study, params):
    fields = [
        "run_id",
        "account",
        "strategy",
        "version",
        "source",
        "config_hash",
        "input_hash",
        "date",
        "holdout",
        "symbol",
        "contract",
        "kind",
        "expiry",
        "strike",
        "lot",
        "qty",
        "entry_time",
        "exit_time",
        "entry",
        "stop",
        "exit",
        "gross",
        "fees",
        "slippage",
        "net",
        "balance",
        "risk",
        "required",
        "reason",
        "signal",
        "decision",
        "entry_reference",
        "exit_reference",
        "exits",
        "index_levels",
        "evidence",
        "brokerage",
        "exchange_ipft",
        "gst",
        "sebi",
        "stamp",
        "stt",
    ]
    account = study.summary["accounts"].get(study.account)
    rows = [fields]
    for item in study.journal(params)["rows"]:
        data = {
            **item,
            **item["charges"],
            "run_id": study.id,
            "account": study.account,
            "strategy": study.setup,
            "source": study.summary["source"],
            "version": study.summary["version"],
            "config_hash": account["config_hash"],
            "input_hash": study.summary["input_hash"],
            "strike": item["contract"].split("/")[-1],
        }
        rows.append(
            [encode(data[f]) if isinstance(data.get(f), (list, dict)) else data.get(f) for f in fields]
        )
    return csv_download(rows, f"niftydesk-ict-{study.account}.csv")


@router.post("/replay")
def replay(request: Request, params: Start):
    rt = request.app.state.runtime
    with rt.lock:
        rt.ict.start(
            params.run_id,
            params.account,
            params.date_iso.isoformat(),
            params.speed,
            params.pause_on_fill,
            params.play,
        )
        return rt.state()


@router.post("/control")
def control(request: Request, params: Control):
    rt = request.app.state.runtime
    with rt.lock:
        rt.ict.control(**params.model_dump())
        return rt.state()
