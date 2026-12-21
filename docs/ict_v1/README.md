# NiftyDesk · ICT Strategy Pack V1

This is an opt-in offline Python package for the **NIFTY 50 index** and simulated **long calls and puts**. It leaves the application's default breakout, UI, Dhan gates, data store and saved runs untouched. There is no order endpoint, credential prompt or automatic registration. Version 1.0.0 targets the checkout at `2bf4c40da6df9b5889dc7787ada70e6c6a910cf3` with the existing `uv.lock`.

**Start with the [comparison](COMPARISON.md).** The primary reversal lost INR 11,748.28 across 114 trades on artificial prices. The two long-only experiments produced 23 and zero trades. Real NIFTY option performance remains unevaluated. A successful replay verifies software mechanics only.

| Command or file | Purpose |
|---|---|
| `run raid` | One native setup on the evaluation dates |
| `compare --reconcile` | All setups, both exits, cost stress, ranked breakout, ATM momentum and cash. Cross-check each ICT account against one-minute replay. |
| `trace raid` or `trace raid --quotes` | [One invented example](TRACE.md) with candle or simulated feed execution |
| `diagnose` | Index events only, all supplied dates, including warm-up |
| `inspect` | One dated journal from a local study |
| `audit` | Independently recompute the full default synthetic comparison and compare the ranked journal to the original bundled demo |
| [Coverage](COVERAGE.md) · [JSON catalogue](catalogue.json) | E01–20 observations, conflicting evidence, slide times and linked tests |
| [Specification](STRATEGIES.md) · [configuration](../../niftydesk/ict_v1/v1.json) · [protocol](PROTOCOL.md) | Selection, signal and execution rules, hashes and date policy |
| [Compatibility](COMPATIBILITY.md) · [verification](VERIFICATION.md) | Repository interfaces, checks and limitations |

## Install in an isolated checkout

Use **one** of these paths. The local working tree already includes the pack.

| Distribution | How to use it |
|---|---|
| `NiftyDesk_with_ICT_V1.zip` | Extract privately to a new directory and enter the enclosed `NiftyDesk` folder. It includes the pinned application, synthetic demo, lockfile, tests and pack. No clone or dashboard launch is needed. |
| `ICT_Strategy_Pack_V1.zip` | Extract at the root of a clean copy of the pinned NiftyDesk revision. Adds only `niftydesk/ict_v1/`, `tests/ict_v1/` and `docs/ict_v1/`. First check that these folders do not already contain your work. |
| `ICT_Strategy_Pack_V1.patch` | With the file one level above a clean checkout, run `git apply --check ../ICT_Strategy_Pack_V1.patch` and then `git apply ../ICT_Strategy_Pack_V1.patch` in that checkout. |

The overlay and patch require the parent NiftyDesk package. The repository's existing `scripts.package` uses a flat file list and omits subpackages. Keep the overlay with your copy if you rebuild the stock distribution. There are no additional Python dependencies. The first sync may need network access to install the locked tools and libraries. The actual study runs locally.

Run from the repository root with uv and Python 3.12 or 3.13. The following blocks put all generated files in a new temporary directory. Retain that directory if you want the private journal later. Tests and traces work without a browser, model fit or login. The full comparison trains the existing breakout reference locally.

### POSIX shell

```sh
export NIFTYDESK_HOME="$(mktemp -d)"
uv sync --frozen
uv run --frozen python -m niftydesk.ict_v1 trace raid
uv run --frozen python -m niftydesk.ict_v1 trace raid --quotes
uv run --frozen python -m niftydesk.ict_v1 run raid --output "$NIFTYDESK_HOME/one"
uv run --frozen python -m niftydesk.ict_v1 compare --reconcile --output "$NIFTYDESK_HOME/all"
uv run --frozen python -m niftydesk.ict_v1 inspect "$NIFTYDESK_HOME/all" raid 2025-12-18
uv run --frozen python -m niftydesk.ict_v1 audit "$NIFTYDESK_HOME/all"
uv run --frozen python -m pytest -q tests/ict_v1
uv run --frozen python -m pytest -q
uv run --frozen python -m scripts.verify_replay
uv run --frozen ruff check niftydesk scripts tests
printf '%s\n' "$NIFTYDESK_HOME"
```

### Windows PowerShell

```powershell
$env:PYTHONUTF8 = "1"
$env:NIFTYDESK_HOME = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $env:NIFTYDESK_HOME | Out-Null
$One = Join-Path $env:NIFTYDESK_HOME "one"
$All = Join-Path $env:NIFTYDESK_HOME "all"
uv sync --frozen
uv run --frozen python -m niftydesk.ict_v1 trace raid
uv run --frozen python -m niftydesk.ict_v1 trace raid --quotes
uv run --frozen python -m niftydesk.ict_v1 run raid --output $One
uv run --frozen python -m niftydesk.ict_v1 compare --reconcile --output $All
uv run --frozen python -m niftydesk.ict_v1 inspect $All raid 2025-12-18
uv run --frozen python -m niftydesk.ict_v1 audit $All
uv run --frozen python -m pytest -q tests/ict_v1
uv run --frozen python -m pytest -q
uv run --frozen python -m scripts.verify_replay
uv run --frozen ruff check niftydesk scripts tests
Write-Output $env:NIFTYDESK_HOME
```

Use a fresh shell for normal NiftyDesk use so the temporary home does not persist. Replace `raid` with `raid_ladder`, `pm_sweep` or `open_reclaim` for the other fixtures or individual runs. The demo dates are fixed synthetic weekdays. A short smoke test can use `run raid --start 2024-12-02 --end 2024-12-12`.

## Private market rerun

The default is always the artificial demo. Work from **copies** of authorized data. The CLI never connects to a broker or discovers your current database. A CSV goes through a temporary `market.Market`. A snapshot directory is read directly, using only the supplied `*.parquet` files. Include one current snapshot per date, with NiftyDesk session metadata. Do not point at a mixed archive with stale duplicates.

1. Use [the NiftyDesk CSV format](../DATA.md#import-a-csv) with unique minute starts in Asia/Kolkata, grouped by increasing session date. Include explicit exclusive `session_close` on every session, normally `15:30`. If omitted, the repository assumes capacity through 15:45. A tape ending earlier is incomplete for daily context. Include all regular index minutes from 09:15, including the last minutes **after** the exit cutoff. No padding. Only completed prior dates from 2024-04-01. Verify supplied dates against your exchange calendar.
2. For option analysis verify the full front listing, actual expiry, strike, CE/PE, series, lot, tick, traded volume in units and minute premiums throughout each holding. The contract catalogue must be knowable before selection. Rolling ATM candles cannot stand in for a held strike. For partial catalogues prefer copies with the complete metadata, including listed instruments with missing prices. Repair gaps with the same instrument and rerun from scratch.
3. Begin with the index-only diagnostic below. Check `coverage` and all rejection counts. For economic comparison use at least six sessions, including complete prior context. A `--start` filter also removes earlier warm-up dates. The short-sample path is exploratory. A full split depends on the original date, density and gap tests.
4. Only use `--verified-contracts` after verifying those data yourself. The flag records an operator assertion. It cannot establish provider accuracy. Without it the local commands return index diagnostics. With no priced options, missing history throughout the test set or fewer than six dates, no option evaluation is published. Any unresolved trade blocks that account across dates. Read `settled_only` as a subtotal. During an unresolved exposure the curve has null net and equity, with only `settled_net` and `settled_equity` available.

These commands assume you have placed the copies in the named paths within the temporary home created above. Choose either the CSV or the snapshot comparison as appropriate.

```sh
uv run --frozen python -m niftydesk.ict_v1 diagnose --csv "$NIFTYDESK_HOME/minutes.csv" --output "$NIFTYDESK_HOME/index"
uv run --frozen python -m niftydesk.ict_v1 compare --csv "$NIFTYDESK_HOME/minutes.csv" --verified-contracts --reconcile --output "$NIFTYDESK_HOME/private"
uv run --frozen python -m niftydesk.ict_v1 compare --snapshots "$NIFTYDESK_HOME/copies" --verified-contracts --reconcile --output "$NIFTYDESK_HOME/from-snapshots"
```

```powershell
uv run --frozen python -m niftydesk.ict_v1 diagnose --csv (Join-Path $env:NIFTYDESK_HOME "minutes.csv") --output (Join-Path $env:NIFTYDESK_HOME "index")
uv run --frozen python -m niftydesk.ict_v1 compare --csv (Join-Path $env:NIFTYDESK_HOME "minutes.csv") --verified-contracts --reconcile --output (Join-Path $env:NIFTYDESK_HOME "private")
uv run --frozen python -m niftydesk.ict_v1 compare --snapshots (Join-Path $env:NIFTYDESK_HOME "copies") --verified-contracts --reconcile --output (Join-Path $env:NIFTYDESK_HOME "from-snapshots")
```

## Read the output

Without `--output` the CLI prints an aggregate view. With it, the destination must be new. `summary.md` includes months, cost stress and rejection counts. `study.json` includes the input fingerprint, settings, per-date coverage and splits, events, execution outcomes, journals and curves. Keep these files private. `accounts.raid` uses native exits. Names ending in `.common` use the common exit. `.2x` doubles slippage and repeats execution checks. Independent accounts overlap. Never add their P&L.

`diagnostics` records one index stream per signal variant. All paired exit and cost arms consume that same stream. Its event hash is for the base config. Each account and ICT trade carries its effective execution config hash. `inspect` includes the requested account hash separately. An event's `known_at` reports when each level could first be observed. `decision` says when the setup used it. Account rejections are separate from pre-signal setup rejections. `null` represents undefined metrics or incomplete performance. Summaries use the trading dates supplied, not forecasts for missing dates.

For private sensitivity work `--settings risk.json` accepts a JSON object of validated NiftyDesk `Settings` overrides, for example `{"max_lots":1,"per_trade":2500,"daily_loss":5000}`. Preserve the array of dates and record the new hash. This is a separate study outside the frozen demonstration. The `audit` command checks the exact default full synthetic comparison only.

## Integrate and restart offline

Use `Engine.reset(day, history)` and feed `engine.push(stamp(day.date, i), day.index[i])` only after each minute i has closed. `Engine.run` is the batch wrapper. `Engine.reconstruct(day, history, through=m)` reads rows 0 through m−1. Pass real `domain.Day` objects and actual `Settings`. The `Replay` wrapper combines the same signal API with simulated execution.

```python
from niftydesk.domain import Settings
from niftydesk.ict_v1.examples import reversal
from niftydesk.ict_v1.replay import Replay

history, day = reversal()
paper = Replay(day, history, "raid", Settings())
for _ in range(paper.session.cutoff):
    paper.step()
account = paper.finish()
print(account.trades[0]["contract"], account.trades[0]["net"])
```

Each `step` closes the prior minute and uses the next open. For quote simulation pass `quotes=True` and `Snapshot` values in time order. See `trace.py` for the generated tick path. To resume, reconstruct a **fresh** replay from the same frozen prior days, account at the previous close, settings, current session metadata and all minute/quote events through the recorded decision. Verify equality of signals, fills and balance before appending anything. Never reuse a partly posted account. An unpriced historical exposure requires a repaired input copy and complete replay. Ordinary dashboard integration would still require explicit strategy routing and isolated state. Existing paper and Dhan guards remain in force.

## Extend without changing V1

For episodes 21–40 keep a new catalogue version with E21–E40 locators, separate readings, conflicting examples and post-review IDs. Preserve the E01–20 catalogue and hashes. Create a sibling package such as `niftydesk/ict_v2` and new test namespace. Explicitly version changed signal, context or execution rules. Retain V1 fixtures, comparisons and account identities. Freeze the new protocol and reserve a new unseen time window before inspecting outcomes. Never silently rewrite an old report or reclassify this demo as fresh evidence.
