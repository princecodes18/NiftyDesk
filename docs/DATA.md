# Market data guide

[Back to setup](../README.md)

The engine works in exchange-local time, **Asia/Kolkata**. It needs one-minute NIFTY 50 index candles for signals and traded premiums for exact call and put contracts. An ATM series that moves between strikes cannot reproduce the path of a held option.

## Dhan workflow

1. Use the private `--dhan` prompt on your computer. **Verify access** reads only the profile status. A valid token alone does not establish access to historical data or a live feed.
2. In **Market data → Dhan API**, select completed sessions since 8 July 2024. Start with two or three known trading days, including an expiry. The data API requires an active subscription. The sync checks the profile and obtains NIFTY 50 index minutes using NSE index ID 13.
3. The NSE F&O UDiFF daily report (bhavcopy) identifies the contracts that actually existed on each trading date. The worker reads the actual expiry, type, strike, ID, lot and daily high/low. This prevents the post-close master from silently dropping expiring contracts. Daily prices only check candidate candles for obvious mismatches. They never become intraday fills or model features. The app caches front contracts under `data/reference/`.
4. Sync uses the nearest listed option expiry. When an expiry matches the monthly date in the exchange report, the app uses the monthly flag. No second tick-size download is required. The app sends Dhan price requests only for the index and NIFTY 50 calls and puts.
5. For expired options the worker requests one day, type and relative strike at a time. It rebuilds fixed contracts from each returned row's actual strike. For active options it requests individual contracts near that session's observed index range. The observed range only determines what to download. Selection inside the simulator uses information available at the decision.
6. The download depth is separate from the strategy's strike count. For example, ±3 requests ATM and three strikes on each side for each type. That is 14 rolling option calls per expired session before other requests. A held strike can move outside this range. Try wider coverage or a CSV when contracts have gaps. Provider entitlements, limits and retention can vary.
7. The local worker serializes Dhan REST data requests and waits at least 230 ms between them. A long sync can take hours. It saves each session independently. On a network, token or rate-limit failure, restart as needed and use the same dates and depth with **Skip sessions already synced** enabled. Index blocks are fetched again. Previously successful option downloads are skipped. Sessions with warnings are retried.
8. **Local data** counts distinct priced minutes for the index and calls and puts at the nearest option expiry through the default cutoff. **Backtest → Session coverage** uses the report cutoff. A standard 09:15 through 15:20 window has 366 minute starts including the exit bar. Only positive-volume option minutes count. A complete chain can still have gaps in a held strike. Check for missing dates against the exchange calendar.

## Recover index-only sessions

When the index shows 366, Calls and Puts show zero and there is an NSE reference error, the index request worked. The exchange lookup then failed, so the app skipped the option requests to Dhan. A successful Dhan profile check does not test access to the NSE archive.

1. Preserve your existing `data/` directory. If updating an extracted copy, stop the old server first. Keep the same data directory or point `NIFTYDESK_HOME` to it before starting the updated app. Use the private `--dhan` prompt when you are ready to request prices.
2. Open **Market data → Local data → Retry missing options**. The form fills the first and last affected dates. Set both dates to the last affected trading day for a short test.
3. Click **Check NSE files**. This uses the **Through** date. It reports either a validated local cache, a successful NSE download, or the affected file and error. It requires no Dhan token. The server tries official NSE archive hosts for unavailable or malformed files. HTTP 401, 403 or 429 stops further NSE downloads for that job. A cached date can still be processed.
4. If the download fails, choose **Import reference pack**. Select a trusted current NiftyDesk reference ZIP or the original single-day NSE F&O bhavcopy ZIP. Keep it zipped. For example, use the [13 October 2026 NSE report](https://nsearchives.nseindia.in/content/fo/BhavCopy_NSE_FO_0_0_0_20261013_F_0000.csv.zip). The expected result on that date is 216 options expiring on 13 October.
5. Use **Test Dhan candles** after starting with `--dhan`. This is a read-only sample of the **Through** date. It contacts Dhan directly and saves nothing. The counts use the same 15:20 cutoff as Local data. A successful sample establishes that Dhan returned rows. A sync also checks their prices against the exact contract's daily range.
6. Choose **Sync missing options**. This retry reuses the saved index, requests only the incomplete side or sides of the option chain and preserves existing prices. Check the result in **Local data**. Use a full sync to extend dates, improve index coverage or widen the download range for a missing individual strike.
7. **Run a new backtest** on at least six local market sessions. Saved reports keep their original inputs. The model needs at least 80 fully priced option examples from the training window. A session can have many examples or none. A separate holdout requires about two years of consistent history in either backtest mode.

### Interpreting a Dhan test

| Result | What to check |
|---|---|
| Expiry unverified | The diagnostic can request rolling weekly ATM calls and puts using index ID 13 without a reference. A full sync still requires a checked expiry. Check the NSE files or import the matching reference ZIP. |
| Zero minutes | No usable candles arrived for the date and instrument. Check holidays, the selected expiry and positive volume. Dhan's [intraday API](https://docs.dhanhq.co/markdown/api/v2/historical-data/get-intraday-historical.md) documents active instruments. Expired calls and puts use the separate rolling endpoint. |
| Error | Read the feed message. For authentication or subscription errors, check the local token and Data API access. Resume later if rate limited. |
| Partial coverage | Check individual strikes. The [expired options feed](https://docs.dhanhq.co/markdown/api/v2/expired-options-data/get-expired-options-data.md) follows relative strikes. Widen the download range or import the actual fixed contracts. |

The test requests one ATM series per side for expired options. For active options it chooses one listed strike near the first index price. A reference pack contains metadata and validation ranges only. To check another provider, compare timestamps, OHLC, traded volume, lot, expiry, type and strike against a licensed sample before converting to the CSV format below.

### Contract files and upgrades

Version 3 stores only the nearest NIFTY call and put contracts. The reader also accepts version 2 packs and cached files, extracting only their option entries. Unversioned packs can omit expiring contracts and must be replaced with a current pack or the original bhavcopy. When an import reveals an earlier expiry, the app keeps later candles and flags the nearer expiry for repair. Run **Sync missing options** and start a fresh backtest.

[NSE circular FAOP/67135](https://nsearchives.nseindia.in/content/circulars/FAOP67135.pdf) describes a uniform ₹0.05 index option tick. To build a private pack, put the original UDiFF ZIP files from [NSE derivatives reports](https://www.nseindia.com/all-reports-derivatives) into one folder. Keep names such as `BhavCopy_NSE_FO_0_0_0_20260402_F_0000.csv.zip` intact. The builder can optionally cross-check option rows against a corresponding `NSE_FO_contract_02042026.csv.gz`. Run `uv run --frozen --no-dev python -m scripts.reference_pack path/to/downloads` from the repository root. Import `artifacts/nse-references.zip` in the app. Keep the files private.

The options-only app can read older mixed Parquet sessions and saved runs in place. Only the options training matrix is read from a saved model archive. The original mixed report stays on disk. Existing options paper positions, the daily loss lock, the balance and the options journal carry over. The app archives the previous mixed paper snapshot before replacing it. When updating a previously mixed session with saved futures candles, it also keeps the old Parquet snapshot. Make a full backup before upgrading.

An index warning for a single session is a separate data check. Compare the named date with the exchange schedule. For example, on [8 November 2026](https://nsearchives.nseindia.in/content/circulars/FAOP76940.pdf) continuous trading started at 14:20 IST. A compliant file for that day will have no 09:15 open. The regular-session strategy skips such days. Never fill missing minutes with invented prices.

## Repair a gap in a held option

1. Open **Backtest → Price gaps**. Select **ML model** to see the main account. Record the trading date, expiry, strike, CE or PE and first gap time in IST. **Export all gaps** also includes the standalone tests and benchmarks. A missing candle and a zero-volume candle are distinct causes.
2. Check the exact contract at that minute. **Local data** counts priced minutes across contracts. A full count for calls or puts can hide a gap in a single strike. Prices on either side of the gap cannot establish whether a stop was reached.
3. Obtain verified one-minute candles for that same contract from your data provider. For a rolling options download, try a wider strike range. If the provider has no candle or reports no trade, leave the gap visible. Never copy the previous price, use the next price, change strikes or manufacture volume.
4. Import verified replacement rows using the CSV format below. Start a **new Strict backtest** over the same dates with the same settings. Existing reports and saved replay candles stay unchanged. The next gap, if any, may only become visible after this repair.

Until the missing data is available, **Exploratory** mode can show closed results from other trades. Treat them as partial evidence. Switching modes does not recover a missing price.

## Import a CSV

Download the empty header in **Market data → CSV import**. [minute-format.csv](../examples/minute-format.csv) is an **invented, three-row formatting example**. Do not merge the sample into your real dataset. It contains a single minute and cannot train a model.

Use UTF-8, commas, a header row and decimal points. Omit thousands separators, currency signs and percent signs. Group rows by session date in ascending order. A contract and minute can appear only once within a file. You can import index candles and option candles separately. Older CSV files with an extra `margin` column and `FUT` rows are accepted. The importer skips those rows, reports the count and rejects a file with no usable instrument types.

```csv
timestamp,kind,expiry,strike,series,lot_size,tick_size,open,high,low,close,volume,open_interest,session_close,security_id
```

| Field | Required content |
|---|---|
| `timestamp` | Start of a one-minute candle, for example `2026-04-02 09:15` or `2026-04-02T09:15:00+05:30`. Convert UTC and end-labelled bars before import. |
| `kind` | `INDEX` for NIFTY 50, `CE` for a call, `PE` for a put. |
| `expiry` | Actual exchange expiry date in `YYYY-MM-DD` on every option. Leave blank on index rows. Include holiday shifts. |
| `strike` | Positive integer strike in rupees for CE and PE. Leave blank for INDEX. |
| `series` | `W` for weekly, `M` for monthly. Leave blank for INDEX. |
| `lot_size` | Positive integer units per lot of this exact contract on that date. Different expiries can have different lots. |
| `tick_size` | Positive tick in rupees per unit, for example `0.05`. The Dhan and NSE master ticks in paise are converted by the connectors. CSV ticks must already be rupees. |
| `open,high,low,close` | Positive price per unit. The high and low must contain the open and close. |
| `volume` | Nonnegative traded **units in that minute**. Convert cumulative totals or lots to minute units first. The header is required. Use zero or blank for INDEX. Zero-volume option bars cannot fill orders. |
| `open_interest` | Optional open interest at the end of the minute in units. Leave unknown values empty. |
| `session_close` | Optional `HH:MM` in IST, exclusive. For a 15:30 session the last regular candle begins at 15:29. Supply the earlier close on shortened sessions. Omission allows storage from 09:15 to 15:44. |
| `security_id` | Optional provider reference. Identity for backtesting is the NIFTY instrument type, expiry and strike. |
| `underlying` | Optional extra column. Only `NIFTY` or `NIFTY 50` is accepted. Files without this field are assumed to be NIFTY 50. |

Supply all relevant near expiries and strikes throughout the session. The nearest listed expiry in the supplied catalog is used. Omitting a complete front expiry can change the apparent front. A missing strike is never filled from a different contract. The near NIFTY grid defaults to 50 points and accepts finer listed spacing. Missing one strike can prevent some comparisons. For extra protection, populate catalog metadata using the sync first.

### Validation and replacement

- The earliest CSV date is 1 April 2024, the start of the implemented fee schedule. Backtests end on completed prior days. Regular-session signals start from 09:15. Evening and special-start sessions require separate treatment.
- Split uploads below 1 GiB each. Files are validated and staged before committing. A bad row rejects the file with its line number. Existing data remain in place on validation failure.
- Within a later import, matching bars are intentionally replaced. Other timestamps and contracts are retained. A Dhan sync fills blanks and respects existing imported prices. Metadata conflicts on lot, tick or series are rejected.
- Importing data does not revise saved results. Rerun the backtest so it can use newly added candles. Final evaluation data are frozen inside the saved run for repeatable replay.
- To recover an unpriced historical position, check the symbol, date, entry time and first unpriced minute in the warning. Older runs may only show entry time. Load every minute of that same expiry, strike and type until the exit. A fresh study can then evaluate the account again.
- Review provider licenses and keep paid market data private. The distributed package contains no licensed candles or credentials.

## Streaming

DhanHQ v2 WebSocket receives NIFTY index ticker updates and full option packets with market depth. The server requests at most 100 instruments per subscription message. Its session opens during regular weekdays before the configured cutoff. Exchange holidays and exceptional schedules require user verification. Set an earlier cutoff for shortened days.

A mid-session start uses closed underlying bars for context. Option features need observed, completed minutes and a positive change in cumulative volume. No paper orders are backfilled. A reading older than five seconds is stale. Entry requires a fresh index and sufficient displayed quantity on both sides of the option order book. A stop or emergency exit requires a fresh quote with sufficient quantity on the exit side. Disconnects pause entries and trigger bounded reconnect attempts. Restore entries deliberately when quotes and the session are healthy.

Use the [Dhan market data documentation](https://docs.dhanhq.co/markdown/api/v2/live-market-feed.md) to verify current feed access. A machine that sleeps or loses connectivity cannot simulate fills while offline.
