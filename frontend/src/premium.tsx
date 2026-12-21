import { Download } from 'lucide-react'
import { Stat } from './common'
import { amount, colour, dateLabel, num, pct, price } from './types'
import { executionLabel, IctTools, PremiumRule, StopCase } from './ict'

const money = (n?: number | null) => amount(n, true, true)
const timing = {
  same_minute: 'Same minute',
  premium_first: 'Premium first',
  spot_first: 'Spot first',
  unknown: 'Unknown',
}

function Inspect({ t, date }: { t: IctTools; date: string }) {
  return (
    <button
      className="text-link"
      onClick={() => {
        sessionStorage.setItem('ict.date.' + t.report.id + '.' + t.state.ict!.account, date)
        t.go('Journal')
      }}
    >
      {dateLabel(date)}
    </button>
  )
}

function DownloadReview({ t, kind }: { t: IctTools; kind: 'stops' | 'locks' }) {
  const params = new URLSearchParams({
    run_id: t.report.id,
    account: t.state.ict!.account,
    kind,
  })
  return (
    <a className="btn secondary" href={'/api/ict/review.csv?' + params} download>
      <Download /> {kind === 'locks' ? 'Day locks CSV' : 'Stop review CSV'}
    </a>
  )
}

export function Method({ policy: p }: { policy: PremiumRule }) {
  return (
    <div className="stack slim premium-method">
      <p>
        <b>Entry · </b>
        {p.confirm
          ? 'Freeze the ATM strike at the FVG return. Wait one complete minute for the same option to close above its return-candle high. '
          : 'Buy the frozen ATM contract at the next eligible open. '}
        {p.confirm &&
          (p.premium_only
            ? 'Spot must stay within its original levels. '
            : 'Spot must also close in the trade direction within the original levels. ')}
        {p.confirm && 'Buy at the following eligible open, or skip the setup.'}
      </p>
      <p>
        <b>Exit · </b>
        {p.on_close
          ? 'A ' +
            pct(p.close_pct) +
            ' loss at a completed premium close schedules an exit at the next open. Size at the ' +
            pct(p.hard_pct) +
            ' hard stop.'
          : 'Initial hard stop at a ' + pct(p.hard_pct) + ' premium loss.'}
        {p.trail &&
          ' At a gain of half the initial stop distance, trail by that distance below the highest completed option close. The stop only moves up.'}
        {p.partial &&
          ' At activation, sell half the lots rounded down once if the next open remains profitable after costs. One lot stays whole.'}
        {p.runner
          ? ' Continue after the spot target. Invalidation and the session cutoff still close the trade.'
          : ' Spot invalidation, the target and the session cutoff remain active.'}
      </p>
    </div>
  )
}

export function Goal({ t }: { t: IctTools }) {
  const r = t.report
  const key = t.state.ict!.account
  const a = r.accounts[key]
  if (!r.premium || !a) return null
  const p = r.premium.policies[key]
  const g = a.goal
  const s = a.sampling
  return (
    <div className="premium-goal stack slim">
      <div className="between wrap">
        <b>
          {executionLabel(key)} · {r.settings.max_lots} lot cap
        </b>
        {g ? (
          <span className={'chip ' + (g.met ? 'green' : 'amber')}>
            {r.premium.goal_pct}% annual goal {g.met ? 'met in sample' : 'missed'}
          </span>
        ) : (
          <span className="chip">Annual goal unscored</span>
        )}
      </div>
      {g ? (
        <p>
          Net return {pct(a.all.metrics?.return_pct, true)} · {amount(Math.abs(g.difference), true)}{' '}
          {g.met ? 'above' : 'below'} the {amount(g.target)} target. A single historical year cannot
          establish future returns.
        </p>
      ) : (
        <p>
          The 30% goal is scored only on a complete year of eligible local evaluation dates with priced
          positions and a separate holdout.
        </p>
      )}
      <details>
        <summary>Execution rules{s ? ' and sampling uncertainty' : ''}</summary>
        <Method policy={p} />
        {s && (
          <p>
            Resampling {s.block_sessions}-session blocks {num(s.draws)} times gives a middle 95% net
            range of {money(s.net[0])} to {money(s.net[1])}.
            {s.vs_native &&
              key !== 'raid' &&
              key !== 'raid.2x' &&
              ' The paired difference versus original V1 ranges from ' +
                money(s.vs_native[0]) +
                ' to ' +
                money(s.vs_native[1]) +
                '.'}{' '}
            This includes idle dates and reflects only this history. Testing many versions can inflate
            apparent performance.
          </p>
        )}
      </details>
    </div>
  )
}

export function LockReview({ t }: { t: IctTools }) {
  const r = t.report
  const key = t.state.ict!.account
  const a = r.accounts[key]
  if (!r.premium || !a) return null
  const p = r.premium.policies[key]
  const v = a.lock_review
  if (!v)
    return (
      <section className="card stack slim">
        <h2>Daily profit lock · Off</h2>
        <p>
          This comparison has no profit target. Choose an account labelled “day lock” to stop new
          entries at {amount(r.premium.target, true)} net for the session. The daily loss rule applies
          to every account.
        </p>
      </section>
    )
  return (
    <section className="card stack" aria-label="Daily profit lock">
      <div className="between wrap">
        <div>
          <h2>Daily profit lock · {amount(p.daily_target, true)}</h2>
          <p>Compared with {executionLabel(v.peer)} at the same costs and risk limits.</p>
        </div>
        {v.rows.length > 0 && <DownloadReview t={t} kind="locks" />}
      </div>
      <div className="tiles">
        <Stat label="Days locked" value={v.triggered} />
        <Stat label="Later signals blocked" value={v.skipped} />
        <Stat label="Net change" value={money(v.net_change)} cls={colour(v.net_change)} />
        <Stat
          label="Drawdown change"
          value={money(v.drawdown_change)}
          cls={colour(-(v.drawdown_change ?? 0))}
        />
      </div>
      <p>
        Realized sales and each completed minute’s net liquidation value count after costs. The lock
        closes any remaining lots at the next open and bars new entries through the session.{' '}
        {v.triggered
          ? v.shortfall +
            ' locked days settled below the trigger. A negative drawdown change means a smaller drawdown.'
          : 'The target did not trigger on any observed session.'}
      </p>
      {v.rows.length > 0 && (
        <details>
          <summary>Review triggers and final daily P&amp;L</summary>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Journal date</th>
                  <th>Trigger · IST</th>
                  <th>Basis</th>
                  <th>Observed</th>
                  <th>Locked net</th>
                  <th>Unlocked net</th>
                  <th>Difference</th>
                </tr>
              </thead>
              <tbody>
                {v.rows.map((row) => (
                  <tr key={row.date}>
                    <td>
                      <Inspect t={t} date={row.date} />
                    </td>
                    <td>{row.time}</td>
                    <td>{row.basis}</td>
                    <td>{money(row.observed_net)}</td>
                    <td>{money(row.final_net)}</td>
                    <td>{money(row.unlocked_net)}</td>
                    <td className={colour(row.difference)}>{money(row.difference)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  )
}

export function CaseNote({ row }: { row: StopCase }) {
  return (
    <p>
      <b>
        {timing[row.timing]} · {row.stop_time} IST
      </b>{' '}
      · Spot range {price(row.spot_low)} – {price(row.spot_high)} points · Protection{' '}
      {price(row.protection)} · Target {price(row.target)}.{' '}
      {row.later_net == null
        ? row.reason + '. No later P&L attributed.'
        : 'A hypothetical spot exit at ' +
          row.later_time +
          ' (' +
          row.reason +
          ') would have returned ' +
          money(row.later_net) +
          ' net, a change of ' +
          money(row.difference) +
          '.'}
    </p>
  )
}

export function StopReview({ t }: { t: IctTools }) {
  const r = t.report
  const a = r.accounts[t.state.ict!.account]
  const v = a?.stop_review
  if (!v) return null
  return (
    <section className="card stack" aria-label="Premium stops versus spot">
      <div className="between wrap">
        <div>
          <h2>Premium stops versus spot</h2>
          <p>Initial hard stops only · Trailing and close-based exits are separate.</p>
        </div>
        {v.stops > 0 && <DownloadReview t={t} kind="stops" />}
      </div>
      <div className="tiles">
        <Stat label="Initial stops" value={v.stops} />
        <Stat label="Premium first" value={v.early} />
        <Stat label="Same minute" value={v.overlap} />
        <Stat label="Would turn profitable" value={v.recovered} />
      </div>
      <p>
        {v.early > 0
          ? 'Of ' +
            v.early +
            ' early stops, waiting for spot would have improved ' +
            v.improved +
            ' and worsened ' +
            v.worse +
            '. ' +
            v.missing_later +
            ' later prices were unavailable. '
          : 'No clear premium-first stops in the priced trades. '}
        {v.unknown > 0 && v.unknown + ' stops have missing spot data. '}
        {v.spot_first > 0 && v.spot_first + ' came after the spot target. '}
        The hypothetical exit keeps the same contract and quantity through a spot exit or cutoff without
        a premium or daily stop. It never changes account P&amp;L. One-minute candles cannot resolve the
        order of simultaneous touches.
      </p>
      {v.stops > 0 && (
        <details>
          <summary>Inspect stopped trades</summary>
          <div className="scroll log">
            <table>
              <thead>
                <tr>
                  <th>Journal date</th>
                  <th>Contract</th>
                  <th>Stop · IST</th>
                  <th>Sequence</th>
                  <th>Actual net</th>
                  <th>Hypothetical net</th>
                  <th>Difference</th>
                  <th>Reason</th>
                </tr>
              </thead>
              <tbody>
                {v.rows.map((row) => (
                  <tr key={row.date + row.entry_time}>
                    <td>
                      <Inspect t={t} date={row.date} />
                    </td>
                    <td>{row.contract}</td>
                    <td>{row.stop_time}</td>
                    <td>{timing[row.timing]}</td>
                    <td>{money(row.actual_net)}</td>
                    <td>{money(row.later_net)}</td>
                    <td className={colour(row.difference)}>{money(row.difference)}</td>
                    <td>{row.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  )
}

export function PremiumComparison({ t }: { t: IctTools }) {
  const { report: r, state, busy, send } = t
  const key = state.ict!.account
  const keys = Object.keys(r.accounts).filter((k) => !k.endsWith('.2x'))
  const pick = (account: string) => send('select', { id: r.id, account })
  const selected = key.replace(/\.2x$/, '')
  const stressed = key.endsWith('.2x')
  return (
    <section className="card stack" aria-label="Option execution comparison">
      <div className="between wrap">
        <div>
          <h2>Same setup, different executions</h2>
          <p>
            {keys.length} rules · Each starts with {amount(r.settings.capital)} · Original ATM signal
            shared across accounts.
          </p>
        </div>
        <div className="segments" aria-label="Comparison slippage">
          {['Base fills', '2× slippage'].map((v, i) => (
            <button
              key={v}
              aria-pressed={Boolean(i) === stressed}
              disabled={busy}
              onClick={() => pick(selected + (i ? '.2x' : ''))}
            >
              {v}
            </button>
          ))}
        </div>
      </div>
      <p>
        Dual confirmation requires both spot follow-through and a premium breakout. Premium confirmation
        requires the breakout while spot holds its levels. The runner keeps the trail past the spot
        target.
      </p>
      <div className="scroll ict-comparison premium-compare">
        <table>
          <thead>
            <tr>
              <th>Execution</th>
              <th>Trades</th>
              <th>Net P&amp;L</th>
              <th>Return</th>
              <th>Max drawdown</th>
              <th>Holdout net</th>
              <th>Partial sales</th>
              <th>Days locked</th>
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => {
              const name = k + (stressed ? '.2x' : '')
              const a = r.accounts[name]
              const m = a.all.metrics
              return (
                <tr key={name} className={k === selected ? 'ict-selected' : ''}>
                  <td>
                    <button
                      className="ict-account-link"
                      disabled={busy || name === key}
                      aria-label={'Select ' + executionLabel(k)}
                      onClick={() => pick(name)}
                    >
                      {executionLabel(k)}
                      {(!m || k === r.premium?.primary) && (
                        <small>{!m ? 'Incomplete' : 'Main test'}</small>
                      )}
                    </button>
                  </td>
                  <td>{a.all.closed}</td>
                  <td className={'bold ' + colour(m?.net)}>{money(m?.net)}</td>
                  <td>{pct(m?.return_pct, true)}</td>
                  <td>{amount(m?.drawdown_inr, true)}</td>
                  <td className={colour(a.holdout?.metrics?.net)}>{money(a.holdout?.metrics?.net)}</td>
                  <td>{a.scaled}</td>
                  <td>{a.lock_review?.triggered ?? 'Off'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p>
        Every row is independent. Select a rule to inspect its results, stops and journal. The 2× test
        doubles adverse ticks per fill. Fewer than 30 closed trades is a small sample.
      </p>
    </section>
  )
}
