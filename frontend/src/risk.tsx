import { useState } from 'react'
import { Check, Pause, Play, ShieldAlert, ShieldCheck, SlidersHorizontal, X } from 'lucide-react'
import { amount, colour, finished, Settings, Tools } from './types'
import { Notice, Title } from './common'

type NumberKey = Exclude<keyof Settings, 'cutoff' | 'include_expiry'>
const fields: [NumberKey, string, string, string][] = [
  ['capital', 'Starting capital', '₹', 'Shared by calls and puts'],
  ['per_trade', 'Planned loss per trade', '₹', 'Includes estimated exit costs'],
  ['daily_loss', 'Daily loss threshold', '₹', 'Includes open P&L'],
  ['max_lots', 'Maximum lots', 'lots', 'Whole lots only, up to 10'],
  ['option_stop_pct', 'Options stop', '%', 'From the premium paid'],
  ['slippage_ticks', 'Slippage per fill', 'ticks', 'Used on candle fills'],
  ['min_edge', 'Minimum predicted profit', '₹', 'Net of costs, per lot'],
  ['strike_steps', 'Strikes on each side', 'steps', '1 to 3 listed strikes from ATM'],
  ['brokerage', 'Brokerage per order', '₹', 'Per executed order'],
]
export function Limits({
  cfg,
  set,
  compact = false,
  ictOnly = false,
  separateLots = false,
}: {
  cfg: Settings
  set: (v: Settings) => void
  compact?: boolean
  ictOnly?: boolean
  separateLots?: boolean
}) {
  return (
    <div className={'fields ' + (compact ? 'compact' : '')}>
      {fields
        .filter(([k]) => !(separateLots && k === 'max_lots'))
        .filter(([k]) => !ictOnly || (k !== 'strike_steps' && k !== 'min_edge'))
        .map(([k, label, suffix, hint]) => (
          <label key={k}>
            {label}
            <span className="field-unit">
              <input
                type="number"
                inputMode="decimal"
                aria-label={label}
                min={
                  k === 'min_edge' || k === 'brokerage' || k === 'slippage_ticks'
                    ? 0
                    : ['max_lots', 'strike_steps'].includes(k)
                      ? 1
                      : 0.01
                }
                step={['max_lots', 'strike_steps', 'slippage_ticks'].includes(k) ? 1 : 'any'}
                max={k === 'max_lots' ? 10 : k === 'strike_steps' ? 3 : undefined}
                value={Number.isNaN(cfg[k]) ? '' : cfg[k]}
                onChange={(e) => set({ ...cfg, [k]: e.target.valueAsNumber })}
                required
              />
              <span>{suffix}</span>
            </span>
            {!compact && <small>{hint}</small>}
          </label>
        ))}
      <label>
        Exit cutoff · IST
        <input
          type="time"
          min="09:45"
          max="15:20"
          required
          value={cfg.cutoff}
          onChange={(e) => set({ ...cfg, cutoff: e.target.value })}
        />
        {!compact && <small>Entries stop 15 minutes earlier</small>}
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={cfg.include_expiry}
          onChange={(e) => set({ ...cfg, include_expiry: e.target.checked })}
        />
        Include expiry day
      </label>
    </div>
  )
}
export function Guards({ state: { paper: p }, control, busy }: Tools) {
  const idle = finished(p)
  const a = p?.books.Options
  const loss = Math.max(0, -(a?.total ?? 0))
  return (
    <section className="card stack">
      <div className="between">
        <h2>Session controls</h2>
        <ShieldCheck size={20} color="#087962" />
      </div>
      <div className="budget">
        <div className="between">
          <b>Daily loss</b>
          <span>
            {a?.blocked
              ? 'Locked'
              : a?.pending
                ? 'Exit pending'
                : a
                  ? amount(loss) + ' / ' + amount(p!.settings.daily_loss)
                  : 'Idle'}
          </span>
        </div>
        <div className="progress">
          <i
            style={{
              width: Math.min(100, (loss / (p?.settings.daily_loss ?? 1)) * 100) + '%',
              background: loss ? '#e58765' : '#0a9577',
            }}
          />
        </div>
        {a && (
          <small>
            Session P&L <b className={colour(a.total)}>{amount(a.total, true, true)}</b>
          </small>
        )}
      </div>
      <div className="row wrap">
        <button
          className="btn secondary grow"
          disabled={busy || idle || a?.blocked}
          onClick={() => control(p?.entries_paused ? 'enable' : 'pause_entries')}
        >
          {p?.entries_paused ? <Play /> : <Pause />}
          {p?.entries_paused ? 'Enable entries' : 'Pause entries'}
        </button>
        <button className="btn danger grow" disabled={busy || idle} onClick={() => control('flatten')}>
          <ShieldAlert />
          Exit all
        </button>
      </div>
      <p>
        {idle
          ? 'Start a paper session to activate these controls.'
          : 'Exit all pauses entries. Streaming exits wait for fresh executable quotes.'}
      </p>
    </section>
  )
}

export function Risk(t: Tools) {
  const [cfg, set] = useState(t.state.settings)
  const [saving, saved] = useState(false)
  const dirty = JSON.stringify(cfg) !== JSON.stringify(t.state.settings)
  return (
    <>
      <Title
        title="Risk controls"
        sub="Calls and puts share one simulated balance and daily loss limit."
      />
      <div className="grid split align-start">
        <form
          className="card stack"
          onSubmit={async (e) => {
            e.preventDefault()
            saved(true)
            if (await t.send('settings', cfg)) t.toast('Settings saved for new runs and sessions.')
            saved(false)
          }}
        >
          <div className="between">
            <h2>Trading limits</h2>
            <SlidersHorizontal size={18} color="#747d90" />
          </div>
          <Limits cfg={cfg} set={set} />
          <Notice>
            Limits are fixed rupee amounts. Changes apply to new runs and fresh sessions. Reconnecting
            today keeps the original limits. A saved replay uses its original settings by default.
          </Notice>
          <div className="row end">
            <button
              type="button"
              className="btn secondary"
              disabled={!dirty}
              onClick={() => set(t.state.settings)}
            >
              <X />
              Discard
            </button>
            <button className="btn primary" disabled={!dirty || saving || t.busy}>
              <Check />
              Save settings
            </button>
          </div>
        </form>
        <div className="stack">
          <Guards {...t} />
          <section className="card stack">
            <h2>Execution safeguards</h2>
            <p>
              The simulator buys one call or put position at a time. It checks the full premium and
              estimated round-trip charges against available cash.
            </p>
            <p>
              Entries are skipped if a whole lot exceeds the remaining risk budget. Reaching the daily
              loss limit locks both calls and puts for the session.
            </p>
            <Notice warn>
              Gaps, stale prices and illiquidity can push losses beyond a planned stop. These limits are
              simulation rules.
            </Notice>
          </section>
        </div>
      </div>
    </>
  )
}
