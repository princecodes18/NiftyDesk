"""Local application state, cancellable research jobs and restart-safe paper sessions."""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import closing
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from . import demo, feed, legacy
from .backtest import Models, run_research
from .dhan import DataError, SessionError, configured
from .domain import IST, BacktestMode, Day, Settings, minute_of
from .history import sync
from .ict import study as ict_study
from .ict.workspace import Workspace
from .ict_v1.config import default_settings
from .market import Market, read_parquet, write_parquet
from .paper import Paper, initial, paper_view

PROJECT = Path(__file__).resolve().parents[1]


class Cancelled(Exception):
    pass


def has_position(state):
    return bool(state and state["books"]["Options"]["order"] is not None)


class Runtime:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(exist_ok=True, parents=True)
        self.runs = root / "runs"
        self.runs.mkdir(exist_ok=True)
        self.market = Market(root)
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.cancel = threading.Event()
        self.task = None
        self.job = None
        self.active_feed = None
        self.engine = None
        self._model_cache = None
        with closing(self.db()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, metadata TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS paper(id TEXT PRIMARY KEY, snapshot TEXT)")
        self.settings = Settings(**legacy.settings(self.read("settings", {})))
        self.current = self.read("current", "demo")
        self.report = self._report(self.current)
        self.ict = Workspace(root)
        self.session = self._saved_paper("paper")
        if self.session and self.session["status"] not in ("finished", "incomplete"):
            if self.session["mode"] == "stream":
                self.session.update(
                    status="offline",
                    entries_paused=True,
                    message="Stream offline. Reconnect to receive executable quotes.",
                )
                acct = self.session["books"]["Options"]
                if acct["order"]:
                    acct["pending"] = acct["pending"] or "Session interrupted"
            else:
                self.session["status"] = "paused"
        self._expire_offline(datetime.now(IST))
        self.persist_session()

    def _expire_offline(self, now):
        """End disconnected sessions without inventing fills from another day."""
        state = self.session
        if not state or state["mode"] != "stream" or state["status"] != "offline":
            return
        if state["date"] < now.date().isoformat() or minute_of(now) >= 370:
            state.update(
                status="incomplete" if has_position(state) else "finished",
                message="Session ended without executable exit quotes."
                if has_position(state)
                else "Intraday session closed.",
            )
            self.persist_session()

    def db(self):
        return sqlite3.connect(self.root / "desk.sqlite", timeout=12)

    def read(self, key, default):
        with closing(self.db()) as db:
            row = db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def write(self, key, value):
        with closing(self.db()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO kv VALUES(?,?)", (key, json.dumps(value, allow_nan=False))
            )

    def _saved_paper(self, key):
        state = self.read(key, None)
        if state and "Futures" in state["books"]:
            # Persisting a resumed session replaces its journal entry. Retain
            # the original mixed state before projecting the active account.
            with closing(self.db()) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS legacy_paper(id TEXT PRIMARY KEY, snapshot TEXT)"
                )
                db.execute(
                    "INSERT OR IGNORE INTO legacy_paper VALUES(?,?)", (state["id"], json.dumps(state))
                )
        return legacy.paper(state)

    def persist_session(self):
        if not self.session:
            return
        payload = json.dumps(self.session, allow_nan=False, separators=(",", ":"))
        with closing(self.db()) as db, db:
            db.execute("INSERT OR REPLACE INTO kv VALUES('paper',?)", (payload,))
            db.execute("INSERT OR REPLACE INTO paper VALUES(?,?)", (self.session["id"], payload))
            if self.session["mode"] == "stream":
                # Replays must never reset live paper balances, risk locks or the
                # last processed minute when reconnecting to the same session.
                db.execute("INSERT OR REPLACE INTO kv VALUES('stream',?)", (payload,))

    def paper_history(self):
        with closing(self.db()) as db:
            rows = db.execute("SELECT snapshot FROM paper ORDER BY rowid DESC").fetchall()
        return [
            {
                "id": s["id"],
                "date": s["date"],
                "mode": s["mode"],
                "source": s["source"],
                "trades": s["trades"],
                "status": s["status"],
                "backtest_mode": s.get("backtest_mode", "strict") if s["mode"] == "replay" else None,
                "excluded": s.get("excluded", []),
            }
            for s in (legacy.paper(json.loads(row[0])) for row in rows)
        ]

    def folder(self, run_id):
        if run_id == "demo":
            return PROJECT / "demo"
        if len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
            raise ValueError("Invalid report identifier.")
        return self.runs / run_id

    def _report(self, run_id):
        path = self.folder(run_id) / "report.json.gz"
        if not path.exists():
            raise ValueError("Research run does not exist.")
        with gzip.open(path, "rt", encoding="utf-8") as src:
            return legacy.report(json.load(src))

    def visible_report(self, expected=None):
        """A study view never replaces the trained report used by the paper engine."""
        with self.lock:
            selected = self.ict.study
            key = selected.id if selected else self.current
            if expected is not None and key != expected:
                raise ValueError("Selected run changed. Refresh the dashboard.")
            if selected:
                return key, {**selected.summary, "selected_account": selected.account}
            return key, self.report

    def require_breakout(self):
        if self.ict.study:
            raise ValueError("ICT V1 is offline research only. Select a ranked breakout run first.")

    def state(self):
        with self.lock:
            self._expire_offline(datetime.now(IST))
            return {
                "run_id": self.ict.study.id if self.ict.study else self.current,
                "strategy": self.ict.study.summary["strategy"] if self.ict.study else "ranked",
                "ict": self.ict.state(),
                "ict_notice": self.ict.message,
                "ict_defaults": default_settings().model_dump(),
                "settings": self.settings.model_dump(),
                "dhan_configured": False if self.ict.study else configured(),
                "job": deepcopy(self.job),
                "paper": deepcopy(paper_view(self.session)) if self.session else None,
            }

    def list_runs(self):
        with closing(self.db()) as db:
            items = [
                {"strategy": "ranked", "mode": "strict", **json.loads(row[0])}
                for row in db.execute("SELECT metadata FROM runs ORDER BY rowid DESC")
            ]
        items.append(
            {
                "id": "demo",
                "source": "demo",
                "start": demo.START,
                "end": demo.END,
                "mode": "strict",
                "strategy": "ranked",
            }
        )
        with self.lock:
            return self.ict.list_runs() + items

    def select(self, run_id, account=None):
        if run_id.startswith(ict_study.PREFIX):
            with self.lock:
                if self.active_feed is not None:
                    raise ValueError("Disconnect the active paper stream before selecting ICT.")
                self.ict.choose(run_id, account)
            return
        if account is not None:
            raise ValueError("Account selection is only supported for ICT studies.")
        report = self._report(run_id)
        with self.lock:
            self.write("current", run_id)
            self.ict.leave()
            self.current, self.report = run_id, report

    def configure(self, cfg: Settings):
        with self.lock:
            self.require_breakout()
            if self.session and self.session["status"] not in ("finished", "incomplete"):
                if has_position(self.session):
                    raise ValueError("Flatten open positions before changing risk settings.")
                if self.session["status"] not in ("paused", "offline"):
                    raise ValueError("Pause replay or disconnect the stream before editing limits.")
            self.write("settings", cfg.model_dump())
            self.settings = cfg

    def _progress(self, ratio, message):
        if self.cancel.is_set() or self.closed.is_set():
            raise Cancelled
        with self.lock:
            self.job.update(progress=round(100 * ratio, 1), message=message)

    def _begin(self, kind, work, cleanup=None):
        with self.lock:
            if self.job and self.job["status"] == "running":
                raise ValueError("A data or research job is already running.")
            if self.active_feed is not None:
                raise ValueError("Disconnect the Dhan stream before running a data or research job.")
            self.cancel.clear()
            self.job = {
                "kind": kind,
                "status": "running",
                "progress": 0,
                "message": "Starting",
                "id": uuid.uuid4().hex,
            }

            def worker():
                stage = "complete"
                try:
                    message = work()
                except Cancelled:
                    stage = "cancelled"
                    message = (
                        "Cancelled. Previous study retained."
                        if kind == "ict"
                        else "Cancelled. Completed sync sessions are retained."
                    )
                except (DataError, ValueError, KeyError) as exc:
                    stage, message = "error", str(exc)[:320]
                except Exception as exc:  # noqa: BLE001 - sanitized job worker boundary
                    # Do not copy HTTP headers, URLs, account details or raw responses into app logs.
                    stage, message = (
                        "error",
                        f"Job failed ({type(exc).__name__}). Check data format and disk space.",
                    )
                finally:
                    if cleanup:
                        cleanup()
                with self.lock:
                    self.job.update(status=stage, message=message)
                    if stage == "complete":
                        self.job["progress"] = 100

            self.task = threading.Thread(target=worker, name="desk-worker", daemon=True)
            self.task.start()
            return dict(self.job)

    def csv_job(self, path):
        def load():
            n, skipped = self.market.import_csv(path, self._progress)
            suffix = f" Skipped {skipped:,} non-option contract rows." if skipped else ""
            return (
                f"Imported {n} {'session' if n == 1 else 'sessions'} into local Parquet storage."
                + suffix
            )

        return self._begin("import", load, lambda: path.unlink(missing_ok=True))

    def sync_job(self, params):
        with self.lock:
            self.require_breakout()
            return self._begin("sync", lambda: sync(self.market, progress=self._progress, **params))

    def _ict_research(self, source, start, end, cfg, strategy, verified, mode, daily_target):
        ict_study.validate_request(strategy, source, start, end, cfg, verified, mode, daily_target)
        key = ict_study.PREFIX + uuid.uuid4().hex

        def run():
            self._progress(0, "Preparing a private study")
            with self.lock:
                self.ict.initialize()
            # Always stage on the target filesystem. A cancelled, failed or partial
            # folder cannot be selected and never changes the legacy report pointer.
            stage = Path(tempfile.mkdtemp(prefix=".preparing-", dir=self.ict.root))
            try:
                meta = ict_study.prepare(
                    stage,
                    key,
                    self.market,
                    source,
                    start,
                    end,
                    cfg,
                    strategy,
                    verified,
                    self._progress,
                    daily_target,
                )
                with self.lock:
                    self._progress(0.995, "Publishing verified ICT study")
                    self.ict.publish(stage, meta)
                    self.job["result_id"] = key
                    summary = self.ict.study.summary
                suffix = (
                    "1 option account"
                    if len(summary["accounts"]) == 1
                    else f"{len(summary['accounts'])} independent accounts"
                    if summary["option_evaluation"]
                    else "Index diagnostics only · option performance withheld"
                )
                return f"ICT V1 saved · {summary['sessions']} sessions · {suffix}."
            except (Cancelled, ict_study.StudyError):
                raise
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                OverflowError,
                sqlite3.Error,
            ) as exc:
                raise ValueError(
                    "Could not verify ICT inputs or save the study. Check session dates, "
                    "active snapshots, candle values and available disk space."
                ) from exc
            finally:
                if stage.exists():
                    shutil.rmtree(stage, ignore_errors=True)

        return self._begin("ict", run)

    def research(
        self,
        source,
        start,
        end,
        cfg,
        *,
        mode: BacktestMode = "strict",
        strategy="ranked",
        verified_contracts=False,
        daily_target=None,
    ):
        if strategy != "ranked":
            return self._ict_research(
                source, start, end, cfg, strategy, verified_contracts, mode, daily_target
            )
        if daily_target is not None:
            raise ValueError("The daily profit target is only for the raid premium study.")
        if verified_contracts:
            raise ValueError("Contract verification belongs to an ICT market study.")
        if start >= end:
            raise ValueError("Select an end date after the start date.")
        if source == "demo" and (start < demo.START or end > demo.END):
            raise ValueError(f"Synthetic sessions span {demo.START} to {demo.END}.")
        if source == "market" and end >= datetime.now(IST).date().isoformat():
            raise ValueError("End real-data backtests on a completed prior session.")
        run_id = uuid.uuid4().hex
        target = self.folder(run_id)

        def run():
            try:
                if source == "demo":
                    sessions = list(demo.dates(start, end))
                    iterable = map(demo.synthetic_day, sessions)
                else:
                    sessions = [r["date"] for r in self.market.overview() if start <= r["date"] <= end]
                    iterable = map(self.market.get, sessions)
                report = run_research(
                    iterable,
                    start,
                    end,
                    cfg,
                    source=source,
                    count=len(sessions),
                    mode=mode,
                    output=target,
                    progress=self._progress,
                )
                report["strategy"] = "ranked"
                if source == "market":
                    # Freeze replay candles to the same version used during model evaluation.
                    replay = target / "sessions"
                    replay.mkdir()
                    for d in sessions:
                        if d >= report["replay_start"]:
                            self._progress(0.985, f"Saving {d} for replay")
                            write_parquet(self.market.get(d), replay / f"{d}.parquet")
                with gzip.open(target / "report.json.gz", "wt", encoding="utf-8") as f:
                    json.dump(report, f, separators=(",", ":"), allow_nan=False)
                summary = report["accounts"]["Options"]["metrics"]
                meta = {
                    "id": run_id,
                    "source": source,
                    "start": start,
                    "end": end,
                    "mode": mode,
                    "excluded": len(summary["excluded"]),
                    "suspended": bool(summary["unresolved"]),
                }
                with self.lock, closing(self.db()) as db, db:
                    db.execute("INSERT INTO runs VALUES(?,?)", (run_id, json.dumps(meta)))
                    db.execute("INSERT OR REPLACE INTO kv VALUES('current',?)", (json.dumps(run_id),))
                    self.ict.leave()
                    self.current, self.report = run_id, report
                if meta["suspended"]:
                    return f"{mode.title()} backtest saved · Trading stopped at an unpriced position."
                message = f"Backtest complete · {mode.title()} · {len(sessions)} sessions."
                if n := meta["excluded"]:
                    label = "trade" if n == 1 else "trades"
                    message += f" Excluded {n} model {label} with price gaps."
                return message
            except Exception:
                shutil.rmtree(target, ignore_errors=True)
                raise

        return self._begin("backtest", run)

    def _models(self, run_id, live=False):
        path = self.folder(run_id) / ("forward.npz" if live else "replay.npz")
        if not self._model_cache or self._model_cache[0] != path:
            self._model_cache = path, Models.read(path)
        return self._model_cache[1]

    def _replay(self, state):
        session = (
            demo.synthetic_day(state["date"])
            if state["source"] == "demo"
            else read_parquet(self.folder(state["run_id"]) / "sessions" / (state["date"] + ".parquet"))
        )
        return Paper(state, session, self._models(state["run_id"]))

    def _new_allowed(self):
        if has_position(self.session) and self.session["status"] != "incomplete":
            raise ValueError("Close the current paper position before starting another session.")
        if self.active_feed is not None:
            raise ValueError("Disconnect the current stream first.")
        if self.session and self.session["status"] == "playing":
            raise ValueError("Pause the current replay first.")

    def start_replay(self, iso, speed, use_report):
        with self.lock:
            self.require_breakout()
            self._new_allowed()
            report = self.report
            iso = iso or report["test_end"]
            if not any(d["date"] == iso and iso >= report["replay_start"] for d in report["coverage"]):
                raise ValueError("Replay requires a session from the final out-of-sample window.")
            cfg = Settings(**report["settings"]) if use_report else self.settings
            session = (
                demo.synthetic_day(iso)
                if report["source"] == "demo"
                else read_parquet(self.folder(self.current) / "sessions" / (iso + ".parquet"))
            )
            account = report["accounts"]["Options"]
            balances = {}
            if use_report:
                before = [x for x in account["curve"] if x["date"] < iso]
                balances["Options"] = before[-1]["equity"] if before else cfg.capital
            state = initial(session, cfg, "replay", report["source"], self.current, speed, balances)
            # Only a replay using its saved assumptions inherits the historical gap mode.
            state["backtest_mode"] = report["mode"] if use_report else "strict"
            if use_report and any(u["date"] < iso for u in account["metrics"].get("unresolved", [])):
                state["books"]["Options"]["blocked"] = True
                state["message"] = "Options suspended due to an earlier unresolved position."
            state.update(id=uuid.uuid4().hex, status="playing", use_report=use_report)
            self.engine = Paper(state, session, self._models(self.current))
            self.session = state
            self.persist_session()

    def control(self, command, speed=5):
        with self.lock:
            self.require_breakout()
            s = self.session
            if s is None or s["status"] in ("finished", "incomplete"):
                raise ValueError("Start a new paper session.")
            replay = s["mode"] == "replay"
            if replay and self.engine is None:
                self.engine = self._replay(s)
            if command == "pause" and replay:
                s["status"] = "paused"
            elif command == "resume" and replay:
                s["status"] = "playing"
            elif command == "step" and replay:
                s["status"] = "paused"
                self.engine.step()
            elif command == "speed" and replay:
                s["speed"] = speed
            elif command == "pause_entries":
                s["entries_paused"] = True
            elif command == "enable":
                if s["books"]["Options"]["pending"]:
                    raise ValueError("Wait until the pending exit has an executable quote.")
                s["entries_paused"] = False
            elif command == "flatten":
                if self.engine:
                    self.engine.flatten(time.time())
                else:
                    s["entries_paused"] = True
                    if has_position(s):
                        s["books"]["Options"]["pending"] = "Emergency exit"
            elif command == "disconnect" and not replay:
                if has_position(s):
                    raise ValueError("Flatten the paper position before disconnecting.")
                self.active_feed = None
                s.update(status="offline", entries_paused=True, message="Stream disconnected.")
            else:
                raise ValueError("Command unavailable in this session.")
            self.persist_session()

    def _clock(self):
        while not self.closed.is_set():
            delay = 0.1
            with self.lock:
                if self.session and self.session["status"] == "playing":
                    try:
                        self.engine.step()
                        self.persist_session()
                        delay = 1 / self.session["speed"]
                    except (
                        ValueError,
                        RuntimeError,
                        ArithmeticError,
                        LookupError,
                        OSError,
                        sqlite3.Error,
                    ):
                        self.session.update(
                            status="paused", message="Replay interrupted. Check the session data."
                        )
            self.closed.wait(delay)

    def _ict_clock(self):
        while not self.closed.is_set():
            delay = 0.1
            with self.lock:
                p = self.ict.player
                if p and p.status == "playing":
                    try:
                        self.ict.tick()
                        delay = 1 / p.speed
                    except ict_study.StudyError:
                        # The adapter retained the last committed checkpoint and a safe notice.
                        pass
            self.closed.wait(delay)

    def start(self):
        self.closed.clear()
        self.ict_timer = threading.Thread(target=self._ict_clock, name="ict-clock", daemon=True)
        self.ict_timer.start()
        self.timer = threading.Thread(target=self._clock, name="paper-clock", daemon=True)
        self.timer.start()

    def stop(self):
        self.closed.set()
        self.cancel.set()
        with self.lock:
            self.active_feed = None
            self.persist_session()
        if hasattr(self, "timer"):
            self.timer.join(timeout=2)
            self.ict_timer.join(timeout=2)
        if self.task and self.task.is_alive():
            self.task.join(timeout=5)

    def start_stream(self):
        with self.lock:
            self.require_breakout()
            if not configured():
                raise ValueError("Configure the local Dhan environment variables first.")
            if self.active_feed is not None or (self.job and self.job["status"] == "running"):
                raise ValueError("Finish the current data job or stream first.")
            now = datetime.now(IST)
            iso = now.date().isoformat()
            self._expire_offline(now)
            prior = self._saved_paper("stream")
            reconnect = bool(prior and prior["date"] == iso)
            cfg = Settings(**prior["settings"]) if reconnect else self.settings
            if not reconnect or not self.session or self.session["id"] != prior["id"]:
                self._new_allowed()
            if not reconnect:
                if self.report["source"] != "market":
                    raise ValueError(
                        "Train on real market data before streaming. Demo models stay offline."
                    )
                if self.report["test_end"] >= iso or not self.report["accounts"]["Options"]["trained"]:
                    raise ValueError("Choose a prior market-data run with enough training history.")
            if now.weekday() >= 5 or not 0 <= minute_of(now) < (
                370 if reconnect and has_position(prior) else minute_of(cfg.cutoff)
            ):
                raise ValueError(
                    "Start during a regular NSE weekday session before the intraday cutoff."
                )
            if reconnect:
                if prior["status"] in ("finished", "incomplete"):
                    raise ValueError("The Dhan paper session for this day has ended.")
                prior.update(
                    status="connecting",
                    message="Reconnecting with entries paused.",
                    entries_paused=True,
                )
                self.session = prior
            else:
                carry = (
                    prior
                    and prior["run_id"] == self.current
                    and prior["settings"]["capital"] == cfg.capital
                )
                prev = prior["books"]["Options"] if carry else None
                balances = {"Options": round(prev["opening"] + prev["net"], 2)} if prev else {}
                state = initial(Day(iso), cfg, "stream", "market", self.current, balances=balances)
                if prev and (prev["order"] or prev.get("unresolved")):
                    state["books"]["Options"].update(blocked=True, unresolved=True)
                state.update(id=uuid.uuid4().hex, message="Loading the NIFTY option chain…")
                self.session = state
            self.engine = None
            self.persist_session()
            feed_id = uuid.uuid4().hex
            self.active_feed = feed_id
            threading.Thread(
                target=self._stream_worker, args=(feed_id, iso, cfg), daemon=True, name="market-feed"
            ).start()

    def _stream_worker(self, feed_id, iso, cfg):
        def stopped():
            return self.closed.is_set() or self.active_feed != feed_id

        last_flush = 0.0

        def update(tape, ticks, now):
            nonlocal last_flush
            with self.lock:
                if stopped():
                    return
                s = self.session
                when = datetime.fromtimestamp(now, IST)
                m = minute_of(when)
                if when.date().isoformat() != iso or m >= 370:
                    s.update(
                        status="incomplete" if has_position(s) else "finished",
                        message="Session ended. Unfilled exits remain marked incomplete."
                        if has_position(s)
                        else "",
                    )
                    self.active_feed = None
                    self.persist_session()
                    return
                before = (len(s["trades"]), len(s["signals"]), s["status"])
                tape.finalized = s["last_decision"] - 1
                for tick in ticks:
                    key = tape.update(tick, now)
                    if key and tick.quote:
                        self.engine.quote(key, tick.quote, m, now)
                # Give the first tick of a new minute a chance to arrive. Do not
                # enter late on a historical signal during a mid-session startup.
                if when.second >= 1 and m > s["last_decision"]:
                    self.engine.live_minute(
                        m, now, can_enter=(now - tape.last_index <= 5 and when.second <= 5)
                    )
                if m >= s["cutoff"] and not has_position(s):
                    s.update(status="finished", message="Intraday session closed.")
                    self.active_feed = None
                else:
                    index_fresh = now - tape.last_index <= 5
                    stale = not index_fresh
                    if index_fresh:
                        s["last_tick"] = tape.last_index
                    account = s["books"]["Options"]
                    if account["order"]:
                        from .execution import Order

                        order = Order.load(account["order"])
                        quote = self.engine.quotes.get(order.contract.key)
                        if not quote or not quote.valid(now, -order.side, order.qty):
                            stale = True
                            if not quote or now - quote.timestamp > 15:
                                account["pending"] = account["pending"] or "Feed interruption"
                                s["entries_paused"] = True
                    s.update(
                        status="stale" if stale else "streaming",
                        message="Waiting for fresh price and depth." if stale else "",
                    )
                after = (len(s["trades"]), len(s["signals"]), s["status"])
                if before != after or now - last_flush >= 2:
                    self.persist_session()
                    last_flush = now

        try:
            for trial in range(4):
                if stopped():
                    return
                try:
                    tape = feed.live_session(iso, cfg)
                    with self.lock:
                        if stopped():
                            return
                        self.engine = Paper(
                            self.session, tape.day, self._models(self.session["run_id"], True)
                        )
                    feed.stream(tape, update, stopped)
                    return
                except SessionError:
                    raise
                except Exception:  # noqa: BLE001 - never propagate WebSocket URLs or tokens
                    with self.lock:
                        if stopped():
                            return
                        self.session.update(
                            status="stale",
                            entries_paused=True,
                            message="Feed lost. Reconnecting with entries paused.",
                        )
                        if has_position(self.session):
                            self.session["books"]["Options"]["pending"] = "Feed interruption"
                        self.persist_session()
                    if trial == 3:
                        raise DataError(
                            "Feed unavailable. Check local credentials and network, then reconnect."
                        ) from None
                    self.closed.wait(2**trial)
        except DataError as exc:
            with self.lock:
                if not stopped():
                    self.active_feed = None
                    self.session.update(status="offline", message=str(exc), entries_paused=True)
                    self.persist_session()
