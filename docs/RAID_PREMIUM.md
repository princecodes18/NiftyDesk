# NiftyDesk • Liquidity raid and option premiums

**Local historical research for NIFTY 50 calls and puts.** Run the original liquidity raid, structure shift and fair value gap return against different ways of entering and exiting the **same option**. Use the dated charts to see whether a premium stop came before the index crossed its protection. Test a daily profit lock independently from the daily loss limit.

The comparison is optional. Ranked breakout opens first in an empty installation. Original ICT V1 runs, settings, command line and the included demo stay separate. The premium study cannot connect to a broker, stream signals, trade a paper account or place orders. Use **Signals** for historical replay. No Dhan login or TOTP is required.

## Install the complete ZIP

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). The first launch installs Python 3.12 and locked dependencies over the internet. The interface is already built. Open a terminal beside the ZIP, compare its hash with the matching line in `NiftyDesk-Raid-SHA256SUMS.txt` and use a new destination directory.

**Windows PowerShell**

```powershell
Get-FileHash .\NiftyDesk-Raid-Premium.zip -Algorithm SHA256
Expand-Archive .\NiftyDesk-Raid-Premium.zip -DestinationPath "$HOME\NiftyDesk-Raid"
Set-Location "$HOME\NiftyDesk-Raid\NiftyDesk"
$env:NIFTYDESK_HOME = "$HOME\NiftyDesk-Raid\study-data"
.\start.bat
```

**macOS or Linux**

```sh
shasum -a 256 NiftyDesk-Raid-Premium.zip    # Linux also offers sha256sum
unzip NiftyDesk-Raid-Premium.zip -d "$HOME/NiftyDesk-Raid"
cd "$HOME/NiftyDesk-Raid/NiftyDesk"
export NIFTYDESK_HOME="$HOME/NiftyDesk-Raid/study-data"
sh start.sh
```

Visit **http://127.0.0.1:4137** on the same computer. If another installation uses this port, append `--port 4140` to the launch command and use that port. Use a single server per data folder. Stop with **Ctrl+C**. Repeat the last three commands in the same block to reopen. Use **Backtest → Saved runs** to return to a previous report or to the included ranked breakout.

**Keep a separate copy of existing work.** Stop the old server and copy its entire private data directory into an unused folder. Point `NIFTYDESK_HOME` to that copy before launching to reuse local history. Keep the source installation and original data together for rollback. To roll back, stop the test server and start the old version in a fresh terminal with its original data folder. The older version does not understand the new study format. Avoid sharing a data directory between versions.

## First run with synthetic prices

1. Open **Backtest → Strategy → Liquidity raid · Option premium study**. The separate form starts with a five-lot ceiling and a ₹5,000 net daily target. The regular V1 example remains one lot. The lot ceiling applies only when cash and both loss budgets allow it.
2. Leave **Synthetic demo** and the full date range selected. Under **Strategy and risk parameters**, inspect the ₹5,00,000 example balance, ₹5,000 risk per trade, ₹10,000 daily loss limit, 20% option stop, one adverse tick per fill, ₹20 per order and 15:20 IST cutoff. Run the backtest.
3. Open **Overview** and select an account or a row under **Same setup, different executions**. Toggle **2× slippage** to see the same rules at twice the adverse ticks. Each simulation has its own capital. Their returns cannot be combined.
4. On **Original V1**, expand **Premium stops versus spot**. A date opens that session’s Journal. Slide across **Spot and premium history** to compare minute ranges. When a later exit is priced, the checkbox adds a shaded hypothetical path. The stop review CSV contains the corresponding amounts.
5. Under **Risk**, compare an account labelled **day lock** with the matching unlocked rule. Inspect triggers, amounts actually booked, missed entries, change in drawdown and the day-lock CSV. A negative drawdown change means the drawdown became smaller.
6. Under **Journal**, select the date, inspect fills, charges and decisions, and export the filtered trades. Open **Signals** for the same account and replay date. The clock pauses on fills or a new lock when enabled. Restarting restores a paused checkpoint.

**All screenshots in this guide use synthetic data.** They verify the controls. They provide no evidence about market returns.

![Synthetic Backtest form with five-lot example and editable daily target](premium-setup.png)

![Fourteen independent synthetic executions in the base cost view](premium-comparison.png)

## Stop trading at the daily target

Use a positive threshold in **Daily profit target**. ₹5,000 is an example equal to 1% of the original example balance. The amount stays fixed in rupees if you change capital. There is no requirement to trade each day or to make up a prior loss.

- **Before entry**, check cash, the hard stop, slippage, fees, the remaining daily loss allowance and the lot ceiling. Skip a trade that cannot fit one whole lot. At most one position is open. CE and PE share a daily limit in the same account.
- **At a sale**, check the day’s realized net. After a partial sale, include the booked part once. **At each completed minute** with a position, also check the total net liquidation value for the day, including a hypothetical sale of the remainder after adverse ticks and fees. A high inside a candle cannot trigger the profit lock on its own.
- **At or above the threshold**, block additional entries immediately. If any units remain, schedule a full exit at the next decision open. A valid earlier hard stop or another scheduled exit still takes precedence. Do not raise the objective or open an opposite-side option.
- **After a gap**, the fill may be below the threshold or even negative. The lock stays set for the session. If a held price is missing, the account stays unresolved and performance is withheld. A later price never repairs that gap automatically.
- **At the next session**, reset the daily totals and lock. Retain cash, the risk limits and any unresolved exposure. A surviving unresolved position still blocks trading.

This prevents re-entry after a trigger. It cannot guarantee a minimum booked gain or prevent all drawdowns. Compare how much profit was preserved on losing reversals with how much was forfeited on continuing moves. Check holdout net, worst day, max drawdown and results at higher costs **before** deciding whether the rule was useful.

![Synthetic Risk screen with each target trigger and paired day](premium-locks.png)

## How to read an exit

The option chart uses the expiry, strike and side actually bought. Both panels use the same clock, with separate units. A stop reached within a minute may occur before or after the spot high or low in that minute. If the same minute also reached a spot boundary the stop order is ambiguous. The chart’s last observation at a scheduled exit is its open. References and executed fills can differ by slippage.

![Synthetic retrospective Journal with the same option and aligned spot history](premium-history.png)

The hypothetical comparison holds the same size and contract without premium or daily protection until the next structural exit or cutoff. It is available only when the evidence permits. It never contributes to trading P&L. Any missing later price leaves a blank. The read-only chart uses the saved snapshot and remains independent of the replay clock.

**Synthetic restart exercise.** Select **Dual + trail + partial**, choose 24 February 2026 and replay with pauses on fills. The example buys 325 units at 11:11, sells 130 at 11:14 and keeps 195. Restart here and resume. The trailing exit at 11:15 gives one closed position, ₹60 brokerage across three executions and ₹867 net. The trade table displays the quantity-weighted sale price. Open the trade for the actual sale prices.

![Synthetic replay immediately after a partial sale](premium-slice.png)


## Reproduce a historical run

Use **Market data → CSV import** in a separate home or use a copy of a previously verified local archive. See the [data guide](DATA.md) for the exact header. Check the exchange calendar, the actual contract on every day, expiry, strike, tick, lot, volume and pricing continuity. The original V1 setup uses the nearest eligible ATM option. A rolling ATM series or a synthetic option built from spot cannot establish premium results.

For a normal 09:15–15:29 session in IST with 375 one-minute index observations, specify **15:30** as the exclusive `session_close`. If omitted, storage may reserve 390 minutes. The last 15 blanks can prevent the three required prior sessions from qualifying. Do not pad the price history. Check shortened and special sessions separately. After fixing metadata, run a **new** study. Old studies retain their original snapshots.

- Select **Local market data**. Use the full two-year source interval for a later twelve-month evaluation. Skipping the first year changes the split. Include the original three completed prior sessions needed for context.
- Each request starts with verification cleared. Check **I verified the exact historical…** only after verifying the actual history for this run. Otherwise the output contains index diagnostics only. Aggregate minute totals cannot rule out a hole in a single strike.
- For the predeclared experiment use five lots maximum, the starting values in the first-run instructions, expiry day included, and ₹5,000 for the daily profit target. The main account is `raid.trail_lock`. Repeat the comparison at caps of one, three and six for size sensitivity. At five lots, change the base ticks to five for five and ten ticks. Repeat runs of the same data are correlated.
- Use the **Saved inputs and fingerprints** section to compare source snapshots and rules. The same market prices saved with different metadata, file encoding or compression may have different byte hashes.
- Annual scoring requires a priced local year with full chronology, complete eligible index dates, twelve months, at least 180 evaluation dates and 354–366 days between the first and last date. It compares simple net profit with 30% of initial cash. A 60-session holdout, when present, is inside the yearly evaluation. The gate checks the loaded dates. Verify any entirely absent dates independently.
- Keep short or synthetic runs for checking mechanics. Missing held prices suspend results. A zero signal count is different from a priced position with zero profit. A profitable historical window is insufficient for a live decision.

## Rules and limits

The original V1 signal is fixed. At its FVG return, freeze the nearest exact ATM option with the original strike, expiry, lot and tick. The original entry uses the next eligible open. **Dual** variants require one more completed minute with the option above its own return-bar high and the index moving in the correct direction. **Premium** variants remove only the extra direction check. Both require the spot levels to survive the wait. A missing premium, invalidation, target touch or lack of time cancels confirmation. An accepted entry uses the following open. A later ATM strike cannot substitute for the chosen contract.

| Account family | Difference to inspect |
|---|---|
| Original V1 | Unchanged fills and hard stop at the selected lot ceiling |
| Close stop | At 20%, a close schedules an exit. Size against a hard 30% backstop |
| Dual confirmation | One completed option and index confirmation, with hard or close stop |
| Dual + trail | With R equal to the initial premium at risk in points, activate at +0.5R on a close. Raise the stop to that close minus 0.5R from the next open, never lower it |
| Dual + trail + partial | Sell half the lots rounded down once at a qualifying open, only if the sale remains profitable net and a whole lot can stay open |
| Premium + trail | Same option breakout with original spot boundaries intact |
| Premium + runner | Let the premium trail continue after the original spot target. Invalidation, protective stops and cutoff remain active |

Rows labelled **day lock** add the profit rule to the corresponding execution. Fourteen accounts run at base costs and fourteen at doubled adverse ticks. A three-execution position pays brokerage on one buy and two sells. Slippage is already included in gross P&L. Net subtracts the separate charges. The [predeclared protocol](RAID_PROTOCOL.md) gives the sizing, uncertainty and comparison rules. A block resample describes sensitivity to the historical sequence and cannot model a new market regime.

## Verification

With [uv](https://docs.astral.sh/uv/) installed, run these commands from the application folder. Keep production data separate. For the browser test use Chromium or install it with the listed Playwright command. The synthetic test creates and removes a separate temporary home. Allow several minutes for a full replay.

```sh
uv sync --frozen
uv run --frozen python -m pytest -q
uv run --frozen python -m scripts.verify_replay
uv run --frozen playwright install chromium
uv run --frozen python -m scripts.smoke_premium --screenshots artifacts/premium
```

To check a saved, priced premium run, stop the app and use the same `NIFTYDESK_HOME` as above. The verifier reads the stored records, validates file and policy hashes, checks exported cells and compares end-of-day replay with the journal. The default is the selected run. Add `--run` and the full run ID to choose another saved study. Use `--csv-only` for a quick check or omit `--account` and `--date` to replay all 28 accounts for the whole evaluation window.

**Windows PowerShell**

```powershell
uv run --frozen python -m scripts.verify_premium --home "$env:NIFTYDESK_HOME" --account raid.partial --date 2026-02-24
```

**macOS or Linux**

```sh
uv run --frozen python -m scripts.verify_premium --home "$NIFTYDESK_HOME" --account raid.partial --date 2026-02-24
```

## Source checkout and rollback

No patch is necessary when using the ZIP. For a local Git review from the original base, put `NiftyDesk-Raid-From-Main.patch` in the parent of the checkout. From the checkout run the following in PowerShell or a POSIX shell.

```sh
git worktree add -b review/raid-premium ../raid-review 025cb2972b26c1634f2e76d132ddc3b948297389
cd ../raid-review
git apply --check ../NiftyDesk-Raid-From-Main.patch
git apply --index ../NiftyDesk-Raid-From-Main.patch
git diff --cached --check
```

If the previous ICT integration is already present at `56f13163044bc3b94cdd54a61db1cd590ff7422f`, use that base and `NiftyDesk-Raid-Premium.patch` instead. Apply only one patch. The compiled web client is included. In VS Code, open the folder that contains `start.bat` and `start.sh`, and set a separate data home in the integrated terminal. Switch back to your original folder and data for rollback. Changes remain local until you decide how to incorporate them into your repository.

The original [ICT V1 guide](ICT.md) describes the other setups, core CLI and historical compatibility. The CLI produces the native V1 output. The new premium comparison, second policy fingerprint, post-session path, lock and stop diagnostics, journals and UI are NiftyDesk extensions. The original engine, original comparison accounts, seeded demo and original setup implementations are unchanged.

## Further reading

- The Options Industry Council covers [delta](https://www.optionseducation.org/advancedconcepts/delta), [gamma](https://www.optionseducation.org/advancedconcepts/gamma), [theta](https://www.optionseducation.org/advancedconcepts/theta) and [vega](https://www.optionseducation.org/advancedconcepts/vega). A spot level alone cannot predict the option exit price.
- [NSE NIFTY derivatives](https://www.nseindia.com/products-services/equity-derivatives-nifty50), [NSE statutory charges](https://www.nseindia.com/invest/first-time-investor-sebi-turnover-fees-stt-other-levies) and [Dhan pricing](https://dhan.co/pricing/) provide contract and cost context. Review assumptions against your contract notes.
- [FINRA on stop execution risk](https://www.finra.org/investors/insights/stop-orders-factors-consider-during-volatile-markets) illustrates general gap risk. Historical minute bars cannot establish bid depth, queue priority or live fills.
- [Bailey et al. on backtest overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf) and [time-series block resampling](https://arch.readthedocs.io/en/latest/bootstrap/timeseries-bootstraps.html) explain why repeated trials on the same dates need independent verification.
