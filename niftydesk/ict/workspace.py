"""Versioned study selection and replay, separate from legacy reports and paper balances."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from ..ict_v1.config import V1
from .playback import Playback
from .study import PREFIX, Study, StudyError, encode


class Workspace:
    """All selection, publication and clock writes are serialized by Runtime.lock."""

    def __init__(self, home: Path):
        self.root = home.resolve() / "ict-v1"
        self.db = self.root / "index.sqlite"
        self.study: Study | None = None
        self.player: Playback | None = None
        self.message = ""
        if self.db.is_file():
            try:
                with closing(self.connect()) as db:
                    row = db.execute("SELECT run FROM active WHERE slot=1").fetchone()
                if row:
                    self.choose(row[0])
            except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
                self.message = "Saved ICT study unavailable. Check the files or select another study."

    def connect(self):
        return sqlite3.connect(self.db, timeout=10)

    def initialize(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS studies (
                    id TEXT PRIMARY KEY, meta TEXT NOT NULL, account TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS active (slot INTEGER PRIMARY KEY, run TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS checkpoints (
                    run TEXT, account TEXT, record TEXT NOT NULL, PRIMARY KEY(run, account));
            """)

    def list_runs(self):
        if not self.db.is_file():
            return []
        try:
            with closing(self.connect()) as db:
                return [
                    {**json.loads(meta), "selected_account": account}
                    for meta, account in db.execute(
                        "SELECT meta,account FROM studies ORDER BY rowid DESC"
                    )
                ]
        except (ValueError, TypeError, sqlite3.Error):
            self.message = "Unable to read the ICT study index."
            return []

    def publish(self, stage: Path, meta: dict):
        """The index transaction makes an already complete folder visible to readers."""
        study = Study.open(stage, meta)
        final = self.root / study.id
        stage.rename(final)
        study.folder = final
        try:
            with closing(self.connect()) as db, db:
                db.execute("INSERT INTO studies VALUES(?,?,?)", (study.id, encode(meta), study.account))
                db.execute("INSERT OR REPLACE INTO active VALUES(1,?)", (study.id,))
        except Exception:
            final.rename(stage)
            raise
        self.study, self.player, self.message = study, None, ""

    def choose(self, key, account=None):
        if not re.fullmatch(PREFIX + r"[a-f0-9]{32}", key) or not self.db.is_file():
            raise StudyError("Unknown ICT run.")
        with closing(self.connect()) as db, db:
            row = db.execute("SELECT meta,account FROM studies WHERE id=?", (key,)).fetchone()
            if row is None:
                raise StudyError("Unknown ICT run.")
            selected = account if account is not None else row[1]
            if (
                self.study
                and self.study.id == key
                and selected == self.study.account
                and not self.message
            ):
                return
            try:
                meta = json.loads(row[0])
                if meta["id"] != key:
                    raise ValueError
            except (ValueError, KeyError, TypeError) as exc:
                raise StudyError("This ICT study index entry is damaged.") from exc
            study = Study.open(self.root / key, meta, selected)
            saved = db.execute(
                "SELECT record FROM checkpoints WHERE run=? AND account=?", (key, study.account)
            ).fetchone()
            player = None
            message = ""
            if saved:
                try:
                    player = Playback.restore(study, json.loads(saved[0]))
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    ArithmeticError,
                    RuntimeError,
                    OSError,
                ):
                    message = (
                        "Cannot verify the saved replay. Inspect the frozen data or start a new study. "
                        "Stored historical results are unchanged."
                    )
            db.execute("UPDATE studies SET account=? WHERE id=?", (study.account, key))
            db.execute("INSERT OR REPLACE INTO active VALUES(1,?)", (key,))
        self.study, self.player, self.message = study, player, message

    def leave(self):
        if self.db.is_file() and (self.study or self.message):
            try:
                with closing(self.connect()) as db, db:
                    db.execute("DELETE FROM active WHERE slot=1")
            except sqlite3.Error as exc:
                # A broken optional ICT index must not prevent use of ordinary reports.
                if self.study:
                    raise StudyError("Unable to save the ICT selection. Check local storage.") from exc
        self.study, self.player, self.message = None, None, ""

    def current(self):
        if self.study is None:
            raise StudyError("Select an ICT V1 study first.")
        return self.study

    def state(self):
        if self.study is None:
            return None
        return {
            "run_id": self.study.id,
            "account": self.study.account,
            "strategy": self.study.summary["strategy"],
            "can_replay": self.study.setup in V1.series,
            "replay": self.player.view() if self.player else None,
        }

    def _post(self, player):
        record = player.checkpoint()
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)",
                (record["run_id"], record["account"], encode(record)),
            )
        self.player = player
        self.message = ""

    def start(self, run_id, account, iso, speed, pause_on_fill, play):
        study = self.current()
        study.assert_current(run_id, account)
        player = Playback(study, iso, speed, pause_on_fill)
        if play:
            player.status = "playing"
        self._post(player)

    def control(self, run_id, account, replay_id, action, speed=None):
        study = self.current()
        study.assert_current(run_id, account)
        p = self.player
        if not p or p.id != replay_id:
            raise StudyError("Start or refresh the selected ICT replay.")
        if action == "restart":
            self.start(run_id, account, p.day.date, p.speed, p.pause_on_fill, False)
            return
        if p.status not in ("paused", "playing"):
            raise StudyError("Restart the completed replay to step again.")
        if action == "speed" and speed in (1, 5, 15, 30):
            p.speed = speed
        elif action == "resume":
            p.status = "playing"
        elif action == "pause":
            p.status = "paused"
        elif action == "step" and p.status == "paused":
            self.tick()
            return
        else:
            raise StudyError("Pause before stepping. Only historical clock controls are available.")
        self._post(p)

    def tick(self):
        if not self.player:
            return
        try:
            self.player.advance()
            self._post(self.player)
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            ArithmeticError,
            RuntimeError,
            OSError,
            sqlite3.Error,
        ):
            self.player = None
            self.message = "Replay stopped. The last verified checkpoint is retained. Reopen the study."
            raise StudyError(self.message) from None
