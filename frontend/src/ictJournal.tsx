import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, Download, Play } from 'lucide-react'
import { amount, api, colour, dateLabel, longSource, num, Run, Trade } from './types'
import { Empty, Notice, TradeTable } from './common'
import { IctTools, setupOf, shortId, shortName, Trace } from './ict'
import { AccountPicker, DateOptions, Unresolved, useStudyDate } from './ictShared'
import { Closed, Decisions, Timeline } from './ictTimeline'
import { CaseNote } from './premium'
import { PremiumPath } from './premiumPath'

type Page = {
  run_id: string
  account: string
  count: number
  net: number
  fees: number
  rows: Trade[]
}
const size = 20

// Key results to the complete request. A late response must never be shown under new filters.
function useRead<T>(path: string): { value?: T; error?: string } {
  const [data, save] = useState<{ path: string; value?: T; error?: string }>()
  useEffect(() => {
    if (!path) return
    let current = true
    api<T>(path)
      .then((value) => {
        if (current) save({ path, value })
      })
      .catch((error) => {
        if (current) save({ path, error: error.message })
      })
    return () => {
      current = false
    }
  }, [path])
  return data?.path === path ? data : {}
}

function TraceView({ t, day, choose }: { t: IctTools; day: string; choose: (v: string) => void }) {
  const { report: r, state, inspect } = t
  const { account, can_replay } = state.ict!
  const { value: trace, error } = useRead<Trace>(
    'ict/trace?' + new URLSearchParams({ run_id: r.id, account, day }),
  )
  const stops = r.accounts[account]?.stop_review?.rows.filter((x) => x.date === day)
  const lock = r.accounts[account]?.lock_review?.rows.find((x) => x.date === day)
  const coverage = r.coverage.find((c) => c.date === day)!
  const hiddenModel =
    setupOf(account) === 'ranked' &&
    r.folds.some((f) => !f.trained && f.test_start <= day && day <= f.test_end)
  return (
    <>
      <section className="card stack" aria-label="Dated decision trace">
        <div className="between wrap">
          <div>
            <h2>Decision trace</h2>
            <p>
              All activity for this session, including rejections. Journal filters apply only to the
              trade list and CSV.
            </p>
          </div>
          <div className="row wrap ict-date">
            <select value={day} aria-label="Trace date" onChange={(e) => choose(e.target.value)}>
              <DateOptions r={r} account={account} />
            </select>
            {can_replay && (
              <button
                className="btn secondary"
                onClick={() => {
                  choose(day)
                  t.go('Signals')
                }}
              >
                <Play /> Replay date
              </button>
            )}
          </div>
        </div>
        {error ? (
          <Notice warn>{error}</Notice>
        ) : !trace ? (
          <p>Loading saved decisions…</p>
        ) : (
          <>
            <div className="between wrap ict-trace-heading">
              <h3>
                {dateLabel(day)} · {coverage.holdout ? 'Holdout' : 'Evaluation'}
              </h3>
              <div className="row wrap">
                <small>
                  Priced minutes · Index {coverage.priced.INDEX} · CE {coverage.priced.CE} · PE{' '}
                  {coverage.priced.PE}
                </small>
                {trace.closing && (
                  <b>Closing equity {amount(hiddenModel ? null : trace.closing.equity, true)}</b>
                )}
              </div>
            </div>
            {hiddenModel && (
              <Notice warn>The ranked reference had no trained model for this session.</Notice>
            )}
            {trace.closing?.daily_lock && (
              <Notice warn>The shared daily loss lock was triggered.</Notice>
            )}
            <Unresolved rows={trace.unresolved} />
            {lock && (
              <Notice>
                Daily profit lock · {lock.time} IST · Observed net{' '}
                {amount(lock.observed_net, true, true)}. Final day {amount(lock.final_net, true, true)}.
                Without the lock {amount(lock.unlocked_net, true, true)}.
              </Notice>
            )}
            {!!trace.decisions.length && <Decisions rows={trace.decisions} />}
            {!!trace.trades.length && <Closed trades={trace.trades} inspect={inspect} />}
            {!!stops?.length && (
              <div className="stack slim premium-method">
                <h3>Stop review · Hypothetical spot exit only</h3>
                {stops.map((row) => (
                  <CaseNote key={row.entry_time} row={row} />
                ))}
              </div>
            )}
            {!trace.trades.length && (
              <p>
                {!r.option_evaluation
                  ? 'Index only · No fills evaluated.'
                  : trace.unresolved.length
                    ? 'No closed trades. Unpriced exposure remains open.'
                    : 'No closed trades for this date.'}{' '}
                {can_replay && !trace.decisions.length && 'No option entry decision was issued.'}
              </p>
            )}
            {!can_replay && <p>Reference account · ICT event traces belong to the four ICT setups.</p>}
          </>
        )}
      </section>
      {r.premium && trace && trace.trades.length > 0 && (
        <PremiumPath key={r.id + account + day} run={r.id} account={account} trades={trace.trades} />
      )}
      {can_replay && trace && <Timeline key={day} events={trace.events} />}
    </>
  )
}

export function IctJournal(t: IctTools) {
  const { state, report: r, busy, send, inspect } = t
  const { account } = state.ict!
  const [day, choose] = useStudyDate(t)
  const [filters, setFilters] = useState({
    day: '',
    kind: '',
    result: '',
    phase: '',
  })
  const [offset, setOffset] = useState(0)
  const { value: runs, error: runError } = useRead<Run[]>('runs')
  const query = new URLSearchParams({
    run_id: r.id,
    account,
    setup: setupOf(account),
  })
  for (const [k, v] of Object.entries(filters)) if (v) query.set(k, v)
  const { value: data, error } = useRead<Page>(
    r.option_evaluation
      ? 'ict/journal?' + query.toString() + '&limit=' + size + '&offset=' + offset
      : '',
  )
  const update = (k: keyof typeof filters, v: string) => {
    setOffset(0)
    setFilters({ ...filters, [k]: v })
    if (k === 'day' && v) choose(v)
  }
  return (
    <>
      <section className="card stack" aria-label="Journal filters">
        <div className="between wrap">
          <div>
            <h2>{r.option_evaluation ? 'Closed trades' : 'Study selection'}</h2>
            <p>Changing the study or account updates all views.</p>
          </div>
          {data && (
            <a className="btn secondary" href={'/api/ict/trades.csv?' + query.toString()} download>
              <Download />
              Export filtered CSV
            </a>
          )}
        </div>
        {runError && <Notice warn>{runError}</Notice>}
        <div className="ict-filters">
          <label>
            Run
            <select
              aria-label="Run"
              value={r.id}
              disabled={busy}
              onChange={(e) => send('select', { id: e.target.value })}
            >
              {runs?.map((run) => (
                <option key={run.id} value={run.id}>
                  {shortId(run.id)} · {shortName(run.strategy)} · {longSource(run.source)}
                </option>
              ))}
            </select>
          </label>
          <AccountPicker t={t} separate />
        </div>
        {r.option_evaluation && (
          <>
            <div className="ict-filters">
              <label>
                Trade date
                <select
                  aria-label="Trade date"
                  value={filters.day}
                  onChange={(e) => update('day', e.target.value)}
                >
                  <option value="">All dates</option>
                  {[...r.test_dates].reverse().map((d) => (
                    <option value={d} key={d}>
                      {dateLabel(d)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Option
                <select
                  aria-label="Option"
                  value={filters.kind}
                  onChange={(e) => update('kind', e.target.value)}
                >
                  <option value="">Calls and puts</option>
                  <option value="CE">CE · Calls</option>
                  <option value="PE">PE · Puts</option>
                </select>
              </label>
              <label>
                Result
                <select
                  aria-label="Result"
                  value={filters.result}
                  onChange={(e) => update('result', e.target.value)}
                >
                  <option value="">All results</option>
                  <option value="win">Win</option>
                  <option value="loss">Loss</option>
                  <option value="flat">Flat</option>
                </select>
              </label>
              {r.full_chronology && (
                <label>
                  Phase
                  <select
                    aria-label="Phase"
                    value={filters.phase}
                    onChange={(e) => update('phase', e.target.value)}
                  >
                    <option value="">All phases</option>
                    <option value="prior">Before holdout</option>
                    <option value="holdout">Holdout</option>
                  </select>
                </label>
              )}
            </div>
            {error ? (
              <Notice warn>{error}</Notice>
            ) : !data ? (
              <p>Loading journal…</p>
            ) : data.count ? (
              <>
                <div className="row wrap">
                  <b>{num(data.count)} closed</b>
                  <span className={colour(data.net)}>Net {amount(data.net, true, true)}</span>
                  <span>Fees {amount(data.fees, true)}</span>
                </div>
                <TradeTable
                  rows={data.rows}
                  inspect={(trade) => {
                    choose(trade.date)
                    inspect(trade)
                  }}
                />
                {data.count > size && (
                  <div className="between wrap pager">
                    <span>
                      {offset + 1}–{Math.min(offset + size, data.count)} of {num(data.count)}
                    </span>
                    <div className="row">
                      <button
                        className="btn secondary"
                        disabled={!offset}
                        onClick={() => setOffset(offset - size)}
                      >
                        <ChevronLeft /> Previous
                      </button>
                      <button
                        className="btn secondary"
                        disabled={offset + size >= data.count}
                        onClick={() => setOffset(offset + size)}
                      >
                        Next <ChevronRight />
                      </button>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <Empty
                title="No matching trades"
                text="Inspect the full decision trace below, including sessions with no fills."
              />
            )}
          </>
        )}
      </section>
      <TraceView t={t} day={day} choose={choose} />
    </>
  )
}
