import { useState } from 'react'
import { Check, Pause, Play, ShieldAlert, ShieldCheck, SlidersHorizontal, X } from 'lucide-react'
import { amount, books, colour, finished, Settings, Tools } from './types'
import { Notice, Title } from './common'

type NumberKey = Exclude<keyof Settings, 'cutoff' | 'include_expiry'>
const fields: [NumberKey, string, string, string][] = [
  ['capital', 'Starting capital', '₹', 'Applied separately to both accounts'],
  ['per_trade', 'Planned loss per trade', '₹', 'Includes estimated exit costs'],
  ['daily_loss', 'Daily loss threshold', '₹', 'Per book, including open P&L'],
  ['max_lots', 'Maximum lots', 'lots', 'Whole lots only, up to 10'],
  ['future_stop_pct', 'Futures stop', '%', 'From the futures entry price'],
  ['option_stop_pct', 'Options stop', '%', 'From the premium paid'],
  ['margin_pct', 'Futures margin estimate', '%', 'When no per-lot margin is supplied'],
  ['slippage_ticks', 'Slippage per fill', 'ticks', 'Used on candle fills'],
  ['min_edge', 'Minimum predicted profit', '₹', 'Net of costs, per lot'],
  ['strike_steps', 'Strikes on each side', 'steps', '1 to 3 listed strikes from ATM'],
  ['brokerage', 'Brokerage per order', '₹', 'Per executed order'],
]
export function Limits({
  cfg,
  set,
  compact = false,
}: {
  cfg: Settings
  set: (v: Settings) => void
  compact?: boolean
}) {
  return (
    <div className={'fields ' + (compact ? 'compact' : '')}>
      {fields.map(([k, label, suffix, hint]) => (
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
  return (
    <section className="card stack">
      <div className="between">
        <h2>Session controls</h2>
        <ShieldCheck size={20} color="#087962" />
      </div>
      <div className="stack slim">
        {books.map((b) => {
          const a = p?.books[b],
            loss = Math.max(0, -(a?.total ?? 0))
          return (
            <div key={b} className="budget">
              <div className="between">
                <b>{b}</b>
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
          )
        })}
      </div>
      <div className="row wrap">
        <button
          className="btn secondary grow"
          disabled={busy || idle}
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
        sub="Each account has its own balance, open position and loss budget."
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
              One position per account. The options account only buys calls or puts. The simulator
              reserves the full premium or estimated futures margin.
            </p>
            <p>
              Entries are skipped if a whole lot exceeds the remaining risk budget. A breach locks that
              account for the session.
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
