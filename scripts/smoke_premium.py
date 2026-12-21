"""Local synthetic browser checks for the optional liquidity-raid execution study."""

from __future__ import annotations

import argparse
import csv
import io
import shutil
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from .smoke_ict import Dashboard, Exercise

DAY = "2026-02-24"


class PremiumExercise(Exercise):
    def download(self, label):
        with self.page.expect_download() as event:
            self.page.get_by_role("link", name=label, exact=True).click()
        return list(csv.DictReader(io.StringIO(event.value.path().read_text(encoding="utf-8-sig"))))

    def pick(self, key):
        self.label("Account").select_option(key)
        expect(self.label("Account")).to_have_value(key)
        expect(self.label("Account")).to_be_enabled()
        assert self.app.state()["ict"]["account"] == key

    def card(self, label, name):
        box = self.page.get_by_role("region", name=label)
        expect(box).to_be_visible()
        if self.screens:
            self.page.mouse.move(2, 2)
            self.page.evaluate("document.fonts.ready")
            box.screenshot(path=self.screens / f"{name}.png", animations="disabled", timeout=90000)

    def launch(self):
        page = self.page
        page.goto(self.app.url)
        expect(page.locator("h1")).to_have_text("Options overview")
        before = self.app.state()["settings"]
        self.nav("Backtest")
        self.label("Strategy").select_option("raid_premium")
        expect(self.label("Maximum lots")).to_have_value("5")
        expect(self.label("Daily profit target")).to_have_value("5000")
        expect(self.label("Maximum lots").locator("option")).to_have_count(6)
        self.label("Maximum lots").select_option("6")
        self.label("Daily profit target").fill("3700")
        self.label("Strategy").select_option("raid")
        expect(self.label("Daily profit target")).to_have_count(0)
        expect(self.label("Maximum lots")).to_have_value("1")
        self.label("Strategy").select_option("raid_premium")
        expect(self.label("Maximum lots")).to_have_value("6")
        expect(self.label("Daily profit target")).to_have_value("3700")
        self.label("Maximum lots").select_option("5")
        self.label("Daily profit target").fill("5000")
        self.screenshot("premium-setup")
        state = self.run_study("raid_premium")
        assert state["settings"] == before and state["ict"]["account"] == "raid.trail_lock"
        self.run_id = state["run_id"]
        expect(page.locator(".premium-goal")).to_contain_text("Annual goal unscored")
        expect(page.locator(".premium-compare tbody tr")).to_have_count(14)
        self.button("2× slippage").click()
        expect(self.label("Account")).to_have_value("raid.trail_lock.2x")
        self.button("Base fills").click()
        expect(self.label("Account")).to_have_value("raid.trail_lock")
        self.card("Option execution comparison", "premium-comparison")
        self.pick("raid")
        review = page.get_by_role("region", name="Premium stops versus spot")
        review.locator("summary").click()
        self.card("Premium stops versus spot", "premium-stops")
        rows = self.download("Stop review CSV")
        assert len(rows) == 18 and {x["account"] for x in rows} == {"raid"}
        review.locator("tbody tr").first.locator("button").click()
        expect(self.label("Trace date")).to_have_value(rows[0]["date"])
        expect(page.locator("main")).to_contain_text("Hypothetical spot exit only")
        chart = page.get_by_role("region", name="Spot and premium history")
        slider = chart.get_by_role("slider", name="Inspect minute")
        expect(slider).to_be_visible()
        chosen = chart.get_by_role("combobox", name="Chart trade")
        expect(chosen).to_have_value(rows[0]["entry_time"])
        longer = chart.get_by_role("checkbox", name="Show hypothetical path", exact=False)
        expect(longer).not_to_be_checked()
        expect(slider).to_have_attribute("aria-valuetext", rows[0]["stop_time"] + " IST")
        longer.check()
        slider.press("End")
        expect(slider).to_have_attribute("aria-valuetext", rows[0]["later_time"] + " IST")
        expect(chart.locator(".raid-readings")).to_contain_text("Hypothetical")
        self.card("Spot and premium history", "premium-history")
        chosen.select_option(rows[1]["entry_time"])
        expect(slider).to_have_attribute("aria-valuetext", rows[1]["stop_time"] + " IST")
        expect(longer).not_to_be_checked()
        page.set_viewport_size({"width": 360, "height": 850})
        expect(chart.locator("svg")).to_have_count(2)
        assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
        page.set_viewport_size({"width": 1360, "height": 1060})
        self.nav("Risk")
        self.pick("raid.daily")
        rows = self.download("Day locks CSV")
        assert len(rows) == 14 and {x["target"] for x in rows} == {"5000.0"}
        page.get_by_role("region", name="Daily profit lock").locator("summary").click()
        self.card("Daily profit lock", "premium-locks")
        self.pick("raid.confirm_close")
        expect(page.locator("main")).to_contain_text("30%")
        self.pick("raid.partial")
        self.nav("Signals")
        for label in ("Connect Dhan", "Exit all", "Pause entries"):
            expect(self.button(label)).to_be_disabled()
        self.label("Replay date").select_option(DAY)
        self.label("Replay speed").select_option("30")
        self.button("Start replay").click()
        expect(page.locator(".ict-position")).to_contain_text("325 units", timeout=75000)
        expect(page.locator(".ict-clock time")).to_have_text("11:11 IST")
        expect(page.locator(".ict-decisions")).to_contain_text("Return high")
        expect(page.locator(".ict-position")).not_to_contain_text("Sold")
        self.button("Resume replay").click()
        expect(page.locator(".ict-position")).to_contain_text("Sold 130", timeout=30000)
        expect(page.locator(".ict-clock time")).to_have_text("11:14 IST")
        expect(page.locator(".ict-position")).to_contain_text("195 units")
        expect(page.locator(".ict-clock")).not_to_contain_text("11:15")
        self.card("Replay clock", "premium-slice")
        self.before = self.app.state()["ict"]["replay"]
        assert self.before["status"] == "paused" and not self.before["trades"]
        assert self.before["book"]["settled_net"] == 744.65
        page.goto("about:blank")
        print("Synthetic comparison, dated stop review, lock CSV and partial sale passed.", flush=True)

    def finish(self):
        page = self.page
        assert self.app.state()["ict"]["replay"] == self.before
        page.goto(self.app.url + "#signals")
        expect(page.locator(".ict-position")).to_contain_text("195 units")
        self.button("Resume replay").click()
        expect(page.locator(".ict-closed")).to_contain_text("Trailing stop")
        expect(page.locator(".ict-closed")).to_contain_text("₹867.00")
        self.button("Resume replay").click()
        expect(page.locator(".ict-clock")).to_contain_text("Replay reconciled", timeout=90000)
        after = self.app.state()["ict"]["replay"]
        (trade,) = after["trades"]
        assert trade["partial"]["qty"] == 130 and trade["final_qty"] == 195
        assert trade["charges"]["brokerage"] == 60 and trade["net"] == 867.0
        self.nav("Journal")
        self.label("Trade date").select_option(DAY)
        expect(page.locator(".trade-table tbody tr")).to_have_count(1)
        (row,) = self.download("Export filtered CSV")
        assert row["policy_hash"] and row["date"] == DAY and row["final_qty"] == "195"
        assert "11:14" in row["partial"] and float(row["net"]) == trade["net"]
        page.locator(".instrument").first.click()
        expect(page.locator("dialog")).to_contain_text("one buy and two sales")
        expect(page.locator("dialog")).to_contain_text("Trailing stop history")
        self.button("Close").click()
        self.nav("Overview")
        self.screenshot("premium-overview")
        self.layout()
        self.nav("Backtest")
        # Restoring a saved premium run must not copy its risk settings into V1.
        self.label("Strategy").select_option("raid")
        expect(self.label("Maximum lots")).to_have_value("1")
        expect(self.label("Daily profit target")).to_have_count(0)
        self.label("Strategy").select_option("raid_premium")
        expect(self.label("Maximum lots")).to_have_value("5")
        self.label("Daily profit target").fill("3000")
        self.label("Maximum lots").select_option("6")
        self.label("Start date").fill("2026-11-02")
        self.button("Run backtest").click()
        expect(page.locator(".job")).to_contain_text("ICT V1 saved", timeout=120000)
        assert self.app.state()["run_id"] != self.run_id
        expect(page.locator(".premium-goal")).to_contain_text("6 lot cap")
        self.nav("Risk")
        expect(page.get_by_role("region", name="Daily profit lock")).to_contain_text("₹3,000.00")
        assert not self.errors, self.errors
        print(
            "Restart, remaining sale, charges, journal, layouts and a custom target passed.", flush=True
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    if args.installed and not (args.installed / "start.sh").is_file():
        parser.error("Pass the extracted NiftyDesk folder containing start.sh")
    with tempfile.TemporaryDirectory(prefix="raid-browser-") as tmp, sync_playwright() as p:
        app = Dashboard(Path(tmp), args.installed.resolve() if args.installed else None)
        browser = p.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": 1360, "height": 1060}, locale="en-IN")
        test = PremiumExercise(page, app, args.screenshots)
        try:
            with app.serve():
                test.launch()
            with app.serve():
                test.finish()
        except Exception:
            if args.screenshots:
                test.screenshot("failure", top=False)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
