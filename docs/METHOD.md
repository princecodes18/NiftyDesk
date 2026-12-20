# How to interpret the strategy

[Setup](../README.md) · [Data guide](DATA.md)

NiftyDesk tests a specific directional breakout hypothesis. The software evaluates signals and enforces paper limits. It does not establish that the strategy has a persistent trading edge. The bundled data come from a seeded stochastic process with weekday dates, index movements and theoretical option premiums. Weekday holidays, liquidity, expiry and price dynamics are simplified. **No authenticated broker history is included.**

## Signals and eligible contracts

All intervals are aligned to 09:15 India Standard Time. A timestamp is a minute's start. At the start of each new minute the decision uses the available data through the preceding completed minute.

1. Read the last completed 15-minute NIFTY 50 candle. An up candle permits buying a call (CE). A down candle permits buying a put (PE). A flat or incomplete context cannot trigger a new entry.
2. Take the high and low of the preceding completed 5-minute interval, strictly before the breakout candle. The latest 1-minute close must cross the appropriate boundary in the trend direction from the other side. Repeated closes beyond the boundary do not retrigger.
3. Select the nearest listed NIFTY option expiry. A monthly option serves as the front series in monthly expiry week. ATM is the closest listed strike to the index at the decision, with the lower strike winning a distance tie. By default compare one lower and one higher strike. For puts the higher strike is ITM. Turning off expiry-day entries skips that day entirely. No trade rolls to a later expiry.
4. Require a prior priced option bar with positive volume. The model scores each candidate before looking at the possible fill. Rank by predicted **net rupees per lot** above the minimum, then apply affordability and loss limits. Skip a signal if the chosen contract has no executable entry. A later candle cannot change which contract won the ranking.
5. A position keeps its exact type, strike, expiry and lot until exit. The main options account has one position at most. The separate ATM, ITM and OTM reports rerun selection within each category under independent limits. Category counts in the main account also reflect how often the model chose each category.

The default setup stops accepting entries 15 minutes before the scheduled exit. An opposite completed 15-minute candle exits at the next available decision open in historical mode. The protective stop can exit earlier. Otherwise a position can remain open up to the cutoff. No re-entry is allowed on the same minute as a close.

## Model and chronological evaluation

- One scikit-learn histogram gradient boosting regressor estimates net trading profit per lot for both calls and puts. It uses 55 boosting iterations, 12 leaves, depth 4, learning rate 0.065, minimum 28 examples per leaf and L2 regularization 8. There is no random validation split or early stopping.
- The 19 features cover direction, session time, 1/5/15-minute returns, session return, 5-minute range, realized volatility, breakout distance, trend size, days to expiry, monthly flag, moneyness, premium relative to the index, volume, open interest, option price change, price range and time value. Missing open interest remains missing.
- The target is one lot's realized INR under the configured stop, exit, slippage and estimated fees. Training includes eligible, fully priced candidate paths. It can include simultaneous candidates and overlapping horizons. These are correlated observations. Only the sequential ledger enforces position occupancy. The model needs at least 80 priced examples across calls and puts. This threshold alone cannot establish robustness.
- For two years of regularly populated data, the first 12 months seed training. The next nine monthly windows use expanding history. A single frozen final model evaluates the last three months. The dashboard lists exact dates and training counts for each fold. The account balance continues across windows. A position is intraday, so no outcome crosses a train/test day boundary.
- Date boundaries allow several days for non-trading days. The full design requires approximately 24 months, at least 180 dates in the initial year, at least 45 in the final window and no gap exceeding 15 calendar days. These thresholds check the date range. Compare it with the exchange calendar for completeness. Missing individual contracts can still distort results.
- Samples of at least six dates that do not meet those criteria use the first half, at least four sessions, for initial training, then evaluate later monthly groups without a holdout. With fewer than 80 examples the model skips the window.
- Once a report is evaluated, the separate forward fit may use all completed dates in a market run for later paper sessions. It cannot change stored backtest results. Replay refits from the saved training matrix strictly before the final evaluation window. With the saved balance it should reconcile the report. A fresh balance and new risk parameters can change the fills while keeping the original predictive model. Rerun research after changing the exit policy.
- Momentum trades the same breakouts without the positive-forecast filter and buys the corresponding ATM call or put. Cash holds its starting value. A stress test doubles slippage with model scores held fixed. It reruns affordability and exits. Zero configured slippage makes the stress setting identical.

The first inspection of a frozen evaluation is more informative than repeatedly optimizing on it. Test a new untouched period after changing the strategy. Missing data can bias which examples reach training. Review loss size, drawdowns and trade counts, including the baseline and the stressed case, before interpreting aggregate returns.

## Simulated execution

**Historical execution.** Enter at the next one-minute open when a positive-volume candle exists. A missing executable open rejects that entry in both modes. Rank strikes before looking at the fill or any later candle. A failed fill never causes a switch to another strike. Round against the trader to the contract tick, then add adverse slippage. Check the low of each held minute against the premium stop. If the next open has gapped past it, use that worse price. A missing index minute forces an exit decision on the next minute.

**Missing prices after entry.** Check every required option candle through the scheduled exit. A missing candle or zero volume leaves the exit unverified. A later quote cannot prove the stop was never hit. Record the actual simulated entry, planned risk, contract and first unpriced minute without assigning an exit.

- **Strict** is the default. Suspend the affected simulation for the remainder of the study. Its journal retains closed trades and the chart ends at the last complete session. A suspension before the holdout leaves it unevaluated.
- **Exploratory** excludes only the unpriced trade from the figures. Skip the remainder of that session. Keep earlier closed trades and their charges. The next session starts from the last closed balance with a fresh daily limit. The excluded trade has no assumed return or fees. Unknown exits for other reasons still suspend the simulation.
- Each model, benchmark and standalone strike test applies the policy independently. The Price gaps CSV has one row per affected simulation and entry. A holdout entry appears only once. The holdout summary counts only gaps in that window, though earlier exclusions can affect its starting balance. The same historical features, fully priced targets and evaluation dates are used in both modes.
- **Session replay** uses the saved mode with the original balance and settings. A fresh account uses Strict mode. Neither choice changes how the streaming paper feed handles an outstanding exit.

To select the mode via the local API, use a top-level `mode` field of `"strict"` or `"exploratory"` in `POST /api/research`. Omitting it selects Strict. `GET /api/gaps.csv` exports the selected report's unresolved and excluded entries. An optional `run_id` query parameter checks that the intended report is still selected. `GET /api/trades.csv` exports closed trades, with the backtest mode recorded for backtests and replays.

**Streaming.** Use a fresh ask to buy or a fresh bid to sell. The opposite quote marks the open position. Displayed quantity limits whole lots. Reject an entry when the spread itself crosses the stop. There is no extra historical candle slippage on top of streamed bid and ask. Stale, crossed and insufficient quotes cannot fill. A delayed signal is skipped after the first five seconds of the decision minute. A fresh exit quote after an interruption may produce a large loss. A pending fill without liquidity by the end of the paper session remains incomplete. The app stops waiting for quotes at 15:25 IST.

**Limits.** Size down to whole lots. Planned stop loss includes both legs' estimated costs. Available risk is the smaller of the trade limit and the remaining daily loss allowance. Realized gains do not expand the configured trade cap. Cash must cover the full premium plus estimated round-trip costs at the stop. Reaching the daily loss threshold locks both calls and puts for the day. A clock pause in replay freezes the entire simulated market. Use **Pause entries** to leave exits running.

**Limits of the model.** OHLC does not reconstruct the order book, intraminute sequence or actual available size at the open. The simulator does not model partial fills, order queue, latency, impact, broker liquidation, exercise, assignment, actual taxes on income or exchange exceptions. Exit prices and loss caps cannot be guaranteed in a real market.

## Cost estimates

The simulator applies the rates below to option premium turnover in rupees. STT applies to the sell side. Exchange and IPFT charges apply on both legs. Check the assumptions in `niftydesk/execution.py` against broker contract notes and current rules.

| Period | Sell STT | Exchange + IPFT, each side |
|---|---:|---:|
| 1 Apr – 30 Sep 2024 | 0.0625% | 0.05000% |
| 1 Oct 2024 – 31 Mar 2026 | 0.1000% | 0.03553% |
| From 1 Apr 2026 | 0.1500% | 0.03553% |

The default executed-order brokerage is ₹20 per side. SEBI turnover is 0.0001% on both legs. GST is 18% of brokerage, exchange plus IPFT and SEBI charges. Buy-side stamp duty is 0.003% of premium turnover. STT and stamp duty round to whole rupees and the other line items to paise per simulated round trip. Actual aggregation and rounding on broker contract notes can differ. The last row remains in effect until the code is updated.

## Performance numbers

| Measure | Meaning |
|---|---|
| Gross P&L | Premium change times units using simulated fills, already including any slippage. |
| Net P&L | Gross less the listed charges. Do not deduct the slippage display again. |
| Profit factor | Sum of positive net outcomes divided by the absolute sum of negative net outcomes. Undefined with no losses. |
| Win rate | Fraction of closed trades with positive net P&L. |
| Expectancy | Average realized net P&L per trade. |
| Maximum drawdown | Largest percentage decline from an earlier peak of closed-trade equity, including the opening balance. Intratrade losses can be larger. |
| Sharpe ratio | Mean daily net return divided by sample standard deviation, annualized by the square root of 252 with zero risk-free rate. Includes zero-trade days. Suppressed for a period with any unresolved or excluded trades. |
| Holdout | Final frozen evaluation only. This row uses the account balance at that window's start. |

Undefined ratios use a dash. Excluding an unpriced trade can hide a loss or a gain, change later position sizes and bias drawdown. Repair gaps and rerun Strict before relying on performance. Standalone option filters summarize closed trades in the chosen subset and are not additional funded accounts.
