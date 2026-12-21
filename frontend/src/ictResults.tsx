import { memo, useState } from 'react'
import { ArrowRight, BookOpen, Play } from 'lucide-react'
import { Empty, Notice, Stat } from './common'
import { LineChart } from './charts'
import { amount, colour, dateLabel, decimal, num, pct } from './types'
import {
  accountName,
  IctReport,
  IctTools,
  Period,
  pretty,
  SessionCoverage,
  setupOf,
  shortName,
  total,
  variant,
} from './ict'
import { Provenance, StudyHeader } from './ictShared'
import { Goal, PremiumComparison, LockReview, StopReview } from './premium'

const sample = (p: Period, cash = false) =>
  p.status !== 'complete' ? pretty(p.status) : p.small_sample && !cash ? 'Small sample' : 'Complete'
const money = (value?: number | null) => amount(value, true, true)

export function Scorecard({ t }: { t: IctTools }) {
  const { report: r, state, go } = t
  const key = state.ict!.account
  const a = r.accounts[key]
  const p = a?.all
  const m = p?.metrics
  const diag = r.diagnostics[setupOf(key)]
  const curve = a?.curve.filter((c) => !c.incomplete && c.equity != null) ?? []
  const holdout = a?.holdout
  const warning = r.test_dates.length - r.eligible_sessions
  const partial = r.coverage.filter(issue).length
  return (
    <section className="card stack ict-score" aria-label="Account results">
      <div className="between wrap">
        <div>
          <h2>{a ? 'Account performance' : 'Index diagnostics'}</h2>
          <p>
            {dateLabel(r.test_dates[0])} – {dateLabel(r.test_dates.at(-1)!)} ·{' '}
            {num(r.eligible_sessions)} of {num(r.test_dates.length)} eligible sessions
          </p>
        </div>
        <div className="row wrap">
          <button className="btn secondary" onClick={() => go('Journal')}>
            <BookOpen /> Journal
          </button>
          {state.ict!.can_replay && (
            <button className="btn primary" onClick={() => go('Signals')}>
              <Play /> Replay
            </button>
          )}
        </div>
      </div>
      {(warning > 0 || partial > 0) && (
        <Notice warn>
          {warning} evaluation sessions were ineligible at the open. {partial} source sessions have
          missing coverage or warnings. Review the session table in Backtest.
        </Notice>
      )}
      {a ? (
        <>
          <div className="tiles">
            <Stat label="Closing equity" value={amount(m?.equity, true)} />
            <Stat label="Net P&L" value={money(m?.net)} cls={colour(m?.net)} />
            <Stat label="Max drawdown" value={pct(m?.drawdown)} />
            <Stat
              label={holdout ? 'Holdout net P&L' : 'Return'}
              value={holdout ? money(holdout.metrics?.net) : pct(m?.return_pct, true)}
              cls={colour(holdout ? holdout.metrics?.net : m?.return_pct)}
            />
          </div>
          <Goal t={t} />
          {p.settled_only && (
            <Notice warn>
              Closed trades only · {money(p.settled_only.net)} subtotal. This excludes missing outcomes
              and cannot establish total returns.
            </Notice>
          )}
          {curve.length > 1 && !p.untrained_sessions && (
            <div className="stack slim">
              <div className="between wrap">
                <h3>Closing equity · INR</h3>
                <small>
                  {curve.length !== a.curve.length
                    ? 'Through ' + dateLabel(curve.at(-1)!.date) + ' · Incomplete'
                    : 'Starting capital ' + amount(r.settings.capital, true)}
                </small>
              </div>
              <LineChart
                x={curve.map((c) => c.date)}
                series={[
                  {
                    name: shortName(key),
                    color: '#078369',
                    values: curve.map((c) => c.equity!),
                  },
                ]}
                anchor={r.settings.capital}
              />
            </div>
          )}
          <div className="tiles">
            <Stat label="Signals" value={num(p.signals)} />
            <Stat
              label="Fills · CE / PE"
              value={num(p.fills) + ' · ' + num(p.CE) + ' / ' + num(p.PE)}
            />
            <Stat label="Closed trades" value={num(p.closed)} />
            <Stat label="Win rate" value={pct(m?.win_pct)} />
          </div>
          <div className="tiles">
            <Stat label="Gross P&L" value={money(m?.gross)} cls={colour(m?.gross)} />
            <Stat label="Fees" value={amount(m?.fees, true)} />
            <Stat label="Slippage in fills" value={amount(m?.slippage, true)} />
            <Stat label="Expectancy" value={money(m?.expectancy)} />
          </div>
          <div className="tiles">
            <Stat label="Profit factor" value={decimal(m?.profit_factor)} />
            <Stat label="Drawdown · INR" value={amount(m?.drawdown_inr, true)} />
            <Stat label="Return" value={pct(m?.return_pct, true)} />
            <Stat label="Sharpe" value={decimal(m?.sharpe)} />
          </div>
          <p>
            Slippage is embedded in fills. Fees are deducted from gross P&amp;L. A dash means a result
            is undefined or unavailable. Samples below 30 closures are small.
          </p>
          {!p.fills && key !== 'cash' && p.status === 'complete' && (
            <Notice>
              No trades ·{' '}
              {p.signals
                ? num(p.signals) +
                  (p.signals === 1
                    ? ' signal failed execution checks.'
                    : ' signals failed execution checks.')
                : 'No setup reached entry.'}
              {diag && ' ' + num(total(diag.rejections)) + ' setup rejections are recorded below.'}{' '}
              Inspect a date in Journal for the decision trace.
            </Notice>
          )}
        </>
      ) : (
        <div className="tiles">
          <Stat label="Index signals" value={num(total(diag.signals))} />
          <Stat label="Bullish · CE" value={num(diag.signals.CE ?? 0)} />
          <Stat label="Bearish · PE" value={num(diag.signals.PE ?? 0)} />
          <Stat label="Setup rejections" value={num(total(diag.rejections))} />
        </div>
      )}
    </section>
  )
}

function Reasons({ counts, empty }: { counts: Record<string, number>; empty: string }) {
  return Object.keys(counts).length ? (
    <div className="facts ict-reasons">
      {Object.entries(counts)
        .sort((a, b) => b[1] - a[1])
        .map(([k, v]) => (
          <span key={k}>
            {k}
            <b>{num(v)}</b>
          </span>
        ))}
    </div>
  ) : (
    <p>{empty}</p>
  )
}

export function Breakdowns({ t }: { t: IctTools }) {
  const { state, report: r } = t
  const key = state.ict!.account
  const a = r.accounts[key]
  const d = r.diagnostics[setupOf(key)]
  if (key === 'cash') return <Notice>Cash is the zero-return reference. It makes no entries.</Notice>
  return (
    <section className="card stack" aria-label="Decision counts">
      <div className="between wrap">
        <h2>Why setups stopped</h2>
        <button className="text-link row" onClick={() => t.go('Journal')}>
          Inspect a date <ArrowRight size={15} />
        </button>
      </div>
      <div className="grid two">
        {d && (
          <div className="stack slim">
            <h3>Index rejections · {num(total(d.rejections))}</h3>
            <Reasons counts={d.rejections} empty="No rejected index setups." />
            {r.full_chronology && (
              <details>
                <summary>
                  Holdout · {total(d.holdout_signals)} signals · {total(d.holdout_rejections)} rejected
                </summary>
                <Reasons counts={d.holdout_rejections} empty="No holdout rejections." />
              </details>
            )}
          </div>
        )}
        {a && (
          <div className="stack slim">
            <h3>Execution rejections · {num(total(a.all.rejected))}</h3>
            <Reasons counts={a.all.rejected} empty="No execution rejections." />
            {a.all.metrics && (
              <>
                <h3>Closed positions · {num(a.all.closed)}</h3>
                <Reasons counts={a.all.metrics.exits} empty="No exits recorded." />
              </>
            )}
          </div>
        )}
      </div>
      <p>
        Index rejections occur before a signal. Execution checks can reject a signal after it fires.
        Counts are events, so a session may have several.
      </p>
    </section>
  )
}

function PeriodTable({ rows, cash }: { rows: Array<[string, Period]>; cash: boolean }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Period</th>
            <th>Sessions</th>
            <th>Fills</th>
            <th>CE / PE</th>
            <th>Closed</th>
            <th>Win rate</th>
            <th>Max DD</th>
            <th>Fees</th>
            <th>Net P&amp;L</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, p]) => (
            <tr key={label}>
              <td className="bold">{label}</td>
              <td>{p.sessions}</td>
              <td>{p.fills}</td>
              <td>
                {p.CE} / {p.PE}
              </td>
              <td>{p.closed}</td>
              <td>{pct(p.metrics?.win_pct)}</td>
              <td>{pct(p.metrics?.drawdown)}</td>
              <td>{amount(p.metrics?.fees, true)}</td>
              <td className={'bold ' + colour(p.metrics?.net)}>{money(p.metrics?.net)}</td>
              <td>{sample(p, cash)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Stability({ t }: { t: IctTools }) {
  const key = t.state.ict!.account
  const accounts = t.report.accounts
  const a = accounts[key]
  if (!a) return null
  const periods: Array<[string, Period]> = [['All dates', a.all]]
  if (a.holdout && a.pre_holdout)
    periods.push(['Before holdout', a.pre_holdout], ['Holdout', a.holdout])
  const other = key.endsWith('.2x') ? key.slice(0, -3) : key + '.2x'
  const peer = accounts[other]
  if (peer) periods.push([key.endsWith('.2x') ? 'Base slippage' : '2× slippage', peer.all])
  return (
    <section className="card stack">
      <div>
        <h2>Chronology and costs</h2>
        <p>
          {a.holdout
            ? 'Holdout · ' + dateLabel(a.holdout.start) + ' – ' + dateLabel(a.holdout.end)
            : 'Exploratory run · No separate holdout'}{' '}
          · {a.slippage_ticks} slippage ticks per fill
        </p>
      </div>
      <PeriodTable rows={periods} cash={key === 'cash'} />
      {!peer && key !== 'cash' && (
        <p>
          Choose Compare ICT V1 in Backtest to measure the effect of doubled slippage on an independent
          account.
        </p>
      )}
      <div className="between wrap">
        <h3>Monthly stability</h3>
        <div className="row wrap">
          <span className="chip green">{a.positive_months} positive</span>
          <span className="chip red">{a.negative_months} negative</span>
          <span className="chip">{a.flat_months} flat</span>
          <span className="chip amber">{a.incomplete_months} incomplete</span>
        </div>
      </div>
      <PeriodTable rows={Object.entries(a.months)} cash={key === 'cash'} />
    </section>
  )
}

export function Comparison({ t }: { t: IctTools }) {
  const { report: r, state, busy, send } = t
  const accounts = Object.entries(r.accounts)
  if (accounts.length < 2) return null
  if (r.premium) return <PremiumComparison t={t} />
  return (
    <section className="card stack">
      <div>
        <h2>Independent accounts · {accounts.length}</h2>
        <p>
          Each starts with {amount(r.settings.capital)}. Select a setup name to inspect its account.
          Common exits use the same policy across setups. The 2× accounts double slippage per fill.
        </p>
      </div>
      <div className="scroll ict-comparison">
        <table>
          <thead>
            <tr>
              <th>Setup / policy</th>
              <th>Fills</th>
              <th>Closed</th>
              <th>Win rate</th>
              <th>Max DD</th>
              <th>Net P&amp;L</th>
              <th>Holdout trades</th>
              <th>Holdout net</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {accounts.map(([k, a]) => (
              <tr key={k} className={k === state.ict!.account ? 'ict-selected' : ''}>
                <td>
                  <button
                    className="ict-account-link"
                    aria-label={'Select ' + accountName(k)}
                    disabled={busy || k === state.ict!.account}
                    onClick={() => send('select', { id: r.id, account: k })}
                  >
                    {shortName(k)}
                    <small>{variant(k)}</small>
                  </button>
                </td>
                <td>{a.all.fills}</td>
                <td>{a.all.closed}</td>
                <td>{pct(a.all.metrics?.win_pct)}</td>
                <td>{pct(a.all.metrics?.drawdown)}</td>
                <td className={'bold ' + colour(a.all.metrics?.net)}>{money(a.all.metrics?.net)}</td>
                <td>{a.holdout?.closed ?? '—'}</td>
                <td className={colour(a.holdout?.metrics?.net)}>{money(a.holdout?.metrics?.net)}</td>
                <td>{sample(a.all, k === 'cash')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        {num(r.reconciled_account_sessions)} ICT account-sessions reconciled. Momentum, ranked breakout
        and cash are comparison references. No equity curves are combined.
      </p>
    </section>
  )
}

function issue(c: SessionCoverage) {
  return (
    !c.index_complete ||
    !c.has_open ||
    c.warnings > 0 ||
    (c.test && !c.eligible) ||
    c.priced.CE < c.expected ||
    c.priced.PE < c.expected
  )
}

const Coverage = memo(function Coverage({ r }: { r: IctReport }) {
  const [only, setOnly] = useState(false)
  const problems = r.coverage.filter(issue)
  const data = only ? problems : r.coverage
  return (
    <details>
      <summary>
        Session coverage · {problems.length} of {r.sessions} to review
      </summary>
      <div className="stack slim">
        <label className="check">
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Show
          sessions to review only
        </label>
        <p>
          Minutes priced up to the session cutoff. Options require positive volume. Coverage across all
          strikes does not guarantee a tradable held contract. Full index coverage runs through the last
          start-stamped minute before the declared session close.
        </p>
        {r.calendar_gaps_over_15_days.length > 0 && (
          <Notice warn>
            Calendar gaps over 15 days ·{' '}
            {r.calendar_gaps_over_15_days.map((v) => v.join(' – ')).join(', ')}
          </Notice>
        )}
        {data.length ? (
          <div className="scroll log">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Phase</th>
                  <th>Session close</th>
                  <th>Full index</th>
                  <th>Cutoff</th>
                  <th>Expected</th>
                  <th>Index</th>
                  <th>CE</th>
                  <th>PE</th>
                  <th>Warnings</th>
                  <th>Eligible at open</th>
                </tr>
              </thead>
              <tbody>
                {[...data].reverse().map((c) => (
                  <tr key={c.date}>
                    <td>{dateLabel(c.date)}</td>
                    <td>{c.holdout ? 'Holdout' : c.test ? 'Evaluation' : 'Prior'}</td>
                    <td>{c.session_close}</td>
                    <td>{c.index_complete ? 'Yes' : 'No'}</td>
                    <td>{c.cutoff}</td>
                    <td>{c.expected}</td>
                    <td>{c.priced.INDEX}</td>
                    <td>{c.priced.CE}</td>
                    <td>{c.priced.PE}</td>
                    <td>{c.warnings}</td>
                    <td>{c.eligible ? 'Yes' : 'No'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No missing coverage reported" />
        )}
      </div>
    </details>
  )
})

export function IctResults(t: IctTools) {
  const r = t.report
  return (
    <>
      <StudyHeader t={t} />
      <Scorecard t={t} />
      <Comparison t={t} />
      <LockReview t={t} />
      <StopReview t={t} />
      <Breakdowns t={t} />
      <section className="card stack">
        <div>
          <h2>Evaluation windows</h2>
          <p>
            {num(r.sessions)} source sessions · {num(r.test_dates.length)} evaluation dates · Three
            complete prior sessions required. Only the ranked reference fits a model.
          </p>
        </div>
        {!!r.folds.length && (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Prior dates through</th>
                  <th>Evaluation window</th>
                  <th>Sessions</th>
                  <th>Phase</th>
                  {r.strategy === 'compare' && <th>Ranked fit</th>}
                </tr>
              </thead>
              <tbody>
                {r.folds.map((f) => (
                  <tr key={f.test_start}>
                    <td>{dateLabel(f.train_end)}</td>
                    <td>
                      {dateLabel(f.test_start)} – {dateLabel(f.test_end)}
                    </td>
                    <td>{f.sessions}</td>
                    <td>
                      {f.holdout ? 'Holdout' : r.full_chronology ? 'Walk forward' : 'Exploratory'}
                    </td>
                    {r.strategy === 'compare' && (
                      <td>{f.trained ? num(f.ranked_train_rows!) + ' rows' : 'Unavailable'}</td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Coverage r={r} />
        <Provenance t={t} />
        <p>
          Open Risk to inspect the effective settings and locks. Repeated changes after viewing the
          holdout can overfit the sample.
        </p>
      </section>
    </>
  )
}
