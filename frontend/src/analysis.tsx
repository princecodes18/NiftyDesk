import { useEffect, useMemo, useState } from 'react'
import { ArrowRight, ChevronLeft, ChevronRight, Download, Search } from 'lucide-react'
import {
  allTrades,
  amount,
  api,
  BacktestMode,
  buckets,
  byTime,
  colour,
  dateLabel,
  decimal,
  longSource,
  modeLabel,
  num,
  PaperRun,
  pct,
  Tools,
  Trade,
} from './types'
import { MetricsTable, Empty, Issues, ModeBadge, Notice, Stat, Title, TradeTable } from './common'

function csvExport(rows: Trade[], name: string, mode?: BacktestMode | null) {
  const fields = [
    'date',
    'book',
    'symbol',
    'entry_time',
    'exit_time',
    'side',
    'qty',
    'entry',
    'stop',
    'exit',
    'bucket',
    'series',
    'expiry',
    'expiry_day',
    'predicted',
    'net',
    'gross',
    'fees',
    'slippage',
    'reason',
    'signal',
    'holdout',
    'brokerage',
    'exchange_ipft',
    'stt',
    'sebi',
    'stamp',
    'gst',
    'backtest_mode',
  ]
  const csv = [
    fields.join(','),
    ...rows.map((t) => {
      const row: Record<string, unknown> = { ...t, ...t.charges, backtest_mode: mode }
      return fields.map((k) => '"' + String(row[k] ?? '').replace(/"/g, '""') + '"').join(',')
    }),
  ].join('\r\n')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8' }))
  link.download = 'niftydesk-' + name + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 2000)
}

export function Journal({ state, report: r, inspect, toast, go }: Tools) {
  const [scope, setScope] = useState('Model')
  const [runs, setRuns] = useState<PaperRun[]>([])
  const [page, setPage] = useState(0)
  const [side, setSide] = useState('All')
  const [result, setResult] = useState('All')
  const [search, setSearch] = useState('')
  const [day, setDay] = useState('')
  const [phase, setPhase] = useState('All')
  const per = 15
  useEffect(() => {
    api<PaperRun[]>('paper-history')
      .then(setRuns)
      .catch((e) => toast(e.message, true))
  }, [state.paper?.id, state.paper?.trades.length, state.paper?.excluded?.length, state.paper?.status])
  const paper = runs.find((x) => x.id === scope)
  const metric =
    scope === 'Model' ? r.accounts.Options.metrics : r.shadows[scope as keyof typeof r.shadows]?.metrics
  const mode = paper ? paper.backtest_mode : r.mode
  const excluded = metric?.excluded ?? paper?.excluded ?? []
  const suspended = !!metric?.unresolved?.length || paper?.status === 'incomplete'
  const data = useMemo(() => {
    if (scope === 'Model') return allTrades(r)
    if (scope in r.shadows) return [...r.shadows[scope as keyof typeof r.shadows].trades].sort(byTime)
    return [...(runs.find((x) => x.id === scope)?.trades || [])].sort(byTime)
  }, [scope, r, runs])
  const filtered = data.filter(
    (t) =>
      (side === 'All' || [t.kind, t.bucket].some((item) => item === side)) &&
      (!day || t.date === day) &&
      (result === 'All' || (result === 'Win' ? t.net > 0 : t.net < 0)) &&
      (phase === 'All' ||
        (phase === 'Holdout' ? t.holdout : phase === 'Expiry' ? t.expiry_day : !t.expiry_day)) &&
      (t.symbol + ' ' + t.reason + ' ' + t.side).toLowerCase().includes(search.trim().toLowerCase()),
  )
  useEffect(() => setPage(0), [scope, side, result, search, day, phase])
  const pages = Math.max(1, Math.ceil(filtered.length / per)),
    p = Math.min(pages - 1, page)
  const net = filtered.reduce((s, t) => s + t.net, 0)
  const reset = () => {
    setDay('')
    setResult('All')
    setSide('All')
    setPhase('All')
    setSearch('')
  }
  return (
    <>
      <Title
        title="Trade journal"
        sub="Inspect simulated fills, charges and exit decisions. All times are IST."
      >
        <button
          className="btn primary"
          disabled={!filtered.length}
          onClick={() => csvExport(filtered, scope === 'Model' ? r.source : 'simulation', mode)}
        >
          <Download />
          Export CSV
        </button>
      </Title>
      <section className="card stack">
        <div className="between wrap">
          <label className="inline-field">
            Trade source
            <select
              aria-label="Trade source"
              value={scope}
              onChange={(e) => {
                setScope(e.target.value)
                reset()
              }}
            >
              <option value="Model">
                Backtest · {longSource(r.source)} · {modeLabel(r.mode)}
              </option>
              {buckets.map((b) => (
                <option key={b} value={b}>
                  Standalone {b} · {longSource(r.source)} · {modeLabel(r.mode)}
                </option>
              ))}
              {runs.map((run) => (
                <option key={run.id} value={run.id}>
                  {run.mode === 'stream'
                    ? 'Dhan paper'
                    : modeLabel(run.backtest_mode ?? 'strict') + ' replay'}{' '}
                  · {dateLabel(run.date)} · {longSource(run.source)} · {run.id.slice(0, 5)}
                </option>
              ))}
            </select>
          </label>
          <button className="text-link" onClick={reset}>
            Clear filters
          </button>
        </div>
        {(suspended || excluded.length > 0) && (
          <Notice warn>
            This journal and its CSV include only closed trades.{' '}
            {suspended
              ? 'This simulation is incomplete. '
              : num(excluded.length) +
                (excluded.length === 1 ? ' trade excluded. ' : ' trades excluded. ')}
            {paper ? (
              excluded.map((gap) => gap.symbol + ' at ' + gap.gap_time + ' IST.').join(' ')
            ) : (
              <button className="text-link" onClick={() => go('Backtest')}>
                View price gaps in Backtest <ArrowRight size={14} />
              </button>
            )}
          </Notice>
        )}
        <div className="filters">
          <label className="search">
            <Search size={16} />
            <input
              aria-label="Search trades"
              placeholder="Search contract or exit"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <input
            aria-label="Trading day"
            type="date"
            value={day}
            onChange={(e) => setDay(e.target.value)}
          />
          <select aria-label="Instrument" value={side} onChange={(e) => setSide(e.target.value)}>
            <option value="All">All options</option>
            <option value="CE">Calls (CE)</option>
            <option value="PE">Puts (PE)</option>
            {buckets.map((b) => (
              <option key={b}>{b}</option>
            ))}
          </select>
          <select aria-label="Outcome" value={result} onChange={(e) => setResult(e.target.value)}>
            <option value="All">All outcomes</option>
            <option>Win</option>
            <option>Loss</option>
          </select>
          <select aria-label="Session filter" value={phase} onChange={(e) => setPhase(e.target.value)}>
            <option value="All">All sessions</option>
            <option value="Expiry">Expiry day</option>
            <option value="Regular">Non-expiry</option>
            {(scope === 'Model' || scope in r.shadows) && <option>Holdout</option>}
          </select>
        </div>
      </section>
      <section className="card flush">
        <div className="card-head between wrap">
          <h2>{num(filtered.length)} trades</h2>
          <div className="row wrap subtle">
            Net P&L <b className={colour(net)}>{amount(net, true, true)}</b>
            <span>·</span> Fees{' '}
            <b>
              {amount(
                filtered.reduce((s, t) => s + t.fees, 0),
                true,
              )}
            </b>
          </div>
        </div>
        <TradeTable rows={filtered.slice(p * per, (p + 1) * per)} inspect={inspect} />
        <div className="pager between">
          <span>
            Page {p + 1} of {pages}
          </span>
          <div className="row">
            <button className="btn secondary" disabled={!p} onClick={() => setPage(p - 1)}>
              <ChevronLeft />
              Previous
            </button>
            <button className="btn secondary" disabled={p >= pages - 1} onClick={() => setPage(p + 1)}>
              Next
              <ChevronRight />
            </button>
          </div>
        </div>
      </section>
    </>
  )
}

function summarize(rows: Trade[]) {
  const net = rows.reduce((s, t) => s + t.net, 0)
  const grossWin = rows.reduce((s, t) => s + Math.max(0, t.net), 0)
  const loss = grossWin - net
  return {
    net,
    n: rows.length,
    win: rows.length ? (rows.filter((t) => t.net > 0).length * 100) / rows.length : null,
    pf: loss > 0.01 ? grossWin / loss : null,
    avg: rows.length ? net / rows.length : null,
    fees: rows.reduce((s, t) => s + t.fees, 0),
  }
}
function StatsTable({ groups }: { groups: { label: string; rows: Trade[] }[] }) {
  return (
    <MetricsTable>
      <thead>
        <tr>
          <th>Group</th>
          <th>Trades</th>
          <th>Win rate</th>
          <th>Profit factor</th>
          <th>Avg. trade</th>
          <th>Charges</th>
          <th>Net P&L</th>
        </tr>
      </thead>
      <tbody>
        {groups.map(({ label, rows }) => {
          const q = summarize(rows)
          return (
            <tr key={label}>
              <td className="bold">{label}</td>
              <td>{num(q.n)}</td>
              <td>{pct(q.win)}</td>
              <td>{decimal(q.pf)}</td>
              <td>{amount(q.avg, true)}</td>
              <td>{amount(q.fees)}</td>
              <td className={'bold ' + colour(q.net)}>{q.n ? amount(q.net, true, true) : '—'}</td>
            </tr>
          )
        })}
      </tbody>
    </MetricsTable>
  )
}
export function Options({ report: r, go, inspect }: Tools) {
  const [compare, setCompare] = useState(false)
  const [kind, setKind] = useState('All')
  const [series, setSeries] = useState('All')
  const [expiry, setExpiry] = useState('All')
  const all = compare
    ? buckets.flatMap((k) => r.shadows[k].trades).sort(byTime)
    : [...r.accounts.Options.trades].sort(byTime)
  const rows = all.filter(
    (t) =>
      (kind === 'All' || kind === t.kind) &&
      (series === 'All' || series === t.series) &&
      (expiry === 'All' || (expiry === 'Yes') === t.expiry_day),
  )
  const groups = buckets
    .flatMap((b) =>
      ['CE', 'PE'].map((k) => ({
        label: b + ' ' + k,
        rows: rows.filter((t) => t.bucket === b && t.kind === k),
      })),
    )
    .filter((g) => kind === 'All' || g.label.endsWith(kind))
  const max = Math.max(1, ...groups.map((g) => Math.abs(summarize(g.rows).net)))
  return (
    <>
      <Title
        title="Options analysis"
        sub={
          <>
            {dateLabel(r.test_start)} – {dateLabel(r.test_end)} <i /> Long calls and puts{' '}
            <ModeBadge mode={r.mode} />
          </>
        }
      >
        <button
          className="btn secondary"
          disabled={!rows.length}
          onClick={() => csvExport(rows, compare ? 'standalone-options' : 'options', r.mode)}
        >
          <Download />
          Export CSV
        </button>
      </Title>
      {!compare && <Issues report={r} />}
      <section className="card stack">
        <div className="between wrap">
          <div className="segments big">
            <button aria-pressed={!compare} onClick={() => setCompare(false)}>
              Model picks
            </button>
            <button aria-pressed={compare} onClick={() => setCompare(true)}>
              Standalone tests
            </button>
          </div>
          <div className="filters">
            <select aria-label="Option type" value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="All">Calls & puts</option>
              <option value="CE">Calls</option>
              <option value="PE">Puts</option>
            </select>
            <select
              aria-label="Expiry series"
              value={series}
              onChange={(e) => setSeries(e.target.value)}
            >
              <option value="All">All expiries</option>
              <option value="W">Weekly</option>
              <option value="M">Monthly</option>
            </select>
            <select aria-label="Expiry day" value={expiry} onChange={(e) => setExpiry(e.target.value)}>
              <option value="All">All sessions</option>
              <option value="Yes">Expiry day</option>
              <option value="No">Non-expiry</option>
            </select>
          </div>
        </div>
        <p>
          {compare
            ? 'Three separate simulations, each with its own capital and risk limits. Their trades may overlap.'
            : 'One options account takes the highest eligible positive forecast. Strikes are classified at the decision and stay fixed until exit.'}
        </p>
      </section>
      {compare && buckets.some((b) => !!r.shadows[b].metrics.unresolved?.length) && (
        <Notice warn>
          At least one standalone test stopped with missing prices. Compare only complete runs.
        </Notice>
      )}
      {compare && buckets.some((b) => !!r.shadows[b].metrics.excluded?.length) && (
        <Notice warn>
          Standalone results use closed trades only. Exclusions across all sessions are shown for each
          test. Review Price gaps in Backtest before comparing results.
        </Notice>
      )}
      <div className="grid three">
        {buckets.map((b) => {
          const s = summarize(rows.filter((t) => t.bucket === b))
          const metric = r.shadows[b].metrics
          return (
            <section className="card m-card" key={b}>
              <div className="row">
                <span className="chip indigo">{b}</span>
                <h3>
                  {b === 'ATM' ? 'At the money' : b === 'ITM' ? 'In the money' : 'Out of the money'}
                </h3>
              </div>
              {compare && !!metric.excluded?.length && (
                <small>{num(metric.excluded.length)} excluded in this test</small>
              )}
              {compare && !!metric.unresolved?.length && <small>Trading stopped at a price gap</small>}
              <strong className={'bucket-total ' + colour(s.net)}>
                {s.n ? amount(s.net, true, true) : '—'}
              </strong>
              <div className="between">
                <Stat label="Trades" value={num(s.n)} />
                <Stat label="Win rate" value={pct(s.win)} />
                <Stat label="Avg. trade" value={amount(s.avg, true)} />
              </div>
            </section>
          )
        })}
      </div>
      <section className="card stack">
        <h2>Net P&L by strike and type</h2>
        {rows.length ? (
          <div className="bars">
            {groups.map((g) => {
              const s = summarize(g.rows)
              return (
                <div className="bar" key={g.label}>
                  <b>{g.label}</b>
                  <div>
                    <i
                      style={{
                        left: (s.net < 0 ? 50 + (50 * s.net) / max : 50) + '%',
                        width: (50 * Math.abs(s.net)) / max + '%',
                        background: s.net < 0 ? '#ed7a70' : '#0a9b7c',
                      }}
                    />
                  </div>
                  <span className={colour(s.net)}>{s.n ? amount(s.net, false, true) : '—'}</span>
                </div>
              )
            })}
          </div>
        ) : (
          <Empty title="No trades for these filters" />
        )}
        <StatsTable groups={groups} />
      </section>
      {!compare && (
        <section className="card flush">
          <div className="card-head">
            <h2>Expiry breakdown</h2>
          </div>
          <StatsTable
            groups={['Weekly', 'Monthly'].flatMap((s, i) =>
              [true, false].map((e) => ({
                label: s + (e ? ' · Expiry day' : ' · Non-expiry'),
                rows: rows.filter((t) => t.expiry_day === e && t.series === (i ? 'M' : 'W')),
              })),
            )}
          />
        </section>
      )}
      <section className="card flush">
        <div className="card-head between">
          <h2>Recent option trades</h2>
          <button className="text-link" onClick={() => go('Journal')}>
            Journal <ArrowRight size={15} />
          </button>
        </div>
        <TradeTable rows={rows.slice(0, 5)} inspect={inspect} compact />
      </section>
    </>
  )
}
