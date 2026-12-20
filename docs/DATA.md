# Market data guide

[Back to setup](../README.md)

The engine works in exchange-local time, **Asia/Kolkata**. It needs one-minute NIFTY 50 underlying candles and transaction prices for the actual derivatives. Daily closing prices, a continuous back-adjusted future or a rolling ATM premium alone cannot reproduce a trade.

## Dhan workflow

1. Use the private `--dhan` prompt on your computer. **Verify access** reads only the profile status. A valid token alone does not establish access to historical data or a live feed.
2. In **Market data → Dhan API**, select completed sessions since 8 July 2024. Start with two or three known trading days, including an expiry. The data API requires an active subscription. The sync checks the profile and obtains NIFTY 50 index minutes using NSE index ID 13.
3. The NSE F&O UDiFF daily report (bhavcopy) identifies the contracts that actually existed on each trading date. The worker reads the actual expiry, type, strike, ID, lot and daily high/low. This prevents the post-close master from silently dropping expiring contracts. Daily prices only check candidate candles for obvious mismatches. They never become intraday fills or model features. The app caches front contracts under `data/reference/`.
4. The first eligible monthly future is requested by that date's instrument ID. Dhan's intraday endpoint documents **active instruments**, so requests for expired futures may be empty, rejected or belong to an ID that was reassigned. A price-range check can reject obvious mismatches, but cannot prove an exact match. Verify samples against your licensed source and import true expired futures where needed.
5. For expired options the worker requests one day, type and relative strike at a time. It rebuilds fixed contracts from each returned row's actual strike. For active options it requests individual contracts near that session's observed index range. The observed range only determines what to download. Selection inside the simulator uses information available at the decision.
6. The download depth is separate from the strategy's strike count. For example, ±3 requests ATM and three strikes on each side for each type. That is 14 rolling option calls per expired session before other requests. A held strike can move outside this range. Try wider coverage or a CSV when contracts have gaps. Provider entitlements, limits and retention can vary.
7. The local worker serializes Dhan REST data requests and waits at least 230 ms between them. A long sync can take hours. It saves each session independently. On a network, token or rate-limit failure, restart as needed and use the same dates, product selection and depth with **Skip sessions already synced** enabled. Index blocks are fetched again. Previously successful derivative downloads are skipped. Sessions with warnings are retried.
8. **Local data** counts distinct priced minutes for the front future and nearest option expiry through the default cutoff. **Backtest → Session coverage** uses the report cutoff. A standard 09:15 through 15:20 window has 366 minute starts including the exit bar. Only positive-volume derivative minutes count. A complete chain can still have gaps in a held strike. Check for missing dates against the exchange calendar.

## Recover index-only sessions

An index count of 366 with zero FUT, Calls and Puts and an NSE reference error means that the index request worked. The exchange lookup then failed, so the program skipped the Dhan derivatives requests. A successful Dhan profile check does not test access to the NSE archive.

1. Preserve your existing `data/` directory. If updating an extracted copy, stop the old server first. Keep the same data directory or point `NIFTYDESK_HOME` to it before starting the updated app. Use the private `--dhan` prompt when you are ready to request prices.
2. Open **Market data → Local data → Retry missing derivatives**. The form fills the first and last affected dates. Set both dates to the last affected trading day for a short test.
3. Click **Check NSE files**. This uses the **Through** date. It reports either a validated local cache, a successful NSE download, or the affected file and error. It requires no Dhan token. The server tries official NSE archive hosts for unavailable or malformed files. HTTP 401, 403 or 429 stops further NSE downloads for that job. A cached date can still be processed.
4. If the download fails, choose **Import reference pack**. Select a trusted current NiftyDesk reference ZIP or the original single-day NSE F&O bhavcopy ZIP for a date in the verified tick schedule below. Keep it zipped. For example, use the [13 October 2026 NSE report](https://nsearchives.nseindia.in/content/fo/BhavCopy_NSE_FO_0_0_0_20261013_F_0000.csv.zip). The expected result on that date is a 27 October future and 216 options expiring on 13 October.
5. Use **Test Dhan candles** after starting with `--dhan`. This is a read-only sample of the **Through** date. It contacts Dhan directly and saves nothing. The counts use the same 15:20 cutoff as Local data. A successful sample establishes that Dhan returned rows. A sync also checks their prices against the exact contract's daily range.
6. Choose **Futures** and **Options**, then **Sync missing derivatives**. This retry uses saved index candles and fetches missing product groups. It preserves existing prices. Open **Local data** to check the result. Repeat on the remaining dates. If a derivative request fails, its Dhan status or missing coverage will be shown separately. Use a full sync to extend dates, improve index coverage or widen the download range.
7. **Run a new backtest** on at least six local market sessions. Saved reports keep their original inputs. Each model needs at least 80 complete, priced training examples in its own book. This is a count of usable setups, not minutes or days. A shorter run may train both models while remaining exploratory. About two years of regular data is needed for the separate holdout.

### Interpreting a Dhan test

| Result | What to check |
|---|---|
| Index has prices, futures skipped | The app needs an NSE reference for the futures ID. Check NSE files or import one. With no reference the sample can still request rolling weekly ATM calls and puts using index ID 13. Their expiry remains unverified. |
| Zero minutes | No usable candles arrived for the date and instrument. Check holidays, the selected expiry and positive volume. Dhan's [intraday API](https://docs.dhanhq.co/markdown/api/v2/historical-data/get-intraday-historical.md) documents active instruments. Verify expired futures independently. |
| Error | Read the feed message. For authentication or subscription errors, check the local token and Data API access. Resume later if rate limited. |
| Partial coverage | Check individual strikes. The [expired options feed](https://docs.dhanhq.co/markdown/api/v2/expired-options-data/get-expired-options-data.md) follows relative strikes. Widen the download range or import the actual fixed contracts. |

The test requests one ATM series per side for expired options. For active options it chooses one listed strike near the first index price. Even a complete response cannot prove that a recycled ID represents the original future. A reference pack contains metadata and validation ranges only. If expired futures remain unavailable, request a sample of a licensed provider's one-minute history for an actual expiry. Compare timestamps, OHLC, volume, lot and expiry before converting to the CSV format below.

### Contract files and upgrades

Version 2 uses the daily report as the contract list, including expiry day. Old packs can omit expiring instruments, so the app ignores old cache files and rejects unversioned imports. Import a current pack to refresh the affected dates. If the app finds an earlier front expiry than a saved one, it retains the later candles and flags the nearer contract for repair. Run **Sync missing derivatives** and start a fresh backtest. A full sync also refreshes old downloads. Saved reports stay unchanged.

[NSE circular FAOP/67135](https://nsearchives.nseindia.in/content/circulars/FAOP67135.pdf) sets a uniform ₹0.05 index option tick and monthly price bands for futures starting 15 April 2025. The verified NIFTY futures intervals are ₹0.05 from 8 July 2024 to 14 April 2025 and ₹0.10 from 15 April 2025 through December 2026. For later dates the online lookup uses the previous month's closing index level when the last calendar day has a verified regular weekday report. Otherwise it checks surviving NIFTY futures in the dated master. All monthly expiries share the tick. A prior band is never carried forward by assumption.

To build a private pack, put the original UDiFF ZIP files from [NSE derivatives reports](https://www.nseindia.com/all-reports-derivatives) into one folder. Keep the names intact, for example `BhavCopy_NSE_FO_0_0_0_20260402_F_0000.csv.zip`. A matching `NSE_FO_contract_02042026.csv.gz` is optional for the verified schedule. Include the matching master outside that schedule for an offline build. Run `uv run --frozen --no-dev python -m scripts.reference_pack path/to/downloads` from the project root. Import `artifacts/nse-references.zip` in the app. Keep the files private.

An index warning for a single session is a separate data check. Compare the named date with the exchange schedule. For example, on [8 November 2026](https://nsearchives.nseindia.in/content/circulars/FAOP76940.pdf) continuous trading started at 14:20 IST. A compliant file for that day will have no 09:15 open. The regular-session strategy skips such days. Never fill missing minutes with invented prices.

## Import a CSV

Download the empty header in **Market data → CSV import**. [minute-format.csv](../examples/minute-format.csv) is an **invented, four-row formatting example**. Do not merge the sample into your real dataset. It contains a single minute and cannot train a model.

Use UTF-8, commas, a header row and decimal points. Omit thousands separators, currency signs and percent signs. Group rows by session date in ascending order. A contract and minute can appear only once within a file. A file can contain a single product to complete earlier imports.

```csv
timestamp,kind,expiry,strike,series,lot_size,tick_size,open,high,low,close,volume,open_interest,margin,session_close,security_id
```

| Field | Required content |
|---|---|
| `timestamp` | Start of a one-minute candle, for example `2026-04-02 09:15` or `2026-04-02T09:15:00+05:30`. Convert UTC and end-labelled bars before import. |
| `kind` | `INDEX` for NIFTY 50, `FUT` for the actual future, `CE` for a call, `PE` for a put. |
| `expiry` | Actual exchange expiry date in `YYYY-MM-DD` on every derivative. Leave blank on index rows. Include holiday shifts. |
| `strike` | Positive integer strike in rupees for CE and PE. Leave blank for INDEX and FUT. |
| `series` | `W` for weekly, `M` for monthly. Futures must be monthly. Leave blank for INDEX. |
| `lot_size` | Positive integer units per lot of this exact contract on that date. Different expiries can have different lots. |
| `tick_size` | Positive tick in rupees per unit, for example `0.05`. The Dhan and NSE master ticks in paise are converted by the connectors. CSV ticks must already be rupees. |
| `open,high,low,close` | Positive price per unit. The high and low must contain the open and close. |
| `volume` | Nonnegative traded **units in that minute**, not cumulative session volume or a lot count. The header is required. Use zero or blank for INDEX. Zero-volume derivative bars cannot fill orders. |
| `open_interest` | Optional open interest at the end of the minute in units. Leave unknown values empty. |
| `margin` | Optional INR margin for **one lot** of this future on this date. Keep it constant within the session. Blank or zero uses the configured notional estimate. |
| `session_close` | Optional `HH:MM` in IST, exclusive. For a 15:30 session the last regular candle begins at 15:29. Supply the earlier close on shortened sessions. Omission allows storage from 09:15 to 15:44. |
| `security_id` | Optional provider reference. Identity for backtesting is the NIFTY instrument type, expiry and strike. |
| `underlying` | Optional extra column. Only `NIFTY` or `NIFTY 50` is accepted. Files without this field are assumed to be NIFTY 50. |

Supply all relevant near expiries and strikes throughout the session. The nearest listed expiry in the supplied catalog is used. Omitting a complete front expiry can change the apparent front. A missing strike is never filled from a different contract. The near NIFTY grid defaults to 50 points and accepts finer listed spacing. Missing one strike can prevent some comparisons. For extra protection, populate catalog metadata using the sync first.

### Validation and replacement

- The earliest CSV date is 1 April 2024, the start of the implemented fee schedule. Backtests end on completed prior days. Regular-session signals start from 09:15. Evening and special-start sessions require separate treatment.
- Split uploads below 1 GiB each. Files are validated and staged before committing. A bad row rejects the file with its line number. Existing data remain in place on validation failure.
- Within a later import, matching bars are intentionally replaced. Other timestamps and contracts are retained. A Dhan sync fills blanks and respects existing imported prices. Metadata conflicts on lot, tick or series are rejected.
- Importing data does not revise saved results. Rerun the backtest so it can use newly added candles. Final evaluation data are frozen inside the saved run for repeatable replay.
- To recover an unpriced historical position, check its symbol, date and entry time in the warning. Load every minute of that same expiry, strike and type until the exit. A fresh study can then evaluate the account again.
- Review provider licenses and keep paid market data private. The distributed package contains no licensed candles or credentials.

## Streaming

DhanHQ v2 WebSocket receives NIFTY index ticker updates and full derivative packets with market depth. The server requests at most 100 instruments per subscription message. Its session opens during regular weekdays before the configured cutoff. Exchange holidays and exceptional schedules require user verification. Set an earlier cutoff for shortened days.

A mid-session start uses closed underlying bars for context. Derivative features need observed, completed minutes and a positive change in cumulative volume. No paper orders are backfilled. A reading older than five seconds is stale. Entry requires a fresh index and sufficient displayed quantity on both sides of the derivative book. A stop or emergency exit requires a fresh quote with sufficient quantity on the exit side. Disconnects pause entries and trigger bounded reconnect attempts. Restore entries deliberately when quotes and the session are healthy.

Use the [Dhan market data documentation](https://docs.dhanhq.co/markdown/api/v2/live-market-feed.md) to verify current feed access. A machine that sleeps or loses connectivity cannot simulate fills while offline.
