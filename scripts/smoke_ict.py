"""Exercise the installed or source dashboard with an isolated, synthetic-only browser session."""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-09-07"
SYMBOL = "NIFTY 08 SEP 26 25400 PE"


class Dashboard:
    def __init__(self, home, installed=None):
        self.home = home
        self.installed = installed
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/"

    def state(self):
        return httpx.get(self.url + "api/state", timeout=10, trust_env=False).raise_for_status().json()

    @contextmanager
    def serve(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("DHAN_")}
        env["NIFTYDESK_HOME"] = str(self.home)
        args = [sys.executable, "-m", "niftydesk"]
        if self.installed:
            env.pop("VIRTUAL_ENV", None)
            env.pop("UV_PROJECT_ENVIRONMENT", None)
            env.pop("PYTHONPATH", None)
            args = ["cmd", "/c", "start.bat"] if os.name == "nt" else ["sh", "start.sh"]
        server = subprocess.Popen(
            [*args, "--port", str(self.port)],
            env=env,
            cwd=self.installed or ROOT,
            start_new_session=os.name != "nt",
            stdin=subprocess.DEVNULL,
        )
        try:
            limit = time.monotonic() + 120
            while time.monotonic() < limit:
                if server.poll() is not None:
                    raise RuntimeError("Server failed to start.")
                try:
                    self.state()
                    break
                except httpx.HTTPError:
                    time.sleep(0.15)
            else:
                raise TimeoutError("Server did not start within two minutes.")
            yield
        finally:
            if server.poll() is None:
                if os.name == "nt":
                    if self.installed:
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], check=True)
                    else:
                        server.terminate()
                else:
                    os.killpg(server.pid, signal.SIGTERM)
            server.wait(30)


class Exercise:
    def __init__(self, page, app, screens):
        self.page = page
        self.app = app
        self.screens = screens
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text[:180]) if m.type == "error" else None)
        page.set_default_timeout(20000)
        page.route("**/*", self.local_only)

    def local_only(self, route):
        if route.request.url.startswith(self.app.url):
            return route.continue_()
        self.errors.append("Unexpected non-local request")
        route.abort()

    def button(self, label):
        return self.page.get_by_role("button", name=label, exact=True)

    def label(self, label):
        return self.page.get_by_label(label, exact=True)

    def nav(self, name):
        self.page.get_by_role("link", name=name, exact=True).click()
        expect(self.page).to_have_title(name + " · NiftyDesk")

    def screenshot(self, name, *, top=True):
        if self.screens:
            self.page.evaluate("document.fonts.ready")
            if top:
                self.page.evaluate("window.scrollTo(0,0)")
            self.page.mouse.move(2, 2)
            self.page.screenshot(path=str(self.screens / f"ict-{name}.png"), animations="disabled")

    def run_study(self, strategy, short=False):
        page = self.page
        self.nav("Backtest")
        self.label("Strategy").select_option(strategy)
        expect(page.get_by_role("radio", name="Exploratory", exact=True)).to_have_count(0)
        if strategy != "compare":
            expect(self.label("Minimum predicted profit")).to_have_count(0)
        if short:
            self.label("Start date").fill("2026-11-02")
        previous = self.app.state()["run_id"]
        if page.locator(".job").count():
            self.button("Dismiss notification").click()
        self.button("Run backtest").click()
        # The full 21-account comparison also trains the ranked reference.
        # Allow slower local machines to finish before timing out the UI test.
        timeout = 1_200_000 if strategy == "compare" and not short else 480_000
        expect(page.locator(".job")).to_contain_text("ICT V1 saved", timeout=timeout)
        state = self.app.state()
        assert state["run_id"] != previous and state["strategy"] == strategy
        expect(page.locator(".ict-header")).to_contain_text(state["run_id"][-8:])
        print("Saved", strategy, "with the dashboard", flush=True)
        self.button("Dismiss notification").click()
        return state

    def initial(self):
        page = self.page
        page.goto(self.app.url)
        expect(page.locator("h1")).to_have_text("Options overview")
        self.nav("Backtest")
        expect(self.label("Strategy")).to_have_value("ranked")
        expect(page.get_by_role("radio", name="Strict", exact=True)).to_be_checked()
        self.initial_state = self.app.state()
        raid = self.run_study("raid")
        self.raid_id = raid["run_id"]
        assert raid["ict"]["account"] == "raid" and raid["paper"] is None
        expect(page.locator(".ict-score")).to_contain_text("−₹11,748.28")
        expect(page.locator(".ict-score")).to_contain_text("−₹8,593.01")
        self.screenshot("backtest")
        self.nav("Overview")
        expect(page.locator(".ict-score")).to_contain_text("114")
        self.screenshot("overview")
        self.nav("Signals")
        for label in ("Connect Dhan", "Exit all", "Pause entries"):
            expect(self.button(label)).to_be_disabled()
        self.label("Replay date").select_option(DAY)
        self.label("Replay speed").select_option("5")
        expect(self.label("Pause on fills and locks")).to_be_checked()
        self.button("Start replay").click()
        self.button("Pause replay").click()
        expect(self.button("Resume replay")).to_be_enabled()
        self.button("Restart").click()
        expect(page.locator(".ict-clock time")).to_have_text("09:15 IST")
        self.button("Step 1m").click()
        expect(page.locator(".ict-clock time")).to_have_text("09:16 IST")
        self.label("Replay speed").select_option("30")
        self.button("Resume replay").click()
        expect(page.locator(".ict-position")).to_contain_text(SYMBOL, timeout=45000)
        expect(page.locator(".ict-clock time")).to_have_text("10:43 IST")
        expect(self.button("Resume replay")).to_be_enabled()
        for value in ("65 units", "10:43", "₹73.05", "₹58.40"):
            expect(page.locator(".ict-position")).to_contain_text(value)
        expect(page.locator(".ict-clock")).to_contain_text("₹4,96,844.73")
        expect(page.locator(".ict-clock")).not_to_contain_text("11:31")
        expect(page.locator(".ict-closed")).to_have_count(0)
        p = self.app.state()["ict"]["replay"]
        assert p["minute"] == 88 and p["status"] == "paused" and p["date"] == DAY
        assert p["history"] == ["2026-09-02", "2026-09-03", "2026-09-04"]
        assert p["book"]["position"]["contract"]["expiry"] == "2026-09-08"
        assert len(p["decisions"]) == 1 and not p["trades"]
        assert all(e["minute"] <= 88 for e in p["events"])
        self.before = p
        self.screenshot("entry")
        print(
            "Confirmed entry at 10:43 IST, 65 × 25,400 PE at INR 73.05. Restarting process.", flush=True
        )
        page.goto("about:blank")

    def resume(self):
        app = self.app
        page = self.page
        state = app.state()
        assert self.before == state["ict"]["replay"]
        assert state["run_id"] == self.raid_id and state["job"] is None
        page.goto(app.url + "#signals")
        expect(page.locator(".ict-position")).to_contain_text(SYMBOL)
        expect(self.button("Resume replay")).to_be_enabled()
        page.reload()
        expect(page.locator(".ict-clock time")).to_have_text("10:43 IST")
        self.button("Step 1m").click()
        expect(page.locator(".ict-clock time")).to_have_text("10:44 IST")
        self.button("Resume replay").click()
        expect(page.locator(".ict-closed")).to_contain_text("Index invalidation", timeout=45000)
        expect(page.locator(".ict-clock time")).to_have_text("11:31 IST")
        expect(page.locator(".ict-position")).to_have_count(0)
        expect(page.locator(".ict-clock")).to_contain_text("₹4,96,050.10")
        self.assert_closed()
        self.screenshot("exit")
        p = app.state()["ict"]["replay"]
        assert len(p["decisions"]) == len(p["trades"]) == 1
        assert p["book"]["equity"] == 496050.1
        self.trade = p["trades"][0]
        self.button("Resume replay").click()
        expect(page.locator(".ict-clock")).to_contain_text("Replay reconciled", timeout=50000)
        assert app.state()["ict"]["replay"]["trades"] == [self.trade]
        print(
            "Restart restored the exact checkpoint. One entry and one exit reconciled at close.",
            flush=True,
        )

    def assert_closed(self):
        for text in (
            SYMBOL,
            "65 units",
            "10:43",
            "11:31",
            "₹73.05",
            "₹61.70",
            "₹56.88",
            "−₹794.63",
            "−₹737.75",
            "₹4,96,050.10",
            "Index invalidation",
        ):
            expect(self.page.locator(".ict-closed")).to_contain_text(text)

    def journal(self):
        page = self.page
        self.nav("Journal")
        expect(self.label("Trace date")).to_have_value(DAY)
        self.label("Trade date").select_option(DAY)
        self.label("Option").select_option("PE")
        self.label("Result").select_option("loss")
        self.label("Phase").select_option("holdout")
        expect(page.locator(".trade-table tbody tr")).to_have_count(1)
        self.assert_closed()
        expect(page.locator(".ict-decisions")).to_contain_text("65 × ₹73.05")
        with page.expect_download() as download:
            page.get_by_role("link", name="Export filtered CSV").click()
        dest = self.app.home / "test.csv"
        download.value.save_as(dest)
        with dest.open(encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
        assert len(rows) == 1 and rows[0]["run_id"] == self.raid_id
        assert rows[0]["contract"] == "2026-09-08/PE/25400"
        for k in (
            "date",
            "entry_time",
            "exit_time",
            "qty",
            "entry",
            "exit",
            "stop",
            "reason",
            "gross",
            "net",
            "fees",
            "balance",
            "slippage",
        ):
            assert rows[0][k] == str(self.trade[k]), k
        self.screenshot("journal")
        page.locator(".instrument").first.click()
        expect(page.locator("dialog")).to_contain_text("Balance after exit")
        expect(page.locator("dialog")).not_to_contain_text("Predicted")
        self.button("Close").click()
        event = (
            page.locator(".ict-events details")
            .filter(has=page.locator("summary").filter(has_text="GAP_RETURN"))
            .first
        )
        event.locator("summary").click()
        for text in ("Known at", "gap low", "gap high", "target", "protection", "E04.no_gap", "10:43"):
            expect(event).to_contain_text(text)
        event.evaluate("e => e.scrollIntoView({block:'center'})")
        if self.screens:
            event.screenshot(path=str(self.screens / "ict-trace.png"), animations="disabled")
        self.label("Result").select_option("win")
        expect(page.locator(".trade-table")).to_have_count(0)
        expect(page.get_by_text("No matching trades", exact=True)).to_be_visible()
        expect(event).to_contain_text("GAP_RETURN")
        self.label("Result").select_option("loss")
        expect(page.locator(".trade-table tbody tr")).to_have_count(1)
        print(
            "Decision evidence, exact trade, empty filter and filtered CSV matched replay.", flush=True
        )

    def layout(self):
        page = self.page
        for width in (360, 390, 768, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 930})
            for name in ("Overview", "Signals", "Options", "Journal", "Risk", "Backtest"):
                self.nav(name)
                expect(page.locator(".ict-header")).to_be_visible()
                if name == "Journal":
                    expect(page.locator(".ict-events")).to_be_visible()
                if name == "Signals":
                    expect(page.locator(".ict-clock")).to_be_visible()
                if name == "Risk":
                    expect(self.button("Save settings")).to_have_count(0)
                    expect(page.locator("main")).to_contain_text("₹5,000.00")
                page.evaluate(
                    "() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))"
                )
                if width == 390:
                    self.screenshot("mobile-" + name.lower())
                assert page.evaluate("document.body.scrollWidth<=window.innerWidth"), (
                    name,
                    width,
                    page.evaluate("document.body.scrollWidth"),
                )
        print("All six ICT views passed on five mobile and desktop viewport widths.", flush=True)

    def variants(self, full=False):
        page = self.page
        self.nav("Backtest")
        self.label("Strategy").select_option("compare")
        self.button("Run backtest").click()
        self.button("Cancel").click()
        expect(page.locator(".job")).to_contain_text("Previous study retained", timeout=15000)
        assert self.app.state()["run_id"] == self.raid_id
        for strategy in ("raid_ladder", "pm_sweep", "open_reclaim"):
            self.run_study(strategy, short=not full)
            expect(self.label("Account")).to_have_value(strategy)
            expect(page.locator(".ict-header")).to_contain_text("Experimental")
            if strategy == "open_reclaim":
                expect(page.locator(".ict-score")).to_contain_text("No trades")
                self.nav("Journal")
                expect(page.locator(".ict-events details").first).to_be_visible()
                page.locator(".segments button").filter(has_text="Rejected").click()
                expect(page.locator(".ict-events details").first).to_be_visible()
                page.locator(".ict-events details summary").first.click()
                expect(page.locator(".ict-evidence").first).to_be_visible()
        comparison = self.run_study("compare", short=not full)
        expect(page.locator(".ict-comparison tbody tr")).to_have_count(21)
        if full:
            for name, net in (
                ("Liquidity raid", "−₹11,748.28"),
                ("Multi-timeframe raid", "−₹4,791.95"),
                ("Afternoon low sweep", "−₹2,586.28"),
                ("Opening reclaim", "₹0.00"),
            ):
                row = page.locator(".ict-comparison tbody tr").filter(has_text=name).first
                expect(row).to_contain_text(net)
            expect(page.locator("main")).to_contain_text("4,176 ICT account-sessions")
        if self.screens:
            page.mouse.move(2, 2)
            page.locator("section.card").filter(has=page.locator(".ict-comparison")).screenshot(
                path=str(self.screens / "ict-comparison.png"), animations="disabled"
            )
        page.set_viewport_size({"width": 360, "height": 900})
        assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
        page.set_viewport_size({"width": 1440, "height": 930})
        self.label("Account").select_option("raid.common.2x")
        expect(page.locator(".ict-header")).to_contain_text("Common exits · 2× slippage")
        self.nav("Risk")
        expect(page.locator("main")).to_contain_text("2 ticks")
        self.nav("Journal")
        self.label("Setup").select_option("pm_sweep")
        expect(self.label("Account")).to_have_value("pm_sweep")
        self.label("Account").select_option("pm_sweep.2x")
        expect(page.locator(".ict-header")).to_contain_text("Native exits · 2× slippage")
        self.label("Setup").select_option("cash")
        expect(page.get_by_text("No matching trades", exact=True)).to_be_visible()
        self.nav("Signals")
        expect(self.button("Start replay")).to_have_count(0)
        expect(page.locator("main")).to_contain_text("Reference accounts are comparison-only")
        self.nav("Journal")
        self.label("Run").select_option(self.raid_id)
        expect(page.locator(".ict-header")).to_contain_text(self.raid_id[-8:])
        expect(page.locator(".trade-table tbody tr")).to_have_count(20)
        self.button("Next").click()
        expect(page.locator(".pager")).to_contain_text("21–40 of 114")
        self.label("Run").select_option(comparison["run_id"])
        expect(self.label("Setup")).to_have_value("cash")
        expect(page.locator(".trade-table")).to_have_count(0)
        self.run_study("diagnose", short=True)
        expect(page.locator(".ict-header")).to_contain_text("Option performance is withheld")
        self.label("Setup").select_option("raid_ladder")
        expect(self.label("Setup")).to_have_value("raid_ladder")
        self.nav("Signals")
        self.button("Start replay").click()
        self.button("Pause replay").click()
        expect(page.locator(".ict-clock")).to_contain_text("Index only")
        assert self.app.state()["ict"]["replay"]["book"] is None
        print(
            "All four setup choices, cancellation, comparison, references and diagnostics passed.",
            flush=True,
        )

    def import_example(self):
        page = self.page
        self.nav("Backtest")
        self.button("Market data").click()
        expect(self.button("Dhan API")).to_have_count(0)
        self.button("CSV import").click()
        example = (self.app.installed or ROOT) / "examples" / "minute-format.csv"
        page.locator("input[type=file]").set_input_files(str(example))
        self.button("Import candles").click()
        expect(page.locator(".job")).to_contain_text("Imported", timeout=20000)
        self.button("Dismiss notification").click()
        self.label("Strategy").select_option("raid")
        self.label("Data source").select_option("market")
        expect(self.label("Start date")).to_have_value("2026-04-02")
        expect(self.label("End date")).to_have_value("2026-04-02")
        verify = self.label("Verify exact contracts for this run")
        expect(verify).not_to_be_checked()
        # The one-date template is deliberately insufficient. Merely toggling the box
        # cannot persist verification for another run. Never submit this as verified.
        verify.check()
        self.label("Strategy").select_option("pm_sweep")
        expect(verify).not_to_be_checked()
        self.button("Run backtest").click()
        expect(page.locator(".job")).to_contain_text("Index diagnostics only", timeout=20000)
        expect(page.locator(".ict-header")).to_contain_text("Exact-contract history was not verified")
        expect(verify).not_to_be_checked()
        self.button("Saved runs").click()
        page.get_by_text("Synthetic demo · Included run", exact=True).click()
        expect(self.label("Strategy")).to_have_value("ranked")
        expect(page.get_by_role("radio", name="Strict", exact=True)).to_be_checked()
        self.button("Saved runs").click()
        page.locator("dialog .run-choice").filter(has_text=self.raid_id[-8:]).click()
        expect(self.label("Strategy")).to_have_value("raid")
        self.nav("Signals")
        expect(page.locator(".ict-clock")).to_contain_text("Replay reconciled")
        self.assert_closed()
        state = self.app.state()
        assert state["settings"] == self.initial_state["settings"]
        assert state["paper"] == self.initial_state["paper"]
        assert state["run_id"] == self.raid_id
        print(
            "Imported template withheld option results. Saved runs reopened with separate balances.",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path, help="Write synthetic screenshots to this folder")
    parser.add_argument(
        "--installed", type=Path, help="Use the launch script in an extracted NiftyDesk directory"
    )
    parser.add_argument(
        "--full", action="store_true", help="Run every option setup and comparison on all 521 dates"
    )
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    if args.installed and not (args.installed / "start.sh").is_file():
        parser.error("Pass the extracted NiftyDesk folder containing start.sh")
    with tempfile.TemporaryDirectory(prefix="ict-browser-") as tmp, sync_playwright() as p:
        app = Dashboard(Path(tmp), args.installed.resolve() if args.installed else None)
        browser = p.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": 1360, "height": 1060}, locale="en-IN")
        test = Exercise(page, app, args.screenshots)
        try:
            with app.serve():
                test.initial()
            with app.serve():
                test.resume()
                test.journal()
                test.layout()
                test.variants(args.full)
                test.import_example()
                assert not test.errors, test.errors
            print("ICT browser smoke passed.", flush=True)
        except Exception:
            if args.screenshots:
                test.screenshot("failure", top=False)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
