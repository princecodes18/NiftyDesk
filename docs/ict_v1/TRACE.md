# One decision from candles to ledger

All timestamps, contracts, candles and quotes in this example are **invented**. They serve as test inputs only. Reproduce from the checkout root with `uv run --frozen python -m niftydesk.ict_v1 trace raid`. The source is [examples.py](../../niftydesk/ict_v1/examples.py). Use the [tests](../../tests/ict_v1/test_adapter.py) to check the arithmetic.

## Observe the reversal

The synthetic date is 2 April 2026. Each of the previous three completed sessions had a 24,015 high and a 23,985 low. Neither a unique daily high nor a unique daily low is confirmed. Only the shorter intraday hypothesis of E07.unclear can qualify. There is no confirmed 15m pivot yet. At 09:30 the first 15m period is complete. The fallback levels are the previous day's extremes.

| Candle start IST | O | H | L | C | Fact available at the next minute |
|---|---:|---:|---:|---:|---|
| 09:15–09:28 each | 24,009 | 24,011 | 24,008 | 24,010 | Repeated one-point bodies. |
| 09:29 | 24,010 | 24,012 | 24,004 | 24,011 | Low candidate only. |
| 09:30 | 24,011 | 24,013 | 24,009 | 24,012 | At 09:31 the middle low of 24,004 has both neighbours. |
| 09:31 | 24,012 | 24,017 | 24,011 | 24,016 | At 09:32 the previous high has been taken. Freeze the pivot, extreme, midpoint 24,001 and untouched target 23,985. |
| 09:32 | 24,016 | 24,016 | 24,002 | 24,003 | At 09:33 the close breaks the low. A 13-point falling body exceeds the preceding median of 1. Wait for C3. |
| 09:33 | 24,003 | 24,006 | 24,000 | 24,001 | At 09:34 the outer wicks delimit [24,006, 24,011]. This candle cannot also be the return. |
| 09:34 | 24,001 | 24,008 | 24,000 | 24,007 | At 09:35 a separate candle entered the gap. Both body ends held below the far edge. |
| 09:35 | 24,007 | 24,009 | 24,001 | 24,002 | Position now held. No high above 24,017. |
| 09:36 | 24,002 | 24,003 | 23,999 | 24,000 | The index target is still intact. |
| 09:37 | 24,000 | 24,001 | 23,984 | 23,986 | At 09:38 the index has traded through 23,985. Request an option exit. |

The transition reasons are `WARMED → LIQUIDITY_RAID → DISPLACED_THROUGH_PIVOT → WAIT_FOR_C3 → LINKED_GAP → GAP_RETURN`. The decision and earliest permissible open are both 09:35 IST. The independent underlying signal has direction −1. The state moves to cooldown. The account still manages its open risk.

## Execute separately in INR

The spot close of 24,007 selects the listed front 24,000 PE expiring 7 April, lot 65. The prior positive-volume close of INR 99 passes the initial size check. The **next option open** is INR 100 per unit. Applying a 0.05 tick against the buy gives 100.05. NiftyDesk calculates a stop of 80.00, planned risk of 1,366.62 and funding requirement of 6,563.37. One lot fits the remaining budgets. There is no predicted edge field value.

The lowest observed held premium was 99.00. The index trigger after three held minutes sells the same contract at the 09:38 option open of 105 less 0.05. The journal has a long PE from 100.05 to 104.95, reason `Index target`. Gross equals (104.95 − 100.05) × 65 = **318.50**. Slippage of 6.50 is already included.

| Round trip cost | INR |
|---|---:|
| Brokerage | 40.00 |
| Exchange and IPFT | 4.73 |
| SEBI | 0.01 |
| GST | 8.05 |
| STT | 10.00 |
| Stamp | 0.00 |
| **Fees** | **62.79** |

Net is **255.71**. The synthetic account moves from 500,000.00 to 500,255.71. A missing quote or option open cannot be replaced by 23,985. The target is measured in underlying points.

## Replay a different price source

`uv run --frozen python -m niftydesk.ict_v1 trace raid --quotes` builds a fresh `Day` and sends generated observations through the checkout's `LiveTape.update`. No subscription, token, network client or production run is involved. A fake ticker sends only the new open ahead of the decision. The remaining synthetic high, low and close ticks follow it. Cumulative option volume increments by 650 per minute. The quote example provides depth 130 on both sides at one second into each decision minute. The prior option close is 100.95. The fresh ask is 101.00, the later exit bid is 100.95, and the result after fees is **−65.96**. The bid/ask spread supplies execution friction with no added candle slippage. Identical index decisions need not generate identical P&L on different price tapes.

## Other event orders to try

Run the same command with the fixture name below. All four use deliberately similar option premiums to isolate trigger timing. These dates and numbers do not enter the comparison.

| Fixture | Observed sequence on invented index bars | Journal |
|---|---|---|
| `raid_ladder` | 10:00 raid above 24,015. At 10:10 the 5m pivot breaks, but the 5m triplet overlaps. The completed 4m triplet has a valid [24,008, 24,011] gap. A new minute returns into it. | Long PE at 10:11, sale at 10:13. |
| `pm_sweep` | 13:15 bullish pause. The 23,998 pivot low becomes known at 13:30. A later low of 23,996 qualifies at 13:31 despite the close still below the pivot. No break or gap test is needed. | Long CE at 13:31, sale at 13:33. |
| `open_reclaim` | 09:24 wick above 24,004 and completed [24,000, 24,001] gap. Ignore 09:25 overlap. At 09:26 price has undercut 23,994 to 23,992. At 09:27 a different bar returns into the original gap below midpoint 24,003.50. Its prior-session objective was 24,012. | Long CE at 09:27, sale at 09:29. |
