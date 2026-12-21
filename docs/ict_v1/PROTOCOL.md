# V1 preregistration and reproducibility

Recorded before inspecting any new strategy outcomes. The original repository smoke test was run first for compatibility. Its saved synthetic replay is not a blind market sample. V1's final simulation window is kept out of rule choice, fitting and tuning. No verified local market history was present at the time of this run. No external market download or credential is required.

## Frozen choices

* Source revision `2bf4c40da6df9b5889dc7787ada70e6c6a910cf3`. Python 3.12 with the repository lock. See [decision specifications](STRATEGIES.md) and [V1 manifest](../../niftydesk/ict_v1/v1.json).
* Canonical manifest SHA-256 `e5da539086fb50fb1a93f485a514bb010c5ca065f8ad9773723e13e22f76f0c2`. Hash sorted compact JSON with Python defaults and no NaNs. Run hashes also bind strategy, actual Settings and exit policy. A settings change is a separate run.
* The only ICT comparisons are `raid` (primary), `raid_ladder` (timeframe research variant), `pm_sweep` and `open_reclaim` (exploratory CE-only experiments). Run each twice for exits, native and common, and twice for adverse slippage, 1 and 2 ticks. No parameter sweep, best-of selection or tuning. The ladder is a single predetermined search within a move. Test fixtures demonstrate order and safety only.
* Compare separately to NiftyDesk momentum using the existing ATM-only breakout, ranked breakout with the original 19 features and estimator when trained, and cash earning zero. Double slippage for both trading references without refitting. Do not change ICT decisions based on scores. Every account starts with INR 500,000, trade risk 5,000, daily loss 10,000, stop 20%, maximum one lot, expiry included, cutoff 15:20, brokerage INR 20 per order, breakout score threshold zero, ranked strike steps one. Each evolves independently across the same test dates. Never pool equity curves.
* Use `demo.dates` and `demo.synthetic_day` at the starting revision, 2024-12-01 to 2026-11-30 inclusive. Simplified artificial weekdays, no holiday guarantee or exchange fills. 521 sessions starting 2024-12-02. Use `backtest.splits` without shuffling. Initial 260 dates through 2025-11-28 prepare the reference and prior history. Test from 2025-12-01, nine expanding monthly folds through 2026-08-31 (196 dates), then one frozen fit through August for 2026-09-01 to 2026-11-30 (65 dates). Report the 261 dates together and the last 65 separately using entering equity. Keep prior closed days for context without training ICT.
* For local copies use actual supplied dates and the same split function. Six sessions minimum for economic comparison. Sparse or short studies are exploratory, never promote a partial window to holdout. Report missing observations, supplied shortened closes, large date gaps and unavailable model folds. Reject duplicate sessions. Never optimize on, promise or extend the synthetic dates to real data.
* No real option score without user-verified fixed contracts. Index diagnostics are a distinct output. Do not impute an unpriced holding or replace it with a rolling contract. Incomplete books retain a separate settled subtotal and no complete performance claim.

## Outcomes and interpretation

Report all signals and their directions before contract filtering, setup rejections separately from execution rejections, fills, unresolved exposures, closed trades, CE and PE, gross after slippage, fees, embedded slippage, net INR, mean net per trade, win share (net > 0), profit factor (positive net divided by absolute negative net), maximum closed-equity drawdown from running peak, and calendar-month totals including zero-trade months. Profit factor with no loss and per-trade measures without trades are undefined. Fewer than 30 closed trades is flagged as a small sample, a reporting convention only. Cash has zero return and no per-trade ratios. Use chronological replay checks and labelled fixtures as evidence of mechanics. None of these generated outcomes establishes trading edge.

## Canonical native hashes

| Configuration | Digest with default settings |
|---|---|
| raid | `2397b5a201a3d918147df6d1d0f33cfe1bebfe408eb3a3162925e59109de2781` |
| raid_ladder | `db819e32cd180c85faf253ba2b0b6ce9580390e979b2418570fad393dc5c60d3` |
| pm_sweep | `dc425df61a686f08ef8ded4258af4b7612cf328e53740714ba9b55fa760a031c` |
| open_reclaim | `674b58fa6fd21aaa43b1871709553f15943a4cca0a95084b8ddb6d2d962750aa` |
