import { memo, useState } from 'react'
import { AlertTriangle, FlaskConical } from 'lucide-react'
import { amount, dateLabel, Gap, longSource, num } from './types'
import {
  accountName,
  classification,
  executionLabel,
  IctReport,
  IctTools,
  setupOf,
  setupTitle,
  shortId,
  strategies,
  variant,
} from './ict'
import { Notice } from './common'

const reasons: Record<string, string> = {
  SIGNALS_REQUESTED: 'You requested index diagnostics only.',
  CONTRACTS_NOT_VERIFIED: 'Exact-contract history was not verified for this run.',
  FEWER_THAN_SIX_DATES: 'Fewer than six dates are available.',
  NO_PRICED_OPTIONS: 'No priced options were found on the evaluation dates.',
  NO_ELIGIBLE_TEST_SESSION: 'No evaluation date has a valid opening and sufficient prior history.',
}

export function AccountPicker({ t, separate = false }: { t: IctTools; separate?: boolean }) {
  const { report: r, state, busy, send } = t
  const key = state.ict!.account
  const keys = Object.keys(r.option_evaluation ? r.accounts : r.diagnostics)
  const groups = [...new Set(keys.map(setupOf))]
  const select = (account: string) => send('select', { id: r.id, account })
  const setup = setupOf(key)
  const variants = separate ? keys.filter((k) => setupOf(k) === setup) : keys
  return (
    <>
      {(separate || !r.option_evaluation) && (
        <label>
          Setup
          <select
            value={setup}
            aria-label="Setup"
            disabled={busy || groups.length === 1}
            onChange={(e) => select(e.target.value)}
          >
            {groups.map((k) => (
              <option key={k} value={k}>
                {setupTitle(k)}
              </option>
            ))}
          </select>
        </label>
      )}
      {r.option_evaluation && (
        <label>
          Account
          <select
            value={key}
            aria-label="Account"
            disabled={busy || variants.length === 1}
            onChange={(e) => select(e.target.value)}
          >
            {r.premium
              ? [false, true].map((stressed) => (
                  <optgroup key={String(stressed)} label={stressed ? '2× slippage' : 'Base slippage'}>
                    {variants
                      .filter((k) => k.endsWith('.2x') === stressed)
                      .map((k) => (
                        <option key={k} value={k}>
                          {executionLabel(k)}
                          {stressed ? ' · 2×' : ''}
                        </option>
                      ))}
                  </optgroup>
                ))
              : separate
                ? variants.map((k) => (
                    <option key={k} value={k}>
                      {variant(k)}
                    </option>
                  ))
                : groups.map((g) => (
                    <optgroup key={g} label={setupTitle(g)}>
                      {keys
                        .filter((k) => setupOf(k) === g)
                        .map((k) => (
                          <option key={k} value={k}>
                            {accountName(k)}
                          </option>
                        ))}
                    </optgroup>
                  ))}
          </select>
        </label>
      )}
    </>
  )
}

export function StudyHeader({
  t,
  journal = false,
  clock = false,
}: {
  t: IctTools
  journal?: boolean
  clock?: boolean
}) {
  const { report: r, state } = t
  const key = state.ict!.account
  const setup = setupOf(key)
  const family = r.premium ? 'Long CE or PE' : classification[setup as keyof typeof classification]
  const a = r.accounts[key]
  return (
    <section className="card stack slim ict-header" aria-label="Selected study">
      <div className="between wrap">
        <div className="stack slim">
          <div className="row wrap">
            <span className="chip indigo">
              <FlaskConical size={14} /> ICT {r.version}
            </span>
            <small>
              {r.premium
                ? 'Premium study ' + r.premium.version
                : r.strategy === 'compare'
                  ? 'Comparison'
                  : r.strategy === 'diagnose'
                    ? 'Index diagnostics'
                    : 'Single setup'}{' '}
              · Run {shortId(r.id)}
            </small>
            <span className={'chip ' + (r.custom_settings ? 'amber' : '')}>
              {r.custom_settings ? 'Custom settings' : 'Frozen settings'}
            </span>
          </div>
          <div>
            <h2>{setupTitle(key)}</h2>
            <p>
              {family ? family + ' · ' : ''}
              {r.option_evaluation ? variant(key) : 'Index only'} · {longSource(r.source)} ·{' '}
              {dateLabel(r.first)} – {dateLabel(r.last)}
            </p>
          </div>
        </div>
        {!journal && (
          <div className="ict-picker">
            <AccountPicker t={t} />
          </div>
        )}
      </div>
      <div className="row wrap ict-status">
        {r.synthetic ? (
          <span className="ict-warning">
            <AlertTriangle size={15} /> Synthetic data · Software tests only. No evidence of real
            returns.
          </span>
        ) : (
          <span>
            Local history · {r.verified_contracts ? 'User-verified contracts' : 'Unverified contracts'}
          </span>
        )}
        {r.full_chronology ? (
          <span className="chip indigo">{r.folds.at(-1)?.sessions} holdout sessions</span>
        ) : (
          <span className="chip amber">Exploratory · No separate holdout</span>
        )}
        {!clock && a?.all.small_sample && key !== 'cash' && (
          <span className="chip amber">Small sample · {a.all.closed} closed</span>
        )}
      </div>
      {!r.option_evaluation && (
        <Notice>
          {reasons[r.status] || 'Index diagnostics only.'} Option performance is withheld. Inspect
          events in Journal or replay the index in Signals.
          {r.status === 'NO_ELIGIBLE_TEST_SESSION' && r.coverage.some((d) => !d.index_complete) && (
            <>
              {' '}
              Check three complete prior index sessions and the declared end time. If the last candle
              starts at 15:29 IST, the exclusive session close is 15:30. The trading cutoff is separate.
            </>
          )}
        </Notice>
      )}
      {!clock && a && a.all.untrained_sessions > 0 && (
        <Notice warn>
          Ranked model unavailable on {a.all.untrained_sessions} sessions. Returns are withheld for
          affected periods.
        </Notice>
      )}
      {!clock && !!a?.unresolved.length && <Unresolved rows={a.unresolved} />}
    </section>
  )
}

export function Unresolved({ rows }: { rows: Gap[] }) {
  return rows.length ? (
    <Notice warn>
      <b>Incomplete · Entries blocked.</b> The open exposure has no reliable valuation. Equity and total
      return are unknown.
      {rows.map((u, i) => (
        <div key={i}>
          {dateLabel(u.date)} · {u.symbol} · Entered {u.time} IST
          {u.entry != null && ' at ' + amount(u.entry, true)}
          {u.gap_time && ' · Missing price at ' + u.gap_time + ' IST'}
          {u.reason && ' · ' + u.reason}
          {u.partial &&
            ' · Sold ' +
              u.partial.qty +
              ' units earlier at ' +
              amount(u.partial.exit, true) +
              ' (slice net ' +
              amount(u.partial.net, true, true) +
              ')'}
        </div>
      ))}
    </Notice>
  ) : null
}

export function useStudyDate(t: IctTools) {
  const { report: r, state } = t
  const key = 'ict.date.' + r.id + '.' + state.ict!.account
  const [day, setDay] = useState(() => {
    const saved = sessionStorage.getItem(key)
    return saved && r.test_dates.includes(saved)
      ? saved
      : (state.ict!.replay?.date ?? r.test_dates.at(-1)!)
  })
  return [
    day,
    (iso: string) => {
      sessionStorage.setItem(key, iso)
      setDay(iso)
    },
  ] as const
}

export const DateOptions = memo(function DateOptions({
  r,
  account,
  clock = false,
}: {
  r: IctReport
  account: string
  clock?: boolean
}) {
  const diag = r.diagnostics[setupOf(account)]
  const start = r.full_chronology ? r.folds.at(-1)?.test_start : null
  return (
    <>
      {[...r.test_dates].reverse().map((d) => {
        const counts = diag?.days[d]
        return (
          <option key={d} value={d}>
            {dateLabel(d)}
            {start && d >= start ? ' · Holdout' : ''}
            {!clock && counts
              ? ' · ' +
                num(counts.signals) +
                (counts.signals === 1 ? ' signal · ' : ' signals · ') +
                num(counts.rejections) +
                ' rejected'
              : ''}
          </option>
        )
      })}
    </>
  )
})

export function Provenance({ t }: { t: IctTools }) {
  const { report: r, state } = t
  const key = state.ict!.account
  return (
    <details className="ict-provenance">
      <summary>Saved inputs and fingerprints</summary>
      <div className="facts">
        <span>
          Study
          <b>
            {strategies[r.strategy]} · {r.id}
          </b>
        </span>
        <span>
          Created · IST<b>{r.created_at.slice(0, 19).replace('T', ' ')}</b>
        </span>
        <span>
          Requested
          <b>
            {r.start} – {r.end}
          </b>
        </span>
        <span>
          Source<b>{r.input_source}</b>
        </span>
        {Object.entries({
          Inputs: r.input_hash,
          'Session snapshots': r.snapshot_hash,
          'V1 rules': r.freeze_hash,
          ...(r.premium ? { 'Execution rules': r.premium.policies_hash } : {}),
          ...(r.accounts[key]?.policy_hash ? { 'Selected policy': r.accounts[key].policy_hash! } : {}),
          Settings: r.settings_hash,
          Configuration: r.accounts[key]?.config_hash ?? r.setup_hashes[setupOf(key)],
        }).map(([label, value]) => (
          <span key={label}>
            {label}
            <code>{value}</code>
          </span>
        ))}
      </div>
    </details>
  )
}
