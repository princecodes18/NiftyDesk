import { memo, useEffect, useRef, useState } from 'react'
import { Database, Download, FlaskConical, FolderClock, Play, RefreshCw, Upload } from 'lucide-react'
import {
  amount,
  api,
  BacktestMode,
  buckets,
  colour,
  Coverage,
  dateLabel,
  decimal,
  longSource,
  Metric,
  modeLabel,
  num,
  pct,
  prevDay,
  Report,
  Run,
  Source,
  today,
  State,
} from './types'
import { MetricsTable, Empty, Issues, Modal, ModeBadge, Notice, Stat, Title } from './common'
import { Limits } from './risk'
import {
  classification,
  DashboardTools,
  SharedTools,
  shortId,
  accountName,
  strategies,
  Strategy,
} from './ict'
import { IctResults } from './ictResults'

const demoDates = ['2024-12-01', '2026-11-30']
type CandleTest = {
  date: string
  expected: number
  feeds: {
    feed: string
    status: 'sample' | 'error' | 'skipped'
    minutes: number | null
    note: string
  }[]
}

function CandleResults({ result }: { result: CandleTest }) {
  return (
    <div className="stack slim candle-results" role="status">
      <b>Dhan samples · {dateLabel(result.date)}</b>
      {result.feeds.map(({ feed, status, minutes, note }) => (
        <div key={feed} className="sample">
          <strong>{feed}</strong>
          <span className={'chip ' + (minutes === result.expected ? 'green' : 'amber')}>
            {status === 'error'
              ? 'Error'
              : status === 'skipped'
                ? 'Skipped'
                : minutes + ' / ' + result.expected + ' min'}
          </span>
          <span>{note}</span>
        </div>
      ))}
      <small>
        Counts run through 15:20 IST. Options need positive volume. Sync to verify contract prices and
        save the candles.
      </small>
    </div>
  )
}

const CoverageList = memo(function CoverageList({ data }: { data: Coverage[] }) {
  const [show, setShow] = useState(false)
  if (!data.length)
    return (
      <Empty
        title="No local market data"
        text="Import candles or sync Dhan to test against real contracts."
      />
    )
  const incomplete = (d: Coverage) =>
    (['INDEX', 'CE', 'PE'] as const).some(
      (k) => (d.priced ?? d.bars)[k] < (d.expected ?? d.required ?? 1),
    ) || d.notes.some((n) => !n.startsWith('Dhan sync'))
  const problems = data.filter(incomplete)
  return (
    <div className="stack">
      <div className="between wrap">
        <div>
          <b>
            {num(data.length)} {data.length === 1 ? 'session' : 'sessions'}
          </b>
          <p>
            {dateLabel(data[0].date)} – {dateLabel(data.at(-1)!.date)}
          </p>
        </div>
        <label className="check">
          <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />
          Warnings only ({problems.length})
        </label>
      </div>
      <div className="scroll log">
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Expected</th>
              <th>Index</th>
              <th>Calls</th>
              <th>Puts</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {[...(show ? problems : data)].reverse().map((d) => (
              <tr key={d.date}>
                <td>{dateLabel(d.date)}</td>
                <td>{d.expected ?? d.required ?? '—'}</td>
                {(['INDEX', 'CE', 'PE'] as const).map((k) => (
                  <td
                    key={k}
                    className={
                      (d.priced ?? d.bars)[k] >= (d.expected ?? d.required ?? 1) ? '' : 'negative'
                    }
                  >
                    {num((d.priced ?? d.bars)[k])}
                  </td>
                ))}
                <td className="wrap-cell">
                  {d.notes.filter((n) => !n.startsWith('Dhan sync')).join(' · ') ||
                    (incomplete(d) ? 'Partial coverage' : 'Present')}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small>
        Minutes with at least one price in each group through{' '}
        {data[0].expected ? 'the report cutoff' : '15:20 IST or an earlier session cutoff'}. Options
        require positive volume. A complete row can still have gaps for an individual strike. Entirely
        absent dates are not listed.
      </small>
    </div>
  )
})

export function DataSources({ t, close }: { t: SharedTools; close: () => void }) {
  const { state: s, send, busy } = t
  const [view, setView] = useState('Local data')
  const [rows, load] = useState<Coverage[] | null>(null)
  const yesterday = prevDay(today())
  const [to, setTo] = useState(yesterday)
  const [from, setFrom] = useState(String(+yesterday.slice(0, 4) - 2) + yesterday.slice(4))
  const [depth, setDepth] = useState(3)
  const [resume, setResume] = useState(true)
  const [repair, setRepair] = useState(false)
  const [check, setCheck] = useState<'nse' | 'dhan' | null>(null)
  const checking = check !== null
  const [sample, setSample] = useState<CandleTest>()
  const [feedback, showFeedback] = useState<{
    message: string
    error: boolean
  }>()
  const referenceInput = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File>()
  const [msg, setMsg] = useState('')
  const busyJob = s.job?.status === 'running'
  const missing = (rows ?? []).filter((row) => {
    const counts = row.priced ?? row.bars
    return counts.INDEX > 0 && Math.min(counts.CE, counts.PE) < (row.required ?? 366)
  })
  const blocked = missing.filter((d) =>
    d.notes.some(
      (n) => n.includes('NSE session reference unavailable') || n.includes('Dhan options skipped'),
    ),
  ).length
  const checkReference = async (file?: File) => {
    setCheck('nse')
    setSample(undefined)
    showFeedback(undefined)
    try {
      const form = new FormData()
      if (file) form.append('file', file)
      const result = await api<{ message: string }>(
        file ? 'reference/import' : 'reference/check',
        file ? form : { date_iso: to },
      )
      showFeedback({ message: result.message, error: false })
      if (file) load(await api<Coverage[]>('market'))
    } catch (e) {
      showFeedback({ message: (e as Error).message, error: true })
    } finally {
      setCheck(null)
      if (referenceInput.current) referenceInput.current.value = ''
    }
  }
  const testDhan = async () => {
    setCheck('dhan')
    setSample(undefined)
    showFeedback(undefined)
    setMsg('')
    try {
      setSample(await api<CandleTest>('check/candles', { date_iso: to }))
    } catch (e) {
      showFeedback({ message: (e as Error).message, error: true })
    } finally {
      setCheck(null)
    }
  }
  useEffect(() => {
    api<Coverage[]>('market')
      .then(load)
      .catch((e) => setMsg(e.message))
  }, [s.job?.status])
  return (
    <Modal title="Market data" onClose={close} wide>
      <div className="stack">
        <div className="segments big">
          {(s.ict ? ['Local data', 'CSV import'] : ['Local data', 'Dhan API', 'CSV import']).map(
            (v) => (
              <button
                key={v}
                aria-pressed={view === v}
                onClick={() => {
                  setView(v)
                  setMsg('')
                }}
              >
                {v}
              </button>
            ),
          )}
        </div>
        {view === 'Local data' && (
          <>
            <div className="between wrap">
              <div className="row">
                <Database size={19} />
                <h3>Saved one-minute candles</h3>
              </div>
              <button
                className="btn secondary"
                onClick={() => {
                  close()
                  t.go('Backtest')
                }}
              >
                <FlaskConical />
                Backtest
              </button>
            </div>
            {!s.ict && missing.length > 0 && (
              <Notice warn>
                <div className="stack slim">
                  <span>
                    {blocked
                      ? 'NSE contract lookup failed on ' +
                        blocked +
                        ' ' +
                        (blocked === 1 ? 'date' : 'dates') +
                        '. Dhan received no option requests for those failed lookups.'
                      : 'Some dates have incomplete option prices.'}{' '}
                    Reuse the saved index candles to check the missing contracts.
                  </span>
                  <div className="row">
                    <button
                      type="button"
                      className="btn secondary"
                      onClick={() => {
                        setFrom(missing[0].date)
                        setTo(missing.at(-1)!.date)
                        setRepair(true)
                        setView('Dhan API')
                        setSample(undefined)
                        showFeedback(undefined)
                        setMsg('')
                      }}
                    >
                      <RefreshCw />
                      Retry missing options
                    </button>
                  </div>
                </div>
              </Notice>
            )}
            {s.ict && (
              <Notice>
                ICT V1 uses saved sessions only. Open a ranked breakout run to use the Dhan data tools.
              </Notice>
            )}
            {rows === null ? <p>Loading coverage…</p> : <CoverageList data={rows} />}
            <Notice>
              Demo sessions are generated locally and kept separate. Market backtests only use saved
              real-data sessions.
            </Notice>
          </>
        )}
        {!s.ict && view === 'Dhan API' && (
          <>
            <div className="between wrap">
              <h3>DhanHQ · NIFTY 50 and options</h3>
              <span className={'chip ' + (s.dhan_configured ? 'green' : 'amber')}>
                {s.dhan_configured ? 'Credentials found' : 'Not configured'}
              </span>
            </div>
            <p>
              Start NiftyDesk with <code>--dhan</code> to enter credentials privately in your terminal.
              You can also set <code>DHAN_CLIENT_ID</code> and <code>DHAN_ACCESS_TOKEN</code> in the
              local server environment. Use a fresh token with an active Data API subscription. Keep
              credentials out of chat.
            </p>
            {s.dhan_configured && (
              <div className="row">
                <button
                  className="btn secondary"
                  disabled={checking || busyJob}
                  onClick={async () => {
                    setMsg('Checking…')
                    try {
                      const c = await api<{ message: string }>('check', {})
                      setMsg(c.message)
                    } catch (e) {
                      setMsg((e as Error).message)
                    }
                  }}
                >
                  <RefreshCw />
                  Verify access
                </button>
              </div>
            )}
            <form
              className="stack"
              onSubmit={async (e) => {
                e.preventDefault()
                if (
                  await send(
                    'sync',
                    {
                      start: from,
                      end: to,
                      depth,
                      resume,
                      repair_only: repair,
                    },
                    setMsg,
                  )
                )
                  close()
              }}
            >
              <div className="fields">
                <label>
                  From
                  <input
                    type="date"
                    required
                    min="2024-07-08"
                    max={to}
                    value={from}
                    onChange={(e) => setFrom(e.target.value)}
                  />
                </label>
                <label>
                  Through
                  <input
                    type="date"
                    required
                    min={from}
                    max={yesterday}
                    disabled={checking}
                    value={to}
                    onChange={(e) => {
                      setTo(e.target.value)
                      showFeedback(undefined)
                      setSample(undefined)
                    }}
                  />
                </label>
              </div>
              <div className="stack slim">
                <h3>Data checks{to && ' · ' + dateLabel(to)}</h3>
                <small>
                  Check NSE for contract IDs and test Dhan for prices. If NSE is unreachable, import a
                  NiftyDesk reference pack or the original NSE F&amp;O bhavcopy ZIP.
                </small>
                <div className="row wrap">
                  <button
                    className="btn secondary"
                    type="button"
                    disabled={checking || busyJob || !to || to > yesterday}
                    onClick={() => checkReference()}
                  >
                    <RefreshCw />
                    Check NSE files
                  </button>
                  <input
                    type="file"
                    hidden
                    accept=".zip"
                    aria-label="NSE reference ZIP"
                    ref={referenceInput}
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      if (f) checkReference(f)
                    }}
                  />
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={checking || busyJob}
                    onClick={() => referenceInput.current?.click()}
                  >
                    <Upload />
                    Import reference pack
                  </button>
                  {s.dhan_configured && (
                    <button
                      className="btn secondary"
                      type="button"
                      disabled={checking || busyJob || !to || to > yesterday}
                      onClick={testDhan}
                    >
                      <FlaskConical />
                      Test Dhan candles
                    </button>
                  )}
                </div>
                {checking && (
                  <p role="status">
                    {check === 'nse' ? 'Checking contract files…' : 'Testing Dhan candles…'}
                  </p>
                )}
                {feedback && <Notice warn={feedback.error}>{feedback.message}</Notice>}
                {sample && <CandleResults result={sample} />}
              </div>
              <label>
                Download range around ATM
                <select value={depth} onChange={(e) => setDepth(+e.target.value)}>
                  {[1, 2, 3, 5, 10].map((i) => (
                    <option key={i} value={i}>
                      ± {i} strikes
                    </option>
                  ))}
                </select>
                <small>
                  Use a wider range for held contracts that move away from ATM. Some expiries have
                  limited depth.
                </small>
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={repair}
                  disabled={!repair && !missing.length}
                  onChange={(e) => setRepair(e.target.checked)}
                />
                Only retry missing options on saved index dates
              </label>
              {!repair && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={resume}
                    onChange={(e) => setResume(e.target.checked)}
                  />
                  Skip sessions already synced at this depth
                </label>
              )}
              {repair ? (
                <Notice>
                  Existing prices are preserved. Use a full sync for missing index candles or a wider
                  strike range. Run a new backtest after the sync.
                </Notice>
              ) : (
                <Notice>
                  Two years can take hours. Start with a short test. Each finished session is saved. For
                  a gap in a held strike, widen the range or import its exact candles.
                </Notice>
              )}
              <div className="row end">
                <button
                  className="btn primary"
                  disabled={!s.dhan_configured || busy || busyJob || checking}
                >
                  <Download />
                  {repair ? 'Sync missing options' : 'Sync market data'}
                </button>
              </div>
            </form>
          </>
        )}
        {view === 'CSV import' && (
          <>
            <h3>Import NIFTY 50 candles</h3>
            <p>
              Use one-minute bars in ascending session date order. Each timestamp is the minute start in
              IST. Use INDEX for NIFTY 50, CE for calls and PE for puts. When you import a mixed file,
              only these three types are saved.
            </p>
            <div className="row">
              <a className="btn secondary" href="/api/template.csv" download>
                <Download />
                CSV template
              </a>
            </div>
            <div className="csv-example">
              <code>2026-04-02 09:15,INDEX,,,,,,22700,22712,22699,22711,0,,,</code>
            </div>
            <p>
              Each option needs its actual strike, expiry, lot size, tick size in rupees, volume and
              weekly (W) or monthly (M) series. See the included sample and data guide.
            </p>
            <label className="file-field">
              <Upload size={22} />
              <span>{file?.name || 'Choose a CSV file'}</span>
              <small>Up to 1 GiB · existing timestamps will be replaced</small>
              <input type="file" accept=".csv" onChange={(e) => setFile(e.target.files?.[0])} />
            </label>
            <div className="row end">
              <button
                className="btn primary"
                disabled={!file || busy || busyJob}
                onClick={async () => {
                  const form = new FormData()
                  form.append('file', file!)
                  if (await send('import', form, setMsg)) close()
                }}
              >
                <Upload />
                Import candles
              </button>
            </div>
          </>
        )}
        {msg && <Notice>{msg}</Notice>}
      </div>
    </Modal>
  )
}

function ModeChoice({
  mode,
  onChange,
}: {
  mode: BacktestMode
  onChange: (mode: BacktestMode) => void
}) {
  const descriptions = {
    strict: 'Stop the simulation if a candle is missing or has no volume while an option is open.',
    exploratory:
      'Exclude that trade, skip the rest of the day and resume next session from the last closed balance.',
  }
  return (
    <fieldset className="mode-choice">
      <legend>Backtest mode</legend>
      <div>
        {(['strict', 'exploratory'] as const).map((key) => (
          <label key={key}>
            <input
              type="radio"
              name="mode"
              value={key}
              checked={mode === key}
              onChange={() => onChange(key)}
              aria-label={modeLabel(key)}
              aria-describedby={'mode-' + key}
            />
            <span>
              <b>{modeLabel(key)}</b>
              <span id={'mode-' + key}>{descriptions[key]}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

function PriceGaps({ report: r, runId }: { report: Report; runId: string }) {
  const a = r.accounts.Options
  const simulations: Record<string, Metric> = {
    'ML model': a.metrics,
    'Double slippage': a.stress,
    Momentum: a.momentum,
    ...Object.fromEntries(buckets.map((key) => [key, r.shadows[key].metrics])),
  }
  // The holdout is a slice of the ML model. Show each entry only once per simulation.
  const rows = Object.entries(simulations)
    .flatMap(([name, metric]) => [
      ...(metric.excluded ?? []).map((gap) => ({
        name,
        gap,
        status: 'Excluded',
      })),
      ...(metric.unresolved ?? []).map((gap) => ({
        name,
        gap,
        status: 'Suspended',
      })),
    ])
    .sort((a, b) => (a.gap.date + a.gap.time).localeCompare(b.gap.date + b.gap.time))
  const [filter, setFilter] = useState(rows.some((row) => row.name === 'ML model') ? 'ML model' : '')
  if (!rows.length) return null
  const visible = rows.filter(({ name }) => !filter || name === filter)
  return (
    <section className="card stack gap-audit" aria-label="Price gaps">
      <div className="between wrap">
        <h2>Price gaps</h2>
        <div className="row wrap">
          <select aria-label="Simulation" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All simulations ({rows.length})</option>
            {Object.keys(simulations).map((name) => {
              const count = rows.filter((row) => row.name === name).length
              return (
                <option key={name} value={name} disabled={!count}>
                  {name} ({count})
                </option>
              )
            })}
          </select>
          <a
            className="btn secondary"
            href={'/api/gaps.csv?run_id=' + encodeURIComponent(runId)}
            download
          >
            <Download />
            Export all gaps
          </a>
        </div>
      </div>
      <div className="scroll log">
        <table aria-label="Unpriced positions">
          <thead>
            <tr>
              <th>Contract</th>
              <th>Session</th>
              <th>Entry · IST</th>
              <th>Gap · IST</th>
              <th>Qty</th>
              <th>Entry price</th>
              <th>Stop</th>
              <th>Planned risk</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {visible.map(({ name, gap, status }) => (
              <tr key={name + gap.date + gap.time}>
                <td>
                  <b>{gap.symbol}</b>
                  <small>
                    {name}
                    {gap.bucket && name !== gap.bucket ? ' · ' + gap.bucket : ''}
                  </small>
                </td>
                <td data-label="Session">
                  {dateLabel(gap.date)}
                  {r.full && gap.date >= r.replay_start && <small>Holdout</small>}
                </td>
                <td data-label="Entry · IST">{gap.time}</td>
                <td data-label="Gap · IST">
                  <b>{gap.gap_time ?? '—'}</b>
                  <small>{gap.reason ?? 'Unpriced exit'}</small>
                </td>
                <td data-label="Qty">{gap.qty == null ? '—' : num(gap.qty)}</td>
                <td data-label="Entry price">{amount(gap.entry, true)}</td>
                <td data-label="Stop">{amount(gap.stop, true)}</td>
                <td data-label="Planned risk">{amount(gap.risk, true)}</td>
                <td>
                  <span className="chip amber">{status}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Each simulation records its own gaps, so the same contract may appear more than once. Only
        closed trades contribute to P&amp;L, fees and win rate. Sharpe is unavailable for periods with
        gaps.
      </p>
    </section>
  )
}

function Benchmark({ label, m }: { label: string; m: Metric | null }) {
  if (!m) return null
  return (
    <tr>
      <td className="bold">
        {label}
        {!!m.unresolved?.length && ' · incomplete'}
        {!!m.excluded?.length && ' · ' + num(m.excluded.length) + ' excluded'}
      </td>
      <td>{num(m.trades)}</td>
      <td>{pct(m.win_pct)}</td>
      <td>{decimal(m.profit_factor)}</td>
      <td>{m.unresolved?.length || m.excluded?.length ? '—' : decimal(m.sharpe)}</td>
      <td>{pct(m.drawdown)}</td>
      <td>{amount(m.fees)}</td>
      <td className={'bold ' + colour(m.net)}>{amount(m.net, true, true)}</td>
    </tr>
  )
}

export function Backtest(t: DashboardTools) {
  const { state: s, report: r, send, busy } = t
  const [source, setSource] = useState<Source>(r.source)
  const [mode, setMode] = useState<BacktestMode>(r.kind === 'ict_v1' ? 'strict' : r.mode)
  const [strategy, setStrategy] = useState<Strategy>(r.strategy ?? 'ranked')
  const [verified, verify] = useState(false)
  const ict = strategy !== 'ranked'
  const mayVerify = ict && strategy !== 'diagnose' && source === 'market'
  const [dates, setDates] = useState([r.start, r.end])
  const [runs, setRuns] = useState<Run[]>([])
  const [data, setData] = useState<Coverage[]>([])
  const [rankedConfig, setRanked] = useState(s.settings)
  const [studyConfig, setStudy] = useState(
    r.kind === 'ict_v1' && !r.premium ? r.settings : s.ict_defaults,
  )
  const premium = strategy === 'raid_premium'
  // Local to this comparison. No changes to the global account or the supplied V1 defaults.
  const [premiumConfig, setPremium] = useState(
    r.kind === 'ict_v1' && r.premium ? r.settings : { ...s.ict_defaults, max_lots: 5 },
  )
  const [dailyTarget, setDailyTarget] = useState((r.kind === 'ict_v1' && r.premium?.target) || 5000)
  const cfg = premium ? premiumConfig : ict ? studyConfig : rankedConfig
  const setCfg = premium ? setPremium : ict ? setStudy : setRanked
  const custom =
    ict && (Object.keys(cfg) as (keyof typeof cfg)[]).some((k) => cfg[k] !== s.ict_defaults[k])
  const selectedCount =
    source === 'market' ? data.filter((d) => d.date >= dates[0] && d.date <= dates[1]).length : null
  const [show, setShow] = useState(false)
  useEffect(() => {
    let active = true
    const fail = (e: Error) => {
      if (active) t.toast(e.message, true)
    }
    api<Run[]>('runs')
      .then((rows) => {
        if (active) setRuns(rows)
      })
      .catch(fail)
    api<Coverage[]>('market')
      .then((rows) => {
        if (active) setData(rows)
      })
      .catch(fail)
    // A new import or sync may have replaced the exact snapshots the user reviewed.
    verify(false)
    return () => {
      active = false
    }
  }, [s.run_id, s.job?.id, s.job?.status])
  useEffect(() => {
    if (source === 'market' && data.length)
      setDates((current) => (current.some(Boolean) ? current : [data[0].date, data.at(-1)!.date]))
  }, [data, source])
  const limits =
    source === 'demo'
      ? demoDates
      : [data[0]?.date || '2024-04-01', data.at(-1)?.date || prevDay(today())]
  return (
    <>
      <Title
        title="Backtesting"
        sub={
          ict
            ? 'ICT V1 · Historical simulation using completed candles.'
            : 'Train on earlier sessions and evaluate on later ones.'
        }
      >
        <button className="btn secondary" onClick={t.data}>
          <Database />
          Market data
        </button>
        <button className="btn secondary" onClick={() => setShow(true)}>
          <FolderClock />
          Saved runs
        </button>
      </Title>
      <form
        className="card stack"
        onSubmit={(e) => {
          e.preventDefault()
          send('research', {
            source,
            strategy,
            start: dates[0],
            end: dates[1],
            settings: cfg,
            ...(premium ? { daily_target: dailyTarget } : {}),
            ...(ict ? { verified_contracts: mayVerify && verified } : { mode }),
          })
          verify(false)
        }}
      >
        <div className="between wrap">
          <h2>New backtest</h2>
          {ict && (
            <span className={'chip ' + (custom ? 'amber' : 'indigo')}>
              {premium
                ? 'Premium study settings'
                : custom
                  ? 'Custom ICT settings'
                  : 'Frozen V1 settings'}{' '}
              · This run only
            </span>
          )}
        </div>
        <div className="ict-strategy">
          <label>
            Strategy
            <select
              aria-label="Strategy"
              value={strategy}
              onChange={(e) => {
                const next = e.target.value as Strategy
                if (next !== 'compare' && next !== 'ranked' && next !== 'raid_premium') {
                  const { min_edge, strike_steps } = s.ict_defaults
                  setStudy({ ...studyConfig, min_edge, strike_steps })
                }
                setStrategy(next)
                verify(false)
              }}
            >
              <option value="ranked">{strategies.ranked} · Default</option>
              <optgroup label="ICT V1 · Historical only">
                {(Object.keys(strategies) as Strategy[])
                  .filter((key) => key !== 'ranked')
                  .map((key) => (
                    <option value={key} key={key}>
                      {strategies[key]}
                      {classification[key]?.startsWith('Experimental') ? ' · Experimental' : ''}
                    </option>
                  ))}
              </optgroup>
            </select>
          </label>
          {ict && (
            <div>
              <b>
                {classification[strategy] ??
                  (strategy === 'compare'
                    ? '21 independent accounts'
                    : 'Four index setups · No option fills')}
              </b>
              <p>
                {premium
                  ? 'Compare the original ATM entry, one-minute confirmation, trailing stops, partial sales and daily profit locks.'
                  : strategy === 'compare'
                    ? 'Compare native and common exits, double slippage, ATM momentum, ranked breakout and cash.'
                    : 'Uses three completed prior sessions. Index levels and option premiums are tracked separately.'}
              </p>
            </div>
          )}
        </div>
        {premium && (
          <div className="premium-form">
            <label>
              Maximum lots
              <select
                aria-label="Maximum lots"
                value={cfg.max_lots}
                onChange={(e) =>
                  setPremium({
                    ...premiumConfig,
                    max_lots: Number(e.target.value),
                  })
                }
              >
                {[1, 2, 3, 4, 5, 6].map((n) => (
                  <option key={n} value={n}>
                    {n === 1 ? '1 lot' : 'Up to ' + n + ' lots'}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Daily profit target
              <span className="field-unit">
                <input
                  aria-label="Daily profit target"
                  type="number"
                  min="0.01"
                  max="1000000000"
                  step="0.01"
                  required
                  value={Number.isNaN(dailyTarget) ? '' : dailyTarget}
                  onChange={(e) => setDailyTarget(e.target.valueAsNumber)}
                />
                <span>₹</span>
              </span>
            </label>
            <div className="stack slim">
              <b>Stop for the day after costs</b>
              <p>
                At the target, lock new entries and exit remaining lots at the next open. Compare with
                the same rules unlocked. Gaps can reduce the amount booked.
              </p>
              <small>
                Whole lots must fit {amount(cfg.per_trade)} planned risk per trade and{' '}
                {amount(cfg.daily_loss)} daily loss.
              </small>
            </div>
          </div>
        )}
        {!ict && <ModeChoice mode={mode} onChange={setMode} />}
        <div className="row wrap replay-form">
          <label>
            Data source
            <select
              aria-label="Data source"
              value={source}
              onChange={(e) => {
                const src = e.target.value as Source
                setSource(src)
                verify(false)
                setDates(src === 'demo' ? demoDates : [data[0]?.date || '', data.at(-1)?.date || ''])
              }}
            >
              <option value="demo">Synthetic demo</option>
              <option value="market">Local market data</option>
            </select>
          </label>
          {['Start date', 'End date'].map((k, i) => (
            <label key={i}>
              {k}
              <input
                type="date"
                required
                value={dates[i]}
                min={limits[0]}
                max={limits[1]}
                onChange={(e) => {
                  verify(false)
                  setDates(dates.map((d, j) => (i === j ? e.target.value : d)))
                }}
              />
            </label>
          ))}
          <button
            className="btn primary"
            disabled={busy || s.job?.status === 'running' || selectedCount === 0 || dates[0] > dates[1]}
          >
            <Play fill="currentColor" />
            Run backtest
          </button>
        </div>
        {dates[0] > dates[1] && <Notice warn>The end date must be on or after the start date.</Notice>}
        {selectedCount === 0 && (
          <Notice warn>
            No saved candles in this range. Choose another range or import sessions in Market data.
          </Notice>
        )}
        {ict && (
          <>
            {source === 'market' && (
              <div className="stack slim ict-verify">
                {mayVerify && (
                  <label className="check">
                    <input
                      type="checkbox"
                      aria-label="Verify exact contracts for this run"
                      checked={verified}
                      onChange={(e) => verify(e.target.checked)}
                    />
                    I verified the exact historical expiry, strike, CE/PE, lot size, tick, volume and
                    premium candles for each contract in this run. No rolling ATM series or substituted
                    strikes.
                  </label>
                )}
                <p>
                  {selectedCount} saved sessions ·{' '}
                  {mayVerify && verified
                    ? 'Option evaluation requested, subject to data checks.'
                    : 'Index diagnostics only. Option performance will be withheld.'}
                </p>
              </div>
            )}
            {source === 'demo' && (
              <p>
                Synthetic prices test the software only. They provide no evidence of market performance.
              </p>
            )}
            <p>
              Option studies need at least six dates, an eligible session and priced options. Unpriced
              holdings block later entries. Short histories have no separate holdout.
            </p>
          </>
        )}
        <details>
          <summary>Strategy and risk parameters</summary>
          {strategy === 'compare' && (
            <p>Minimum predicted profit and strike range apply only to the ranked reference.</p>
          )}
          <Limits
            cfg={cfg}
            set={setCfg}
            compact
            ictOnly={ict && strategy !== 'compare'}
            separateLots={premium}
          />
          <button
            type="button"
            className="text-link"
            onClick={() => {
              if (premium) {
                setPremium({ ...s.ict_defaults, max_lots: 5 })
                setDailyTarget(5000)
              } else setCfg(ict ? s.ict_defaults : s.settings)
            }}
          >
            {premium
              ? 'Reset to five-lot study example'
              : ict
                ? 'Reset to frozen V1 settings'
                : 'Use saved risk settings'}
          </button>
        </details>
        {!ict && (
          <p>
            Use at least 24 months for 12 months of training, monthly walk-forward tests and a
            three-month frozen holdout. Shorter runs have no separate holdout in either mode.
          </p>
        )}
      </form>
      {strategy !== r.strategy && (
        <Notice>
          The results below belong to {strategies[r.strategy]}. Run the new selection to replace this
          view.
        </Notice>
      )}
      {r.kind === 'ict_v1' ? (
        <IctResults {...t} report={r} />
      ) : (
        <RankedResults r={r} s={s} mode={mode} />
      )}
      {show && (
        <Modal title="Saved backtests" onClose={() => setShow(false)}>
          <div className="stack slim">
            {runs.map((run, i) => (
              <button
                className="run-choice between"
                key={run.id}
                disabled={busy}
                onClick={async () => {
                  if (await send('select', { id: run.id })) setShow(false)
                }}
              >
                <div>
                  <b>
                    {longSource(run.source)} ·{' '}
                    {run.id === 'demo'
                      ? 'Included run'
                      : run.selected_account
                        ? strategies[run.strategy]
                        : 'Run ' + (runs.length - 1 - i)}
                  </b>
                  <p>
                    {dateLabel(run.start)} – {dateLabel(run.end)} ·{' '}
                    {run.selected_account ? 'ICT V1 · ' + shortId(run.id) : modeLabel(run.mode)}
                    {run.suspended && ' · incomplete'}
                    {!!run.excluded && ' · ' + num(run.excluded) + ' excluded'}
                  </p>
                  {run.selected_account && (
                    <p>
                      {run.option_evaluation ? accountName(run.selected_account) : 'Index diagnostics'}
                      {run.custom_settings && ' · Custom'}
                    </p>
                  )}
                </div>
                <span className="chip">{s.run_id === run.id ? 'Selected' : 'Open'}</span>
              </button>
            ))}
          </div>
        </Modal>
      )}
    </>
  )
}

function RankedResults({ r, s, mode }: { r: Report; s: State; mode: BacktestMode }) {
  const a = r.accounts.Options
  const gap = a.metrics.unresolved?.[0]
  const holdoutBlocked = r.full && gap && gap.date < r.replay_start
  const holdout = a.holdout && gap ? { ...a.holdout, unresolved: [gap] } : a.holdout
  return (
    <>
      <Issues report={r} />
      <section className="card stack">
        <div className="between wrap">
          <div>
            <div className="row wrap">
              <h2>Options results</h2>
              <ModeBadge mode={r.mode} />
            </div>
            <p>
              {longSource(r.source)} · {dateLabel(r.test_start)} – {dateLabel(r.test_end)}
            </p>
          </div>
          {mode !== r.mode && (
            <small role="status">Run a new backtest to see {modeLabel(mode)} results.</small>
          )}
        </div>
        <div className="tiles">
          <Stat
            label="Days with calls and puts"
            value={num(a.available_days) + ' / ' + num(r.sessions)}
          />
          <Stat
            label="Gross P&L"
            value={amount(a.metrics.gross, true, true)}
            cls={colour(a.metrics.gross)}
          />
          <Stat label="Net per trade" value={amount(a.metrics.expectancy, true, true)} />
          <Stat label="Slippage in fills" value={amount(a.metrics.slippage, true)} />
        </div>
        <MetricsTable>
          <thead>
            <tr>
              <th>Strategy</th>
              <th>Trades</th>
              <th>Win rate</th>
              <th>Profit factor</th>
              <th>Sharpe</th>
              <th>Max DD</th>
              <th>Charges</th>
              <th>Net P&L</th>
            </tr>
          </thead>
          <tbody>
            <Benchmark label="ML model" m={a.metrics} />
            <Benchmark label="Double slippage" m={a.stress} />
            <Benchmark label="Momentum" m={a.momentum} />
            <Benchmark label="Cash" m={a.cash} />
            {holdoutBlocked ? (
              <tr>
                <td className="bold">ML · holdout only</td>
                <td colSpan={7}>Not evaluated. Trading stopped before the holdout.</td>
              </tr>
            ) : (
              <Benchmark label="ML · holdout only" m={holdout} />
            )}
          </tbody>
        </MetricsTable>
        <p>
          Momentum buys an ATM call or put on each eligible breakout. Cash earns zero. Double slippage
          keeps the model forecasts fixed. Drawdown uses closed trades and Sharpe uses daily returns.
        </p>
        <details>
          <summary>Skipped setups and risk checks</summary>
          <div className="facts">
            {Object.entries(a.metrics.rejected || {}).map(([k, v]) => (
              <span key={k}>
                {k}
                <b>{num(v)}</b>
              </span>
            ))}
          </div>
        </details>
        <details>
          <summary>Settings used for this report</summary>
          <div className="facts">
            {Object.entries(r.settings).map(([k, v]) => (
              <span key={k}>
                {k.replaceAll('_', ' ')}
                <b>{String(v)}</b>
              </span>
            ))}
          </div>
        </details>
      </section>
      <PriceGaps report={r} runId={s.run_id} />
      <section className="card stack">
        <h2>Model validation</h2>
        <p>
          One gradient boosting model estimates net profit per lot for calls and puts. Each fit uses
          only priced setups before its evaluation window. It needs at least{' '}
          {num(r.minimum_samples ?? 80)} examples.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Training through</th>
                <th>Evaluation window</th>
                <th>Options examples</th>
                <th>Phase</th>
              </tr>
            </thead>
            <tbody>
              {r.folds.map((f) => (
                <tr key={f.test_start}>
                  <td>{dateLabel(f.train_end)}</td>
                  <td>
                    {dateLabel(f.test_start)} – {dateLabel(f.test_end)}
                  </td>
                  <td>{num(f.samples.Options)}</td>
                  <td>
                    <span className={'chip ' + (f.holdout ? 'indigo' : '')}>
                      {f.holdout ? 'Holdout' : 'Walk forward'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <details>
          <summary>Signal features</summary>
          <div className="row wrap">
            {r.features.map((k) => (
              <span className="chip" key={k}>
                {k.replaceAll('_', ' ')}
              </span>
            ))}
          </div>
        </details>
        <details>
          <summary>Session coverage</summary>
          <CoverageList data={r.coverage} />
        </details>
        <Notice>
          Repeatedly changing settings after viewing holdout results can overfit the strategy. Synthetic
          outcomes are for testing the software only.
        </Notice>
      </section>
    </>
  )
}
