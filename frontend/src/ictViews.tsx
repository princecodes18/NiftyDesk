import { FlaskConical } from 'lucide-react'
import { Notice, Stat, Title } from './common'
import { amount, dateLabel, Page, pct } from './types'
import { IctTools, setupOf } from './ict'
import { Provenance, StudyHeader } from './ictShared'
import { Breakdowns, Comparison, Scorecard, Stability } from './ictResults'
import { IctJournal } from './ictJournal'
import { IctReplay, lockStatus } from './ictReplay'
import { LockReview, StopReview, Method } from './premium'

function IctRisk(t: IctTools) {
  const r = t.report
  const { account, replay: p } = t.state.ict!
  const cfg = r.settings
  const rule = r.option_evaluation ? r.premium?.policies[account] : undefined
  const a = r.accounts[account]
  const locks = a?.curve.filter((row) => row.daily_lock) ?? []
  const reported = a?.curve.some((row) => row.daily_lock != null)
  return (
    <>
      <section className="card stack">
        <div className="between wrap">
          <h2>Saved study limits</h2>
          <span className="chip">Read only</span>
        </div>
        <div className="tiles">
          <Stat label="Starting capital" value={amount(cfg.capital, true)} />
          <Stat label="Planned loss per trade" value={amount(cfg.per_trade, true)} />
          <Stat label="Daily loss threshold" value={amount(cfg.daily_loss, true)} />
          <Stat label="Maximum lots" value={cfg.max_lots} />
        </div>
        <div className="tiles">
          <Stat
            label={rule ? 'Initial hard stop' : 'Premium stop'}
            value={pct(rule?.hard_pct ?? cfg.option_stop_pct)}
          />
          <Stat
            label="Slippage per fill"
            value={(a?.slippage_ticks ?? cfg.slippage_ticks) + ' ticks'}
          />
          <Stat label="Brokerage per order" value={amount(cfg.brokerage, true)} />
          <Stat label="Exit cutoff · IST" value={cfg.cutoff} />
        </div>
        <p>
          {cfg.include_expiry ? 'Includes' : 'Excludes'} expiry day ·{' '}
          {setupOf(account) === 'ranked'
            ? 'Ranked reference · ' +
              cfg.strike_steps +
              ' strikes each side · Minimum edge ' +
              amount(cfg.min_edge, true)
            : account === 'cash'
              ? 'No positions in the cash reference'
              : 'ATM entries only · One position at a time'}
          . Session cutoffs can be earlier on short days.
        </p>
        {rule && (
          <>
            <div className="tiles">
              <Stat
                label="Premium close stop"
                value={rule.close_pct === null ? 'Off' : pct(rule.close_pct)}
              />
              <Stat
                label="Day profit lock"
                value={rule.lock ? amount(rule.daily_target, true) : 'Off'}
              />
              <Stat label="Trades with a trail" value={a.trailed} />
              <Stat label="Partial sales" value={a.scaled} />
            </div>
            <Method policy={rule} />
            {a.lot_counts && Object.keys(a.lot_counts).length > 0 && (
              <p>
                Closed trades by size ·{' '}
                {Object.entries(a.lot_counts)
                  .map(([lots, count]) => lots + ' lot' + (lots === '1' ? '' : 's') + ' × ' + count)
                  .join(' · ')}
              </p>
            )}
          </>
        )}
        <Notice>
          These settings apply only to the saved study. To test changes, start a new run in Backtest.
          Global settings and the paper account are separate.
        </Notice>
        <Provenance t={t} />
      </section>
      <LockReview t={t} />
      <section className="card stack">
        <h2>Loss locks and exposure</h2>
        <div className="tiles">
          <Stat label="Saved daily locks" value={reported ? locks.length : '—'} />
          <Stat label="Unresolved positions" value={a?.unresolved.length ?? '—'} />
          <Stat label="ICT replay" value={p ? lockStatus(p) : 'Idle'} />
          <Stat label="Replay status" value={p ? p.time + ' · ' + p.status : '—'} />
        </div>
        {!!locks.length && (
          <details>
            <summary>Dates with a daily lock</summary>
            <p>{locks.map((row) => dateLabel(row.date)).join(' · ')}</p>
          </details>
        )}
        {!reported && <p>Daily lock counts are available only for ICT option accounts.</p>}
        <p>
          Calls and puts share one daily limit within an account. An unresolved exposure blocks
          subsequent entries. Price gaps, slippage and costs can push actual simulated losses beyond
          planned limits.
        </p>
      </section>
    </>
  )
}

const descriptions = {
  Overview: 'Selected ICT study and account results',
  Options: 'Option fills, execution costs and monthly stability',
  Journal: 'Filtered fills and dated decisions',
  Signals: 'Historical session clock · India Standard Time',
  Risk: 'Effective settings and entry locks',
}
export function IctView({ page, ...t }: IctTools & { page: Exclude<Page, 'Backtest'> }) {
  return (
    <>
      <Title title={page} sub={descriptions[page]}>
        <button className="btn secondary" onClick={() => t.go('Backtest')}>
          <FlaskConical /> Backtest
        </button>
      </Title>
      <StudyHeader t={t} journal={page === 'Journal'} clock={page === 'Signals'} />
      {page === 'Journal' ? (
        <IctJournal {...t} />
      ) : page === 'Signals' ? (
        <IctReplay {...t} />
      ) : page === 'Risk' ? (
        <IctRisk {...t} />
      ) : (
        <>
          <Scorecard t={t} />
          <LockReview t={t} />
          <StopReview t={t} />
          <Breakdowns t={t} />
          {page === 'Overview' && <Comparison t={t} />}
          <Stability t={t} />
        </>
      )}
    </>
  )
}
