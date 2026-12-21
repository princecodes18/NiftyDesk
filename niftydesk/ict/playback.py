"""Restartable historical clock. Checkpoints bind a prefix, never a mutable option book."""

from __future__ import annotations

from math import isfinite
from uuid import uuid4

from ..domain import C, O, Settings, clock, stamp
from ..execution import fill_price, position_view
from ..ict_v1.adapter import Account, executable
from ..ict_v1.config import V1, digest
from ..ict_v1.engine import Engine
from ..ict_v1.references import doubled
from ..ict_v1.replay import Replay
from .premium import STRATEGY, PremiumSession
from .premium_study import POLICIES
from .study import SCHEMA, Study, StudyError


class Playback:
    def __init__(self, study: Study, iso: str, speed: int, pause_on_fill: bool):
        info = study.summary
        if study.setup not in V1.series:
            raise StudyError("Choose an ICT setup to replay. References are comparison-only.")
        if iso not in info["test_dates"]:
            raise StudyError("Choose a saved ICT evaluation date.")
        self.study = study
        self.id = uuid4().hex
        self.status = "paused"
        self.speed = speed
        self.pause_on_fill = pause_on_fill
        self.day = study.day(iso)
        days = list(study.hashes)
        idx = days.index(iso)
        self.history = days[max(0, idx - V1.prior_sessions) : idx]
        prior = [study.day(d) for d in self.history]
        cfg = Settings.model_validate(info["settings"])
        self.cutoff = self.day.cutoff(cfg)
        self.replay = None
        self.spot = []
        self.minute = 0
        acct = info["accounts"].get(study.account)
        if acct:
            if study.account.endswith(".2x"):
                cfg = doubled(cfg)
            policy = "common" if ".common" in study.account else "native"
            pos = info["test_dates"].index(iso)
            held = acct["curve"][pos]["holdout"]
            net = 0.0
            if pos:
                previous = acct["curve"][pos - 1]
                closing = previous["settled_equity"] if previous["incomplete"] else previous["equity"]
                net = round(closing - cfg.capital, 2)
            holes = [row for row in acct["unresolved"] if row["date"] < iso]
            premium = info["strategy"] == STRATEGY and study.account.removesuffix(".2x") != "raid"
            base = cfg
            if premium:
                rule = POLICIES[study.account.removesuffix(".2x")]
                cfg = rule.effective(cfg)
            self.replay = Replay(
                self.day,
                prior,
                study.setup,
                cfg,
                account=Account(net=net, unresolved=holes),
                exits=policy,
                holdout=held,
            )
            if premium:
                self.replay.session = PremiumSession(
                    self.day,
                    base,
                    rule,
                    info["premium"]["target"],
                    account=self.replay.session.account,
                    holdout=held,
                )
            self.engine = self.replay.engine
            if self.engine.config_hash != acct["config_hash"]:
                raise StudyError("The saved execution settings do not match this ICT version.")
        else:
            # Even unverified tapes can explain the index. They cannot produce fills.
            self.engine = Engine(study.setup, cfg)
            self.engine.reset(self.day, prior)

    def advance(self):
        if self.minute >= self.cutoff:
            raise StudyError("This replay has ended. Restart it to inspect the session again.")
        i = self.minute
        changed = False
        if self.replay:
            session = self.replay.session
            order = session.order
            before = session.blocked
            self.replay.step()
            # Tightening a stop is not an execution. Pause on entries, slices,
            # final sales and a new lock, including an unresolved holding.
            changed = (session.order.qty if session.order else 0) != (
                order.qty if order else 0
            ) or session.blocked != before
        else:
            self.engine.push(stamp(self.day.date, i), self.day.index[i])
        if isfinite(self.day.index[i, C]):
            self.spot.append([i, float(self.day.index[i, C])])
        self.minute += 1
        if self.minute == self.cutoff:
            book = self.replay.finish() if self.replay else None
            self.status = "incomplete" if book and book.unresolved else "finished"
            self._reconcile()
        elif self.pause_on_fill and changed:
            self.status = "paused"

    def _reconcile(self):
        """End-of-day verification only. No future execution is read by an active clock."""
        day = self.study.trace(self.day.date)
        events = [e.record() for e in self.engine.events]
        expected = [{**event, "config_hash": self.engine.config_hash} for event in day["events"]]
        match = digest(events) == digest(expected)
        if self.replay:
            book = self.replay.session.account
            match &= (
                book.trades == day["trades"]
                and book.decisions == day["decisions"]
                and book.curve[-1] == day["closing"]
                and book.unresolved == day["unresolved"]
            )
        if not match:
            raise StudyError("Replay could not be reconciled to the stored decisions and account.")

    def view(self):
        info = {
            "schema": SCHEMA,
            "id": self.id,
            "run_id": self.study.id,
            "account": self.study.account,
            "date": self.day.date,
            "minute": self.minute,
            "time": clock(self.minute),
            "speed": self.speed,
            "status": self.status,
            "cutoff": self.cutoff,
            "history": self.history,
            "pause_on_fill": self.pause_on_fill,
            "spot": self.spot.copy(),
            "events": [e.record() for e in self.engine.events],
            "config_hash": self.engine.config_hash,
            "decisions": [],
            "trades": [],
            "unresolved": [],
            "book": None,
        }
        if not self.replay:
            return info
        session = self.replay.session
        acct = session.account
        position = None
        equity = session.cash
        if order := session.order:
            bar = self.day.bars[order.contract.key][self.minute]
            mark = None
            if not acct.unresolved and executable(bar, O):
                mark = fill_price(
                    float(bar[O]), -1, order.contract.tick, session.settings.slippage_ticks
                )
            position = position_view(order, mark, session.settings)
            if isinstance(session, PremiumSession):
                position.update(
                    net=session.open_net(mark) if mark is not None else None,
                    initial_stop=session.initial.stop,
                    initial_qty=session.initial.qty,
                    close_stop=session.soft,
                    partial=session.partial,
                    trail_moves=session.moves.copy(),
                )
            equity = round(equity + position["net"], 2) if mark is not None else None
        if acct.unresolved:
            equity = None
        book = {
            "opening": None
            if any(u["date"] < self.day.date for u in acct.unresolved)
            else session.opening,
            "equity": equity,
            "settled_equity": session.cash,
            "settled_net": session.today,
            "blocked": session.blocked,
            "pending": session.pending,
            "position": position,
            "daily_lock": session.today <= -session.settings.daily_loss,
            "last_exit": session.last_exit,
        }
        if isinstance(session, PremiumSession):
            book.update(
                waiting=session.waiting.view() if session.waiting else None,
                profit_lock=session.lock,
                daily_target=session.spec["daily_target"],
            )
        info.update(
            book=book,
            decisions=acct.decisions.copy(),
            trades=acct.trades.copy(),
            unresolved=acct.unresolved.copy(),
        )
        return info

    def checkpoint(self):
        snapshot = self.view()
        record = {
            key: snapshot[key]
            for key in (
                "schema",
                "id",
                "run_id",
                "account",
                "date",
                "minute",
                "speed",
                "status",
                "pause_on_fill",
            )
        }
        record.update(proof=digest(snapshot))
        return record

    @classmethod
    def restore(cls, study, record):
        study.assert_current(record["run_id"], record["account"])
        if record["schema"] != SCHEMA:
            raise StudyError("Unsupported ICT replay version.")
        player = cls(study, record["date"], record["speed"], record["pause_on_fill"])
        player.id = record["id"]
        if not 0 <= record["minute"] <= player.cutoff:
            raise StudyError("Invalid replay minute.")
        for _ in range(record["minute"]):
            player.advance()
        player.status = record["status"]
        if player.checkpoint() != record:
            raise StudyError("Replay could not reproduce the saved state. Check the frozen history.")
        if player.status == "playing":
            player.status = "paused"
        return player
