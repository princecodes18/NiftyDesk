# V1 verification record

Verified on 20 December 2026 in an isolated checkout of NiftyDesk `2bf4c40da6df9b5889dc7787ada70e6c6a910cf3`. The [guide](README.md) includes the exact commands, temporary data directories and input requirements. All outputs of the runs stayed outside the source tree or in disposable test directories.

## Repository checks

| Check | Unmodified baseline | With the pack |
|---|---|---|
| `uv sync --frozen` | Passed | Passed with the existing lock |
| `uv run --frozen python -m pytest -q tests/ict_v1` | No ICT tests | 120 passed |
| `uv run --frozen python -m pytest -q` | 66 passed | 186 passed |
| `uv run --frozen python -m scripts.verify_replay` | 429 trades and balances across 65 dates | Same counts, all reconciled |
| `uv run --frozen ruff check niftydesk scripts tests` | Passed | Passed |
| `uv run --frozen ruff format --check niftydesk/ict_v1 tests/ict_v1` | No ICT paths | 28 Python files passed |

The full suites had one existing Starlette warning about the FastAPI test client and `httpx`. There were no failed checks. Both guide sequences ran on Linux, using a POSIX shell with CPython 3.12.14 and PowerShell 7.4.19 with CPython 3.13.5. Native Windows was not tested. The local-input commands for both shells ran on invented minute CSV and Parquet copies. The tests also cover withholding option evaluations for index-only and unverified data.

An isolated frontend rebuild with Node 24.22.3, npm 11.19.1, `npm ci` and `npm run build` produced the same files and bytes as the checked-in distribution. npm warned about the esbuild install script. No approval settings or lockfiles were changed. On the unmodified bundled UI, `uv run --frozen python -m scripts.smoke_ui` passed using the system Chromium 156 and a disposable profile. It covered all six views, five viewport widths, trade details, filtered export, risk settings in the temporary home, CSV import, replay controls, a backtest and reopening the included run. The server shut down after the test.

## Evidence and mechanics

* The [coverage table](COVERAGE.md) records the source review and limitations. The catalogue test verifies 231 source records and 27 design records, uniqueness, slide times, cross-references and named test functions. Tests cannot independently verify an instructor's intent.
* Synthetic OHLC examples cover E04 slides 07 and 28 as no-trades, 14–15 and 29–31 as valid returns, the E06 bullish case, pre-break and unrelated gaps, the E10 frame search, E05's direct undercut and E15's later low sweep. Fixtures are excluded from evaluation.
* Causality checks truncate or replace future observations, delete option prices from signal inputs, step one observation at a time and reconstruct mid-session. The generated quote path uses the checkout's `LiveTape`. A guard test makes broker and connection calls fail if invoked.
* Faults include an unavailable exact contract, zero volume, stale or thin quotes, clock errors, a premium gap through a stop, concurrent exit reasons, cash, whole lots, daily locks, duplicate bars, index gaps, incomplete history and missing held prices. Incomplete equity and returns are unknown. Repaired copies require a fresh replay.

## Reproduction checks

The [protocol](PROTOCOL.md), [strategy rules](STRATEGIES.md), catalogue, manifest, state machines, evaluation calendar and comparison choices match the pre-evaluation fingerprints. After the first full comparison, changes added the audit command, validated simulated event clocks before consuming a minute and made incomplete valuations explicit in both the account and exported report. The implementation changes were confined to `__main__.py`, `audit.py`, `adapter.py`, `replay.py` and `results.py`. There was no parameter or signal change. The original and repeated full comparisons matched byte for byte.

| File or result | Observed SHA-256 or count |
|---|---|
| Canonical rule manifest | `e5da539086fb50fb1a93f485a514bb010c5ca065f8ad9773723e13e22f76f0c2` |
| `run raid` default `study.json` | `64fe721711b0014ca1ef2f304f0853a35c1165e3e986c5273063b181db802516` |
| `compare --reconcile` default `study.json` | `78608f7e09d6fde43046d9336fe243a4213a52912fc4b290aea97fd105547ef2` |
| Unchanged `demo/report.json.gz` | `e22363b0b1fe3c164166a94e32d1d0237d22f59535283cee2e18b49fe3be1738` |
| Unchanged `demo/replay.npz` | `9b6c6acf3b2fc6b0020946ece755be005936c910e9b5fdde3fa3776cc7a5e581` |
| Comparison | 21 separate accounts across 261 test dates including 65 holdout dates |
| Historical versus incremental | 16 ICT accounts × 261 dates = 4,176 exact comparisons of events, decisions, trades, costs, rejections, exposure and balances |
| Independent audit | 9,115 journal rows across all comparisons, including repeated entries in different variants. All 1,797 ranked trades and the daily curve matched the bundled report. |

The hashes above describe the tested Linux environment. Other line endings, locale-specific contract labels or numerical libraries can affect file bytes. For the default full comparison use `audit` to check calculations against regenerated tapes. It recomputes recorded buy and sale paths, ATM selection where applicable, stop risk, fees, balance, drawdowns and period totals independently of the ICT account. It shares the project's tariff and tick-rounding functions. Negative tests change fill details and totals to confirm errors are caught. The separate `--reconcile` pass checks the signal engine and execution paths. The audit alone cannot establish the validity of the trading premise.

## Boundaries

The changed paths are solely `docs/ict_v1/`, `niftydesk/ict_v1/` and `tests/ict_v1/`. There is no change to the dashboard, production defaults, model, original tests, persistent app state or broker safeguards. No broker credentials, connected feeds, real orders or deployments were used. A model-free dashboard route and separate persistent account identities remain future work, as described in [compatibility](COMPATIBILITY.md).

The [comparison](COMPARISON.md) uses generated prices. No verified NIFTY 50 contract history was available. Real option performance, actual liquidity, queue position and real-world trading suitability are unevaluated. A new market study needs dated index bars plus verified fixed-strike, expiry, lot, tick, price and volume histories. Follow [the private rerun guide](README.md#private-market-rerun) and preserve V1 unchanged.
