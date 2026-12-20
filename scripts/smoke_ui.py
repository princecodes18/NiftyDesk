"""Browser smoke test in a throwaway profile. Never uses broker credentials."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def exercise(page, url, exports):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text[:100]) if m.type == "error" else None)
    page.set_default_timeout(15000)
    page.goto(url)

    def btn(name):
        return page.get_by_role("button", name=name, exact=True)

    def nav(name):
        page.get_by_role("link", name=name, exact=True).click()

    expect(page.locator("h1")).to_have_text("Options overview", timeout=14000)
    page.evaluate("document.fonts.ready")
    btn("3M").click()
    expect(btn("3M")).to_have_attribute("aria-pressed", "true")
    page.locator(".chart").hover()
    expect(page.locator(".chart-tip")).to_be_visible()
    btn("Expand equity curve").click()
    expect(page.locator("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".account")).to_have_count(1)
    expect(page.locator(".option-mix")).to_contain_text("Calls vs puts")
    for kind in ("CE", "PE", "All"):
        page.get_by_label("Trade outcomes type").select_option(kind)
        expect(page.locator(".donut")).to_be_visible()
    page.locator(".instrument").first.click()
    expect(page.locator("dialog")).to_contain_text("Planned risk")
    btn("Close").click()

    nav("Options")
    btn("Standalone tests").click()
    page.get_by_label("Option type").select_option("PE")
    page.get_by_label("Expiry day", exact=True).select_option("Yes")
    assert page.locator(".bars .bar").count() == 3
    nav("Journal")
    page.get_by_label("Instrument", exact=True).select_option("CE")
    page.get_by_label("Outcome", exact=True).select_option("Win")
    with page.expect_download() as download:
        btn("Export CSV").click()
    path = exports / "filtered.csv"
    download.value.save_as(path)
    exported = path.read_text().splitlines()
    assert len(exported) > 5 and all(' CE"' in row for row in exported[1:])
    assert exported[0].endswith("backtest_mode") and all(
        row.endswith('"strict"') for row in exported[1:]
    )

    nav("Risk")
    expect(page.get_by_label("Options stop", exact=True)).to_have_value("20")
    assert "margin" not in page.locator("body").inner_text().lower()
    page.get_by_label("Planned loss per trade", exact=True).fill("4800")
    btn("Save settings").click()
    expect(page.locator(".toast")).to_contain_text("Settings saved")
    page.reload()
    expect(page.get_by_label("Planned loss per trade", exact=True)).to_have_value("4800")

    btn("Open market data").click()
    btn("Dhan API").click()
    expect(btn("Sync market data")).to_be_disabled()
    assert "futures" not in page.locator("dialog").inner_text().lower()
    btn("CSV import").click()
    page.locator("input[type=file]").set_input_files(str(ROOT / "examples" / "minute-format.csv"))
    btn("Import candles").click()
    expect(page.locator(".job")).to_contain_text("Imported", timeout=15000)
    btn("Open market data").click()
    expect(page.locator("dialog")).to_contain_text("1 session")
    expect(page.locator("dialog")).to_contain_text("Puts")
    assert "FUT" not in page.locator("dialog").inner_text()
    btn("Close").click()

    nav("Signals")
    btn("Start replay").click()
    expect(btn("Pause replay")).to_be_visible(timeout=18000)
    page.locator(".log tbody").wait_for()
    btn("Pause replay").click()
    btn("Step 1m").click()
    btn("Pause entries").click()
    expect(btn("Enable entries")).to_be_visible()
    btn("Exit all").click()
    expect(page.get_by_text("No open position", exact=True)).to_have_count(1)

    nav("Backtest")
    strict = page.get_by_role("radio", name="Strict", exact=True)
    explore = page.get_by_role("radio", name="Exploratory", exact=True)
    expect(strict).to_be_checked()
    explore.check()
    expect(explore).to_be_checked()
    expect(page.get_by_text("Strict mode", exact=True)).to_be_visible()
    expect(page.get_by_text("Run a new backtest to see Exploratory results.")).to_be_visible()
    page.get_by_label("Start date", exact=True).fill("2026-10-01")
    btn("Run backtest").click()
    expect(page.locator(".job")).to_contain_text("Backtest complete", timeout=60000)
    expect(page.locator(".notice.warn").first).to_contain_text("No separate holdout")
    expect(page.get_by_text("Exploratory mode", exact=True)).to_be_visible()
    expect(page.locator(".gap-audit")).to_have_count(0)
    page.reload()
    expect(explore).to_be_checked()
    btn("Saved runs").click()
    expect(page.locator("dialog .run-choice").first).to_contain_text("Exploratory")
    page.get_by_text("Synthetic demo · Included run", exact=True).click()
    expect(page.locator("dialog")).to_have_count(0)
    expect(page.get_by_text("Holdout", exact=True)).to_be_visible()
    expect(strict).to_be_checked()
    for width in [360, 390, 768, 1024, 1440]:
        page.set_viewport_size({"width": width, "height": 890})
        for name in ["Overview", "Signals", "Backtest", "Options", "Risk", "Journal"]:
            nav(name)
            expect(page).to_have_title(name + " · NiftyDesk")
            page.evaluate("() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            assert page.evaluate("document.body.scrollWidth<=window.innerWidth"), (name, width)
            assert "futures" not in page.locator("body").inner_text().lower(), name
    assert not errors, errors
    print(
        "Dashboard smoke passed. All six views, five viewport sizes, trade details, filtered CSV, "
        "limits, data import, paper controls, both backtest modes and switching reports."
    )


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    temp = ROOT / "artifacts"
    temp.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=temp) as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("DHAN_")}
        env["NIFTYDESK_HOME"] = tmp
        server = subprocess.Popen(
            [sys.executable, "-m", "niftydesk", "--port", str(port)], env=env, cwd=ROOT
        )
        try:
            for _ in range(150):
                try:
                    if httpx.get(url + "api/state", timeout=2, trust_env=False).is_success:
                        break
                except httpx.HTTPError:
                    pass
                if server.poll() is not None:
                    raise RuntimeError("Local server exited.")
                time.sleep(0.15)
            else:
                raise TimeoutError("Dashboard startup timed out.")
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                try:
                    exercise(page, url, Path(tmp))
                except Exception:
                    page.screenshot(path=str(temp / "ui-failure.png"), full_page=True)
                    raise
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(30)


if __name__ == "__main__":
    main()
