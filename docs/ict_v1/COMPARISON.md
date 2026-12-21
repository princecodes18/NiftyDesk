# What V1 did on synthetic data

**None of the three ICT setup families showed a positive full-period net result on the artificial tape.** The primary reversal lost INR 11,748.28 on 114 trades. Replacing its structural exit with the existing breakout exit reduced the full-period loss to INR 3,775.40. That change also reversed the sign in the final window. It is evidence that the exit matters in this simulation. It does not select a new default.

The artificial generator contains directional regimes, simplified volatility, synthetic premiums and a weekday calendar. The two existing breakout references were profitable in that generator. This is a software comparison. Real NIFTY option performance remains **unevaluated** because there was no authorized local file of verified fixed-contract market prices. Neither a generated win nor a generated loss estimates a real trading edge.

## Scope and coverage

The [preregistered study](PROTOCOL.md) used the existing date-seeded demo at the pinned commit. All 521 supplied sessions from 2024-12-02 to 2026-11-30 had complete regular index bars and both front option sides priced through the cutoff, with at least one continuous contract per side. No date gap exceeded 15 calendar days. All 261 test dates had the required prior context. No selected position was missing an exit price. There were **zero unresolved holdings and zero incomplete periods**. The synthetic schedule does not establish actual NSE holiday or historical chain coverage.

Each independent book started with INR 500,000. Max one lot, 20% premium stop, INR 5,000 per trade, 10,000 daily, one adverse tick each way, date-dependent charges, INR 20 brokerage per order. Expiry days included. Last possible decision 15:04 for a 15:20 cutoff. The reference uses the actual ranked fit or ATM branch. ICT never enters the 19-feature ranker. No curves were added together.

The first 260 dates seeded training. An initial test on 2024-12-02 through 2024-12-12 checked implementation parity entirely inside this seed interval. The frozen evaluations start on 2025-12-01. All ten reference fits exceeded 80 priced candidate rows. The last fit used history only through 2026-08-31. The final 65 dates were never used to pick thresholds or choose a strategy. Reruns check reproducibility of this one study.

| Training through | Earlier sessions | Training rows | Evaluation interval | Sessions |
| --- | ---: | ---: | ---: | ---: |
| 2025-11-28 | 260 | 26,532 | 2025-12-01 to 2025-12-31 | 23 |
| 2025-12-31 | 283 | 28,848 | 2026-01-01 to 2026-01-30 | 22 |
| 2026-01-30 | 305 | 31,023 | 2026-02-02 to 2026-02-27 | 20 |
| 2026-02-27 | 325 | 33,036 | 2026-03-02 to 2026-03-31 | 22 |
| 2026-03-31 | 347 | 35,361 | 2026-04-01 to 2026-04-30 | 22 |
| 2026-04-30 | 369 | 37,665 | 2026-05-01 to 2026-05-29 | 21 |
| 2026-05-29 | 390 | 39,801 | 2026-06-01 to 2026-06-30 | 22 |
| 2026-06-30 | 412 | 42,120 | 2026-07-01 to 2026-07-31 | 23 |
| 2026-07-31 | 435 | 44,517 | 2026-08-03 to 2026-08-31 | 21 |
| 2026-08-31 | 456 | 46,707 | 2026-09-01 to 2026-11-30 | 65 |

## Native exits and references

All amounts are INR except counts, percentages and profit factor (PF). Slippage is already in gross. Fees include both sides. Mean is net expectancy per closed trade. Win percentage counts positive net results. PF divides total wins by absolute losses. Drawdown (DD) starts at opening equity and measures the largest decline from a running closed-trade peak. No intratrade mark is implied. All fills closed. A dash means undefined. Fewer than 30 trades is a **small sample**. That applies to the ladder, afternoon and opening rows in both tables. A zero-trade book has no estimate of entry quality.

### Entire evaluation · 261 sessions

| Account | Signals | Fills | CE/PE | Gross | Fees | Slip | Net | Mean | Win % | PF | DD INR | DD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| raid | 114 | 114 | 60/54 | −4,617.25 | 7,131.03 | 748.00 | −11,748.28 | −103.06 | 28.90 | 0.81 | 16,488.94 | 3.27 |
| raid_ladder | 9 | 9 | 4/5 | −4,233.25 | 558.70 | 60.50 | −4,791.95 | −532.44 | 22.20 | 0.33 | 6,012.41 | 1.20 |
| pm_sweep | 23 | 23 | 23/0 | −1,094.75 | 1,491.53 | 151.50 | −2,586.28 | −112.45 | 26.10 | 0.42 | 3,072.81 | 0.61 |
| open_reclaim | 0 | 0 | 0/0 | 0.00 | 0.00 | 0.00 | 0.00 | — | — | — | 0.00 | 0.00 |
| momentum | 9,001 | 2467 | 1220/1247 | 262,080.00 | 153,267.72 | 16,244.50 | 108,812.28 | 44.11 | 32.70 | 1.10 | 51,841.03 | 8.62 |
| ranked | 9,001 | 1797 | 851/946 | 246,073.75 | 112,234.04 | 11,827.50 | 133,839.71 | 74.48 | 34.70 | 1.16 | 31,211.92 | 5.41 |
| cash | 0 | 0 | 0/0 | 0.00 | 0.00 | 0.00 | 0.00 | — | — | — | 0.00 | 0.00 |

### Frozen holdout · 65 sessions, September to November 2026

The holdout is part of the 261 sessions above. Each book carries in its own prior equity.

| Account | Signals | Fills | CE/PE | Gross | Fees | Slip | Net | Mean | Win % | PF | DD INR | DD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| raid | 31 | 31 | 20/11 | −6,701.50 | 1,891.51 | 201.50 | −8,593.01 | −277.19 | 22.60 | 0.54 | 9,493.00 | 1.91 |
| raid_ladder | 2 | 2 | 1/1 | 572.00 | 130.22 | 13.00 | 441.78 | 220.89 | 50.00 | 1.57 | 778.68 | 0.16 |
| pm_sweep | 7 | 7 | 7/0 | 312.00 | 473.23 | 45.50 | −161.23 | −23.03 | 28.60 | 0.86 | 647.76 | 0.13 |
| open_reclaim | 0 | 0 | 0/0 | 0.00 | 0.00 | 0.00 | 0.00 | — | — | — | 0.00 | 0.00 |
| momentum | 2,276 | 624 | 297/327 | 49,656.75 | 39,845.76 | 4,056.00 | 9,810.99 | 15.72 | 32.70 | 1.03 | 34,405.86 | 5.74 |
| ranked | 2,276 | 429 | 203/226 | 49,292.75 | 27,471.48 | 2,788.50 | 21,821.27 | 50.87 | 35.40 | 1.11 | 24,040.21 | 3.89 |
| cash | 0 | 0 | 0/0 | 0.00 | 0.00 | 0.00 | 0.00 | — | — | — | 0.00 | 0.00 |

## Why trades did or did not occur

* **Raid.** 719 initial raids armed a pivot watch. 308 reached an energetic break and 227 found a qualifying gap. 114 later returns signalled. Of those 114 gaps, 19 completed before the shift, 52 at it and 43 afterward. All were armed no earlier than both confirmations. Half of the entries had a nonzero prior daily proxy. The other 57 used the conditional shorter draw in E07. The native exit split was 62 index invalidations, 31 index targets, 18 premium stops and 3 time exits.
* **Ladder.** Of 634 initial watches, 25 reached a break, 23 armed and 9 fired. Selected 5m, 4m, 3m, 2m and 1m gaps respectively accounted for 2, 2, 3, 1 and 1 entries. Two holdout trades cannot establish stability.
* **Afternoon.** Of 74 sessions with the bullish proxy, 31 passed the advancing-pause rule and confirmed a first low. Eight never undercut before the entry freeze. All 23 fills were CE. Twenty-one trips through the protection level and two target exits explain the sensitivity to the local premise.
* **Opening.** 187 sessions lacked the bullish proxy. Another 53 ended the opening window without qualification and 3 lacked a usable overhead gap. Of 18 armed cases, 9 reached the objective first, 6 timed out before a sweep and 1 lost the premium objective condition. The remaining 2 undercut the low then broke protection before reclaim. The [positive fixture](../../tests/ict_v1/test_other.py) proves the state is reachable. It contributes **no** trades to this study.

### Pre-signal rejections

Each cell counts terminal setup rejections across all test sessions / the holdout subset. More than one raid can be attempted per date. A dash means zero occurrences. Wicks that only cause a wait and repeated updates of a raid extreme do not count as separate failures.

| Reason | raid | raid_ladder | pm_sweep | open_reclaim |
| --- | ---: | ---: | ---: | ---: |
| `AMBIGUOUS_RAID_SHIFT` | 71 / 21 | 10 / 2 | — | — |
| `BIAS_CONFLICT` | 356 / 94 | 330 / 87 | — | — |
| `ENTRY_CUTOFF` | 74 / 16 | 76 / 15 | 8 / 2 | — |
| `EXTREME_BREACH` | 2 / 0 | — | — | 2 / 0 |
| `GAP_BODY_FAILURE` | 40 / 8 | 1 / 0 | — | — |
| `NO_ADVANCING_PAUSE` | — | — | 43 / 10 | — |
| `NO_BULLISH_BIAS` | — | — | 187 / 46 | 187 / 46 |
| `NO_LINKED_GAP` | 76 / 17 | 1 / 0 | — | — |
| `NO_ORIGIN` | 34 / 12 | 32 / 12 | — | — |
| `NO_OVERHEAD_GAP` | — | — | — | 3 / 3 |
| `NO_PIVOT` | — | 11 / 3 | — | — |
| `NO_RETURN` | 15 / 3 | 3 / 0 | — | — |
| `NO_SHIFT` | 192 / 48 | 415 / 115 | — | — |
| `NO_SWEEP` | — | — | — | 6 / 0 |
| `OPEN_WINDOW_END` | — | — | — | 53 / 13 |
| `TARGET_FIRST` | 77 / 19 | 116 / 24 | — | 9 / 3 |
| `TARGET_NOT_PREMIUM` | — | — | — | 1 / 0 |
| `WEAK_SHIFT` | 65 / 20 | 6 / 2 | — | — |

### Execution rejections

Every issued ICT signal in this particular simulation filled. The separate fault fixtures check unpriced contracts, daily locks, occupancy, stale quotes and unresolved exits. Reference rejections below show full-period / holdout counts. The busy column includes the exit minute. Cash issues no orders.

| Reference | Busy | Budget | Forecast at or below minimum |
|---|---:|---:|---:|
| ATM momentum | 6,433 / 1,643 | 101 / 9 | 0 / 0 |
| ATM momentum, double slip | 6,434 / 1,645 | 98 / 6 | 0 / 0 |
| Ranked | 4,770 / 1,153 | 0 / 0 | 2,434 / 694 |
| Ranked, double slip | 4,769 / 1,153 | 0 / 0 | 2,434 / 694 |

## Exit and cost sensitivity · every variant tried

The four ICT configurations comprise **three families and one research variant**. A `.common` suffix replaces the structural target and invalidation by an opposite subsequent completed 15m bar, preserving premium risk, entry gates and time exits. At base costs, ICT entry dates, times, contracts, quantities and premium prices matched exactly across the paired exits. For the primary this made a difference of INR 7,972.88 in full-period net. With the common exit, its INR 3,372.00 gross still fell short of INR 7,147.40 in charges.

A `.2x` suffix repeats selection and sizing at two ticks per side. Forecasts are held fixed. Stops, affordability and later availability can change, so this is more than subtracting another tick from the existing ledger. For example, ATM momentum changed from 2,467 to 2,469 fills. Monthly signs include no-trade months as flat. All ICT configurations except the two primary exit choices and their stresses have fewer than 30 fills.

| Account | Fills | First 196 | Final 65 | All 261 | Mean | DD % | Up/down/flat months |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| raid | 114 | −3,155.27 | −8,593.01 | −11,748.28 | −103.06 | 3.27 | 4/8/0 |
| raid.2x | 114 | −3,677.52 | −8,771.78 | −12,449.30 | −109.20 | 3.34 | 3/9/0 |
| raid.common | 114 | −6,467.86 | 2,692.46 | −3,775.40 | −33.12 | 3.32 | 4/8/0 |
| raid.common.2x | 114 | −6,983.61 | 2,513.70 | −4,469.91 | −39.21 | 3.39 | 4/8/0 |
| raid_ladder | 9 | −5,233.73 | 441.78 | −4,791.95 | −532.44 | 1.20 | 2/5/5 |
| raid_ladder.2x | 9 | −5,274.24 | 432.03 | −4,842.21 | −538.02 | 1.21 | 2/5/5 |
| raid_ladder.common | 9 | −3,609.16 | 2,348.97 | −1,260.19 | −140.02 | 0.75 | 2/5/5 |
| raid_ladder.common.2x | 9 | −3,653.42 | 2,335.97 | −1,317.45 | −146.38 | 0.76 | 2/5/5 |
| pm_sweep | 23 | −2,425.05 | −161.23 | −2,586.28 | −112.45 | 0.61 | 4/8/0 |
| pm_sweep.2x | 23 | −2,531.05 | −206.73 | −2,737.78 | −119.03 | 0.64 | 4/8/0 |
| pm_sweep.common | 23 | −2,026.25 | −1,422.99 | −3,449.24 | −149.97 | 1.42 | 4/8/0 |
| pm_sweep.common.2x | 23 | −2,128.50 | −1,465.24 | −3,593.74 | −156.25 | 1.44 | 4/8/0 |
| open_reclaim | 0 | 0.00 | 0.00 | 0.00 | — | 0.00 | 0/0/12 |
| open_reclaim.2x | 0 | 0.00 | 0.00 | 0.00 | — | 0.00 | 0/0/12 |
| open_reclaim.common | 0 | 0.00 | 0.00 | 0.00 | — | 0.00 | 0/0/12 |
| open_reclaim.common.2x | 0 | 0.00 | 0.00 | 0.00 | — | 0.00 | 0/0/12 |
| momentum | 2467 | 99,001.29 | 9,810.99 | 108,812.28 | 44.11 | 8.62 | 8/4/0 |
| momentum.2x | 2469 | 87,387.46 | 8,252.89 | 95,640.35 | 38.74 | 9.06 | 8/4/0 |
| ranked | 1797 | 112,018.44 | 21,821.27 | 133,839.71 | 74.48 | 5.41 | 9/3/0 |
| ranked.2x | 1798 | 103,978.51 | 19,286.15 | 123,264.66 | 68.56 | 5.73 | 9/3/0 |
| cash | 0 | 0.00 | 0.00 | 0.00 | — | 0.00 | 0/0/12 |

### Monthly net by native account

| Month | raid | raid_ladder | pm_sweep | open_reclaim | momentum | ranked |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025-12 | −2,474.41 | −2,059.59 | −645.68 | 0.00 | 24,232.64 | 22,007.74 |
| 2026-01 | −2,109.67 | 0.00 | −575.83 | 0.00 | 42,262.87 | 38,799.52 |
| 2026-02 | −3,290.33 | −2,668.10 | −153.58 | 0.00 | −2,210.56 | −6,651.57 |
| 2026-03 | 1,209.61 | 0.00 | −544.10 | 0.00 | 35,397.42 | 20,975.92 |
| 2026-04 | 2,634.33 | 0.00 | −694.28 | 0.00 | −23,519.63 | −18,468.03 |
| 2026-05 | 6,626.17 | 0.00 | 17.10 | 0.00 | 5,899.51 | 19,792.78 |
| 2026-06 | −860.65 | −536.26 | 345.35 | 0.00 | 27,690.65 | 29,801.45 |
| 2026-07 | 24.13 | 1,180.93 | −272.20 | 0.00 | −21,874.01 | −4,833.70 |
| 2026-08 | −4,914.45 | −1,150.71 | 98.17 | 0.00 | 11,122.40 | 10,594.33 |
| 2026-09 | −3,168.24 | −778.68 | −231.53 | 0.00 | −11,082.56 | 11,972.20 |
| 2026-10 | −679.86 | 1,220.46 | 135.73 | 0.00 | 17,125.77 | 5,550.13 |
| 2026-11 | −4,744.91 | 0.00 | −65.43 | 0.00 | 3,767.78 | 4,298.94 |

Cash remained unchanged every month. Additional measures for every stress and exit combination, including monthly counts, charges, directional split, per-trade economics and holdout opening balances, can be regenerated locally with the [guide](README.md). The input fingerprint for the synthetic date and generator identity is `559f78b8d30bb4ccfa1e1f50e1f3cb2210673f5e1b1f8dfacaea71c9c7c5d21f`. The rerunnable audit verifies 4,176 ICT account-session comparisons and checks 9,115 journal rows including repeat measurements of the same entries across variants. These counts measure verification work, not independent trading observations.
