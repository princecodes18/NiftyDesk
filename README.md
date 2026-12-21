# NiftyDesk · NIFTY 50 options

NiftyDesk is a local dashboard for **buying NIFTY 50 calls and puts**. The NIFTY 50 index provides the 1, 5 and 15-minute signals. The default ranked breakout uses a model to rank eligible options. Each simulated account shares one balance across calls and puts. The app supports backtesting, historical replay and paper trading on Dhan quotes. **It cannot place broker orders.**

> **Keep your Dhan account private.** Revoke any access token shared in chat, email or code. Generate a fresh one on [Dhan Web](https://web.dhan.co/) under **Profile → Trading & Data APIs**. Use it only at the private terminal prompt on your own computer. You do not need a token for the demo, file imports or replay.

## Liquidity raid and option premium study

Use [the local installation and research guide](docs/RAID_PREMIUM.md) for the full ZIP, upgrade, rollback and tests. Open **Backtest → Strategy → Liquidity raid · Option premium study**. This optional historical comparison uses the original ICT V1 structure shift and fair value gap return. Compare confirmation on the same option, hard and close stops, trails, partial sales, and daily profit locks with identical unlocked accounts. **Journal** aligns spot and the exact premium around each sale.

The separate form starts with a five-lot ceiling and a ₹5,000 net daily profit trigger. Caps from one through six are allowed within the cash and loss budgets. A trigger blocks further entries until the next session and schedules an exit for any remainder at the next open. Gaps can leave less than the trigger amount. The [evaluation protocol](docs/RAID_PROTOCOL.md) treats 30% as a historical test threshold. No future return is promised. The comparison does not change the default strategy or paper risk settings.

## ICT V1 historical research

The local **NiftyDesk-Raid-Premium.zip** includes four rule-based setups. Open **Backtest → Strategy** to run one setup, compare the independent accounts or inspect index diagnostics. Choose **Backtest → Saved runs → Synthetic demo · Included run** to return to ranked breakout. ICT uses frozen historical sessions only. Streaming and manual trading controls are unavailable for ICT.

See the [ICT V1 guide](docs/ICT.md) for clean installation, exact-contract verification, synthetic screenshots, replay, test commands and rollback. This integration is local. A standard checkout of the remote main branch may lack these files.

## Start in three steps

1. Extract **NiftyDesk-Raid-Premium.zip** for the integrated version. For the original remote version, [download the latest ZIP](https://github.com/princecodes18/India_F-O-/archive/refs/heads/main.zip) and extract it, or run `git clone https://github.com/princecodes18/India_F-O-.git`. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if needed. The first launch uses the internet to install Python 3.12 and locked packages. The interface and demonstration data are already built.
2. Open the project folder containing `start.bat` and `start.sh`. Run the command for your system and keep the terminal open.
3. Open **[http://127.0.0.1:4137](http://127.0.0.1:4137)** in a browser on that computer. Press **Ctrl+C** in the terminal to stop the server.

| System | Start offline demo | Start with private Dhan prompt |
|---|---|---|
| Windows PowerShell | `.\start.bat` | `.\start.bat --dhan` |
| macOS or Linux | `sh start.sh` | `sh start.sh --dhan` |
| Any system with uv | `uv run --python 3.12 --frozen --no-dev python -m niftydesk` | Add `--dhan` to the command |

If 4137 is occupied, add `--port 4140` and open `http://127.0.0.1:4140`. The application binds to IPv4 loopback. Keep it on a private, trusted computer. Do not expose it through a public tunnel or proxy.

## Update an existing VS Code checkout

For the local ICT version, follow the [isolated installation or patch steps](docs/RAID_PREMIUM.md) to keep your original checkout intact. The following steps apply to the remote main branch.

1. Stop the app with **Ctrl+C**. Back up your private `data/` folder or the directory selected by `NIFTYDESK_HOME`.
2. Open your existing repository folder in VS Code. In the integrated terminal, check `git status`. Save any local code edits before updating. On `main` run `git pull --ff-only origin main`.
3. Restart with the same command and data directory, then reload the browser. The checked-in web client includes the new dashboard. No Node build or reimport is needed.

The app keeps your options balance, limits, saved runs, candles and journal entries. It ignores futures in old mixed files, including positions, trades, models and risk settings. A mixed CSV can be reused as-is. A futures-only file cannot create a market session. Older results open as options-only views. Start a new backtest to include changed data or use the latest diagnostics. See [upgrading local data](docs/DATA.md#contract-files-and-upgrades).

## Try the default ranked breakout without a broker

![NiftyDesk dashboard showing the options account and a calls versus puts breakdown for the synthetic demo](docs/overview.png)

1. **Overview** shows one options balance, its equity curve, and the trade count, win rate and net P&L for calls and puts. Filter **Trade outcomes** by option type. The included run covers 521 **artificial** weekday sessions from December 2024 through November 2026. Its trades say nothing about expected NSE returns.
2. **Signals → Session replay → Start replay** advances through the final evaluation window. Try 30 November 2026 at 5 simulated minutes per second. **Pause replay** and **Step 1m** inspect decisions. **Pause entries** leaves exits active. **Exit all** requests simulated exits and pauses new entries.
3. **Options** switches between the model's chosen strikes and independent ATM, ITM and OTM tests. Filter calls, puts, weekly or monthly series and expiry days. The three standalone tests can overlap. Avoid adding their P&Ls together.
4. **Journal** lets you select a backtest or a saved paper session, filter trades and export CSV. Select an instrument for the setup, stop, forecast, fill, fees and exit reason.
5. **Risk** changes defaults for new studies and fresh paper sessions. **Backtest** lets you override settings for a study, compare strategies, review data coverage and reopen saved runs.

## Test with your own data

1. Click the data badge in the header, or **Backtest → Market data**. Use **CSV import** for your one-minute index and exact contract files. The [data guide](docs/DATA.md) lists the columns and explains how to fill gaps.
2. For Dhan, start with `--dhan`. Both prompts are hidden. In **Market data → Dhan API**, verify access, then sync a few prior trading days before requesting a long period. An active Data API subscription is required. **Verify access** checks authentication. The data requests check actual coverage.
3. Check **Local data → Warnings only**. Dhan documents intraday history for active instruments. Its separate expired options feed uses rolling strikes. A held option can move outside the downloaded strike range. Check that exact strike and expiry throughout the trade. Use a wider download range or import verified one-minute candles for missing contracts.
4. In **Backtest**, choose a mode, select **Local market data**, check the dates and settings, then click **Run backtest**. Aim for two years of complete sessions to get a separate holdout. Review the holdout, double-slippage comparison and coverage before interpreting performance. A successful run alone does not establish an edge.
5. For streaming **paper** trades, select a trained market-data run in **Saved runs**. Use **Signals → Dhan feed → Connect paper feed** during a regular NSE weekday session. The app refuses the built-in synthetic model. Keep the local server awake and connected. A disconnected stream has no executable prices.

### If a trade stops at a missing candle

Strict and Exploratory are ranked breakout modes. ICT always blocks entries following an unresolved exposure. Repair the data and run a new study to evaluate a corrected history.

Open **Backtest → Saved runs** and select the original study. Check the dates, source and risk settings. Select **Exploratory** and click **Run backtest** to continue through the rest of your history. You can reuse the saved candles. The original report remains available.

| Backtest mode | What happens when a held option has a missing or zero-volume minute |
|---|---|
| **Strict** (default) | The affected simulation stops at that minute. The open trade remains unresolved. Use this mode to check your data and validate a repaired history. |
| **Exploratory** | The simulator records the unpriced entry separately, skips the rest of that day and resumes the next session with the balance from closed trades. |

**Backtest → Price gaps** lists the affected contracts and times in IST. Select a simulation or use **Export all gaps** for the full CSV. The same gap can affect several independent simulations. **Journal → Export CSV** contains only closed trades. An excluded trade contributes no exit, fees, win, loss or breakeven. Its true outcome is unknown. Exclusions can bias both the return and drawdown.

The mode only changes how a position with missing prices is handled after entry. Both modes use the same signals, training data and holdout rules. Saved replays inherit their report's mode. Fresh replays use Strict. Dhan streaming keeps its existing protections. See the [execution rules](docs/METHOD.md#simulated-execution) and [data repair steps](docs/DATA.md#repair-a-gap-in-a-held-option).

### If only the index has data

Open **Market data → Local data → Retry missing options**. Pick a saved date in **Through**. Use **Check NSE files** to verify the contracts and **Test Dhan candles** to check each feed. If the NSE download fails, **Import reference pack** accepts a current NiftyDesk pack or an original NSE F&O bhavcopy ZIP for a supported date. Choose **Sync missing options**, check coverage, then run a new backtest. The [recovery guide](docs/DATA.md#recover-index-only-sessions) explains expiry-day corrections, skipped requests, empty responses and CSV fallback.

## Ranked breakout starting assumptions

| Setting | Default |
|---|---|
| Simulated starting cash | ₹5,00,000 shared by calls and puts |
| Planned loss per trade | ₹5,000 including estimated costs |
| Daily loss threshold | ₹10,000 including open P&L |
| Exposure | One long option position and at most one whole lot |
| Options | Buy CE on a bullish setup or PE on a bearish one, 20% premium stop |
| Selection | Closest weekly or monthly expiry, including expiry day, ATM and one strike either side |
| Signal | 15-minute direction, preceding 5-minute range, confirmed 1-minute breakout |
| Timing | India Standard Time, no new entries from 15:05, scheduled exit at 15:20 |
| Execution | ₹20 brokerage per executed order and one adverse tick per candle fill |
| Cash required | Full option premium plus estimated round-trip fees |

Loss limits are fixed rupee amounts. At the starting balance they are 1% and 2%. Changing capital does not rescale them. A daily loss lock stops entries in both calls and puts. Gaps, thin order books, stale quotes and slippage can take a loss beyond the planned amount. Review [methodology and limitations](docs/METHOD.md) before relying on the results.

## Local storage and restart

- The default `data/` directory contains SQLite state, Parquet candles, saved reports and frozen replay data. Set `NIFTYDESK_HOME` to an absolute private folder before starting to use another location. Back up the entire directory with the server stopped. Use one server per data directory.
- Replay restarts paused. Streaming restarts disconnected, with entries paused and open positions queued for exit. Same-day reconnection retains the prior model, settings, positions and loss locks, including after a replay. A new trading day carries the closed balance for the same market report and starting capital. A different report or capital starts a new series on the next day.
- Saved reports from before the mode selector open in Strict mode. Repair historical gaps and run a new backtest to verify the data. An unpriced stream position locks the account in subsequent sessions of the same series.
- Dhan credentials are read from the private prompt or inherited `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` environment variables. They are not stored in the dashboard or its database. The application never asks for your PIN or TOTP. For a replacement token, restart with `--dhan`. A long sync can be resumed.
- A simulation may also use your own synthetic CSV. The label **Local market data** identifies the import source. You are responsible for checking the origin and quality of your files.

## Alternative installation with Python

Use Python 3.12 or 3.13 if you prefer pip. Run these commands in the extracted folder.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m niftydesk
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m niftydesk
```

## Development and verification

The backend uses FastAPI, NumPy, SciPy, scikit-learn, PyArrow and SQLite. The client uses React, TypeScript, Vite and local fonts. Only rebuilding the interface needs Node.js 22.12+ and npm.

Work from the repository root. After changing the frontend, rebuild and commit `frontend/dist/` alongside the source so a fresh checkout has the matching dashboard. Keep your private data directory, tokens and trade exports out of commits.

```sh
uv sync --frozen
uv run --frozen python -m pytest -q
uv run --frozen python -m scripts.verify_replay
uv run --frozen ruff check niftydesk scripts tests
cd frontend
npm ci
npm run build
cd ..
uv run --frozen playwright install chromium
uv run --frozen python -m scripts.smoke_ui
uv run --frozen python -m scripts.smoke_ict
uv run --frozen python -m scripts.smoke_premium
```

The browser test creates an isolated local server and strips Dhan credentials. `uv run --frozen python -m scripts.build_demo` regenerates the seeded synthetic study. See [third-party notices](frontend/THIRD_PARTY_NOTICES.txt) for distributed web assets.

## Reference links

- [Dhan access tokens](https://docs.dhanhq.co/markdown/api/v2/authentication/access-token.md), [intraday history](https://docs.dhanhq.co/markdown/api/v2/historical-data/get-intraday-historical.md), [expired options](https://docs.dhanhq.co/markdown/api/v2/expired-options-data/get-expired-options-data.md) and [market feed](https://docs.dhanhq.co/markdown/api/v2/live-market-feed.md)
- [Dhan pricing](https://dhan.co/pricing/) and [risk management policy](https://dhan.co/risk-management-policy/)
- [NSE contract specifications](https://www.nseindia.com/products-services/equity-derivatives-contract-specifications), [market timings](https://www.nseindia.com/market-data/market-timings), [derivatives reports](https://www.nseindia.com/all-reports-derivatives) and [statutory levies](https://www.nseindia.com/invest/first-time-investor-sebi-turnover-fees-stt-other-levies)
