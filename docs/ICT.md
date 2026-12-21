# NiftyDesk · ICT V1

For the combined **NiftyDesk-Raid-Premium.zip** release, follow the [new installation and patch steps](RAID_PREMIUM.md). This guide documents the original V1 archive and its four setups. They remain available in the combined release.

**Historical NIFTY 50 options research** &nbsp; / &nbsp; Version 1.0.0 &nbsp; / &nbsp; Local installation

Start in a separate folder to leave your existing application, settings and trading history untouched. The ZIP contains the complete application and built dashboard. No broker credentials, Node installation or market downloads are needed to try it.

### Install once

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). Open a terminal in the folder containing **NiftyDesk-ICT.zip**. Compare its SHA-256 with the ZIP line in **NiftyDesk-ICT-SHA256SUMS.txt** before extracting. Use an unused destination folder. The first launch needs internet access to install Python 3.12 and the locked dependencies.

**Windows PowerShell**

```powershell
Get-FileHash .\NiftyDesk-ICT.zip -Algorithm SHA256
Expand-Archive .\NiftyDesk-ICT.zip -DestinationPath "$HOME\NiftyDesk-ICT"
Set-Location "$HOME\NiftyDesk-ICT\NiftyDesk"
$env:NIFTYDESK_HOME = "$HOME\NiftyDesk-ICT\study-data"
.\start.bat
```

**macOS or Linux**

```sh
shasum -a 256 NiftyDesk-ICT.zip    # Or use sha256sum on Linux
unzip NiftyDesk-ICT.zip -d "$HOME/NiftyDesk-ICT"
cd "$HOME/NiftyDesk-ICT/NiftyDesk"
export NIFTYDESK_HOME="$HOME/NiftyDesk-ICT/study-data"
sh start.sh
```

### Open and reopen

1. Leave the terminal running. Visit **http://127.0.0.1:4137** on the same machine. The included ranked breakout opens first.
2. Stop the server with **Ctrl+C**. To reopen your work, repeat the final three commands for your system. Use one server per data folder.
3. If the port is busy, append `--port 4140` to the launch command and visit `http://127.0.0.1:4140`. Keep the server on loopback.

> The ICT workspace simulates historical fills. It has no broker connection or real order route. All screenshots and example returns in this guide use generated data.

## Run your first study

Open **Backtest → Strategy**. Choose **Liquidity raid, structure shift and FVG return**, keep **Synthetic demo** and use **1 Dec 2024 through 30 Nov 2026**. Leave **Frozen V1 settings** in place. Click **Run backtest**. The previous report stays available until the new study is saved.

![Backtest with the primary ICT strategy selected on synthetic data](ict-backtest.png)

| Setup | What it looks for |
|---|---|
| Liquidity raid, structure shift and FVG return | A raid, confirmed shift and linked fair value gap, followed by a separate return. Long CE or PE. |
| Multi-timeframe raid | Experimental five-minute shift and predefined search across five to one-minute gaps. Long CE or PE. |
| Afternoon low sweep | Experimental afternoon undercut. Long CE only. |
| Opening shift, later sweep and reclaim | Experimental opening shift first, followed by a later sweep and reclaim. Long CE only. |

**Index diagnostics** checks all four setups without option performance. **Compare ICT V1** runs independent accounts when data is eligible. The ranked model is confined to its own reference. See [the frozen rules](ict_v1/STRATEGIES.md) for precise conditions and [the catalogue](ict_v1/catalogue.json) for evidence IDs.

## Replay 7 September 2026

In the full primary study, open **Signals**. Select **7 Sep 2026**, set **30 min/s**, leave **Pause on fills and locks** checked and select **Start replay**. The event timeline follows the historical clock. All displayed times are IST.

![Synthetic 7 September replay paused at the put entry](ict-entry.png)

1. At **10:43** the account buys **65 units** of the **25,400 PE expiring 8 Sep** for **₹73.05**. The stop is ₹58.40. Starting equity for this date is ₹4,96,844.73.
2. To test recovery, stop and relaunch with the same data directory, then reload **Signals**. Check the paused position. Select **Step 1m**, then **Resume replay**.
3. **11:31** brings an index invalidation. The exit at ₹61.70 gives gross −₹737.75, fees ₹56.88, net **−₹794.63** and equity **₹4,96,050.10**. [See the exit screenshot](ict-exit.png). Resume to the cutoff to reconcile the day.
4. **Restart** rewinds the clock. Starting a different date replaces this account’s replay checkpoint. The saved study and Journal stay intact.

## Inspect a decision and export trades

Open **Journal**. Select the run, setup and account. Choose **7 Sep 2026 → PE → Loss → Holdout** to isolate the replayed trade. **Export filtered CSV** includes all matching rows across pages. Select an instrument to see the charge breakdown.

![Filtered synthetic put trade and its decision in the journal](ict-journal.png)

**Decision trace** covers the selected date independently of trade filters. Open the **10:43 GAP_RETURN** event. Compare **Known at** times to the decision and inspect the evidence IDs. The [expanded trace](ict-trace.png) separates index points, including liquidity, gap, protection and target, from the rupee premium used for a fill.

For a no-trade example, select **Opening shift, later sweep and reclaim** from the comparison. Choose a trace date with rejections and click **Rejected**. Setup rejections occur before any option order. Execution rejections explain why a valid signal did not fill.

## Read the comparison

Open **Backtest → Strategy → Compare ICT V1**, keep the full demo range and run it. Select an account in **Overview** or **Options**. Each account starts with ₹5,00,000. Never add the curves. **Risk** displays the selected account’s effective limits and locks. [Mobile overview](ict-mobile-overview.png) uses the same selection.

![Independent synthetic comparison accounts and their slippage variants](ict-comparison.png)

The study has **521** sessions, with **260** for earlier history and reference fitting, **261** evaluated and the last **65** held out. The 21 accounts comprise 4 setups × 2 exit policies × 2 slippage settings, ATM momentum and ranked breakout at both costs, plus cash.

| Native account | Closed | Net | Holdout closed | Holdout net |
|---|---:|---:|---:|---:|
| Liquidity raid | 114 | −₹11,748.28 | 31 | −₹8,593.01 |
| Multi-timeframe raid | 9 | −₹4,791.95 | 2 | +₹441.78 |
| Afternoon low sweep | 23 | −₹2,586.28 | 7 | −₹161.23 |
| Opening reclaim | 0 | ₹0.00 | 0 | ₹0.00 |

Fills already include slippage. Deduct fees once. A dash denotes an unavailable or undefined value. Fewer than 30 closed trades is a small sample. No native ICT setup had a positive full-period net result on this generated tape. These figures test the software and cannot estimate real returns.


## Use local history and protect old reports

### Check what you are importing

1. In **Market data → CSV import**, load prior one-minute sessions in the [NiftyDesk CSV format](DATA.md). Use **Local market data** in Backtest. Verify the saved dates first. The importer labels any local CSV as local, including synthetic files.
2. Leave the checkbox clear for index diagnostics. Confirm it for this run only if you have checked **expiry, strike, CE/PE, lot size, tick, actual volume and premiums** throughout each held contract. A rolling ATM series can silently switch instruments.
3. Options require at least six supplied dates, priced contracts and an eligible evaluation session. ICT needs three completed prior sessions within the selected range. Inspect **Session coverage** and **Saved inputs and fingerprints**. Repairs to the market store need a new study.

### Understand the safeguards

Each setup freezes its ATM contract and checks cash and whole lots. Starting limits are ₹5,000 per trade and ₹10,000 per day, a 20% premium stop and one lot. Regular entries stop at 15:05 IST with exit at 15:20. Gaps, fees or slippage can exceed a planned loss. The historical volume check is a candle-based approximation of liquidity.

ICT leaves an unpriced holding unresolved and blocks subsequent entries. Closed subtotals cannot value that position. Ranked breakout keeps its own Strict and Exploratory gap modes. Short ICT samples labelled **Exploratory** lack a separate holdout. They retain the same missing-price safeguards.

### Reopen or roll back

**Backtest → Saved runs** reopens a report and its selected account. Select **Synthetic demo · Included run** to restore ranked breakout. A full generated study uses about 160–175 MiB in testing. Local size depends on the number of contracts. Preserve the entire data directory, including `ict-v1` and its snapshots, for replay.

Stop the server before backups. To test prior history, start with a **copy** of the complete original data folder and set `NIFTYDESK_HOME` to that copy. To revert, close the test server, open a new terminal and launch the original application with its original data folder. No database conversion is necessary.

### Optional patch installation

The ZIP already includes the changes. To apply the separate patch from a repository containing `025cb2972b26c1634f2e76d132ddc3b948297389`, place the patch one directory above the checkout. These Git commands work in PowerShell and POSIX shells.

```sh
git status --short
git worktree add -b local/ict-review ../NiftyDesk-review 025cb29
cd ../NiftyDesk-review
git apply --check ../NiftyDesk-ICT.patch
git apply ../NiftyDesk-ICT.patch
```

Launch from the review folder with a separate data folder. The original checkout stays in place for rollback.


## Reproduce the checks

Open a fresh terminal in the extracted **NiftyDesk** project root. Use the setup for your system followed by the shared commands. The browser tests use a disposable local server and generated data. The full run can take several minutes. Allow about 2 GiB of temporary space plus dependencies.

**Windows PowerShell**

```powershell
$env:NIFTYDESK_HOME = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $env:NIFTYDESK_HOME | Out-Null
$ref = Join-Path $env:NIFTYDESK_HOME "reference"
$zip = Join-Path $env:NIFTYDESK_HOME "NiftyDesk-ICT.zip"
```

**macOS or Linux**

```sh
export NIFTYDESK_HOME="$(mktemp -d)"
ref="$NIFTYDESK_HOME/reference"
zip="$NIFTYDESK_HOME/NiftyDesk-ICT.zip"
```

**Run on either system**

```sh
uv sync --frozen
uv run --frozen python -m pytest -q tests/ict_v1
uv run --frozen python -m pytest -q
uv run --frozen python -m scripts.verify_replay
uv run --frozen ruff check niftydesk scripts tests
uv run --frozen python -m niftydesk.ict_v1 trace raid
uv run --frozen python -m niftydesk.ict_v1 trace raid --quotes
uv run --frozen python -m niftydesk.ict_v1 compare --reconcile --output "$ref"
uv run --frozen python -m niftydesk.ict_v1 audit "$ref"
uv run --frozen python -m scripts.verify_ict "$ref"
uv run --frozen playwright install chromium
uv run --frozen python -m scripts.smoke_ui
uv run --frozen python -m scripts.smoke_ict --full
uv run --frozen python -m scripts.package "$zip"
```

To rebuild the included web assets, use Node.js 22.12+ and npm. Run the following before the browser tests. Run `git diff --check` only in a Git checkout.

```sh
cd frontend
npm ci
npm run build
cd ..
```

The current suite includes **77 original**, **120 supplied** and **14 dashboard** tests. Independent checks compare the actual app with the CLI, reconcile **4,176** ICT account-sessions and audit **9,115** journal rows including variants. The ordinary replay reconciles **429** trades over **65** holdout sessions.

## Compatibility and verification notes

This integration targets parent `025cb29`. The original [pack documentation](ict_v1/README.md) describes the earlier `2bf4c40` baseline, before any dashboard integration. All 38 pack files retain their supplied bytes. The original offline CLI remains available. The application ZIP contains no saved test studies or credential files.

### What changed between those parent revisions

The later parent added Strict and Exploratory gap reporting to ranked breakout. The pinned demo, single raid study and comparison were regenerated or read independently at both revisions. Every pre-existing field matched. The file hashes differ only because the following fields were added to the JSON.

| File | Additions on the newer parent |
|---|---|
| Bundled demo report | Strict mode, 261 false exclusion flags and 8 empty excluded and 2 empty unresolved lists |
| CLI single raid | 15 empty excluded and 15 empty unresolved lists |
| CLI comparison | 315 empty lists of each kind and 1,305 false reference exclusion flags |

The dashboard retains the existing demo and model bytes. Its stored summaries add identifiers, input hashes and timestamps. It loads dated decisions and trades from a separate journal. Reconstructed summaries, curves, diagnostics, decisions and fills match the corresponding CLI data.

### Reference SHA-256 values

```text
Bundled report · 2bf4c40
e22363b0b1fe3c164166a94e32d1d0237d22f59535283cee2e18b49fe3be1738
Bundled report · 025cb29 and this release
2de4a02bd6178f44d454541991a93b2a22cc4082b092f3073d6c5e7d3d3ca988
Single raid · 2bf4c40
64fe721711b0014ca1ef2f304f0853a35c1165e3e986c5273063b181db802516
Single raid · 025cb29 and this release
8c32f8a336efc3e8011d1a2d8f2f9abccdb38b5c75512f90afcf09f0d063f1b3
Comparison · 2bf4c40
78608f7e09d6fde43046d9336fe243a4213a52912fc4b290aea97fd105547ef2
Comparison · 025cb29 and this release
27d6c602655db62c46234cafb34e50ec5f4a6e66592a5a6d5ee9a739357953f5
```

Verification used Linux, Python 3.12 and Chromium, including mobile-sized viewports. The Windows commands use the existing launcher. Platform and locale can affect rendered labels or bytes. Live market performance, broker connectivity and real executions are outside these checks.
