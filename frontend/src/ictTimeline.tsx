import { useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { amount, colour, dateLabel, num, price, Tools, Trade } from './types'
import { Empty, Stat } from './common'
import { Decision, EventRecord, pretty } from './ict'

function instant(value: string, date: string) {
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(value)) return value
  return (value.startsWith(date) ? '' : dateLabel(value.slice(0, 10)) + ' ') + value.slice(11, 16)
}

function fact(value: unknown, date: string) {
  if (value == null) return '—'
  if (typeof value === 'string') return instant(value, date)
  if (typeof value === 'number') return Number(value.toPrecision(10)).toString()
  if (Array.isArray(value))
    return value.map((v) => (typeof v === 'string' ? instant(v, date) : JSON.stringify(v))).join(' · ')
  return JSON.stringify(value)
}

function Evidence({ event: e }: { event: EventRecord }) {
  const fields = [
    ['Index levels · points', e.index_levels],
    ['Known at · IST', e.known_at],
    ['Stored facts', e.facts],
  ] as const
  return (
    <div className="ict-evidence stack slim">
      <p>
        Decision {instant(e.decision, e.date)} IST
        {e.earliest_execution && ' · Earliest V1 execution ' + instant(e.earliest_execution, e.date)}
        {e.setup_expiry && ' · Setup expires ' + instant(e.setup_expiry, e.date)}
      </p>
      <div className="ict-evidence-grid">
        {fields.map(
          ([title, items]) =>
            Object.keys(items).length > 0 && (
              <div key={title}>
                <h3>{title}</h3>
                <div className="facts">
                  {Object.entries(items).map(([k, v]) => (
                    <span key={k}>
                      {pretty(k)}
                      <b>
                        {items === e.index_levels && typeof v === 'number' ? price(v) : fact(v, e.date)}
                      </b>
                    </span>
                  ))}
                </div>
              </div>
            ),
        )}
      </div>
      {!!e.evidence.length && (
        <div>
          <h3>Evidence IDs</h3>
          <p>{e.evidence.join(' · ')}</p>
        </div>
      )}
    </div>
  )
}

function EventRow({ event: e }: { event: EventRecord }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <details onToggle={(e) => setExpanded(e.currentTarget.open)}>
      <summary>
        <time>{instant(e.decision, e.date)}</time>
        <span
          className={'chip ' + (e.kind === 'signal' ? 'green' : e.kind === 'reject' ? 'amber' : '')}
        >
          {e.kind === 'reject' ? 'Rejected' : e.kind === 'state' ? 'State' : 'Signal'}
        </span>
        <b>{e.reason}</b>
        <span className="ict-transition">
          {e.from || '—'}
          <ArrowRight size={14} />
          {e.state}
        </span>
        <span>{e.direction === 1 ? 'Bullish' : e.direction === -1 ? 'Bearish' : '—'}</span>
      </summary>
      {expanded && <Evidence event={e} />}
    </details>
  )
}

export function Timeline({ events, live = false }: { events: EventRecord[]; live?: boolean }) {
  const [filter, setFilter] = useState('all')
  const visible = events.filter((e) => filter === 'all' || e.kind === filter)
  if (live) visible.reverse()
  return (
    <section className="card stack ict-timeline" aria-label="Index timeline">
      <div className="between wrap">
        <div>
          <h2>Index timeline · IST</h2>
          <p>
            Expand a row for evidence, known times and levels in NIFTY points.
            {live && ' Latest event first.'}
          </p>
        </div>
        <div className="segments">
          {Object.entries({
            all: 'All',
            signal: 'Signals',
            reject: 'Rejected',
            state: 'States',
          }).map(([k, label]) => (
            <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
              {label} · {k === 'all' ? events.length : events.filter((e) => e.kind === k).length}
            </button>
          ))}
        </div>
      </div>
      <div className="ict-events">
        {visible.map((e, i) => (
          <EventRow
            key={e.date + e.minute + e.reason + e.state + (live ? visible.length - i : i)}
            event={e}
          />
        ))}
        {!visible.length && (
          <Empty
            title={live ? 'No matching events yet' : 'No matching events'}
            text="Choose another event type or date."
          />
        )}
      </div>
    </section>
  )
}

export function Decisions({ rows }: { rows: Decision[] }) {
  return (
    <div className="stack slim ict-decisions">
      {rows.map((d, i) => (
        <div key={i} className="ict-decision">
          <div className="row wrap">
            <b>{d.time} IST</b>
            <span className={'chip ' + (d.filled ? 'green' : 'amber')}>{d.reason}</span>
            <b>{d.trigger}</b>
            {d.expiry && d.strike && (
              <span>
                NIFTY {dateLabel(d.expiry)} · {num(d.strike)} {d.kind} · Lot {d.lot}
              </span>
            )}
          </div>
          <div className="row wrap">
            {d.check_at && (
              <small>
                Signal {d.signal_time} · Checked {d.check_at} · Return high{' '}
                {amount(d.return_high, true)}
                {d.confirm_price != null
                  ? ' · Option close ' +
                    amount(d.confirm_price, true) +
                    ' · Spot ' +
                    price(d.confirm_spot) +
                    ' pts'
                  : ''}
              </small>
            )}
            {d.contract && !d.expiry && <small>Contract {d.contract}</small>}
            {d.prior_premium != null && !d.check_at && (
              <small>Prior close {amount(d.prior_premium, true)}</small>
            )}
            {d.reference != null && <small>Open {amount(d.reference, true)}</small>}
            {d.filled && (
              <>
                <small>
                  Bought {d.qty} × {amount(d.entry, true)}
                </small>
                <small>Stop {amount(d.stop, true)}</small>
                {d.close_stop != null && <small>Close trigger {amount(d.close_stop, true)}</small>}
                <small>Risk {amount(d.risk, true)}</small>
                <small>Required {amount(d.required, true)}</small>
              </>
            )}
            {d.balance_before != null && d.reason !== 'UNRESOLVED_POSITION' && (
              <small>Prior cash {amount(d.balance_before, true)}</small>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}

export function Closed({ trades, inspect }: { trades: Trade[]; inspect: Tools['inspect'] }) {
  return (
    <div className="stack slim ict-closed">
      {trades.map((t, i) => (
        <div key={i} className="stack slim">
          <div className="between wrap">
            <button className="text-link row" onClick={() => inspect(t)}>
              {t.symbol} <ArrowRight size={14} />
            </button>
            <b>
              {t.reason} · {t.exit_time} IST
            </b>
          </div>
          <div className="ict-small-grid">
            <Stat label={t.entry_time + ' · ' + t.qty + ' units'} value={amount(t.entry, true)} />
            <Stat
              label={t.partial ? 'Average sale' : t.exit_time + ' · Exit'}
              value={amount(t.exit, true)}
            />
            {t.partial && (
              <>
                <Stat
                  label={t.partial.time + ' · Sold ' + t.partial.qty}
                  value={amount(t.partial.exit, true)}
                />
                <Stat
                  label={t.exit_time + ' · Sold ' + t.final_qty}
                  value={amount(t.final_exit, true)}
                />
              </>
            )}
            {!!t.trail_moves?.length && (
              <Stat label="Last trailing stop" value={amount(t.active_stop, true)} />
            )}
            <Stat label="Gross" value={amount(t.gross, true, true)} />
            <Stat label="Embedded slippage" value={amount(t.slippage, true)} />
            <Stat label="Fees" value={amount(t.fees, true)} />
            <Stat label="Net P&L" value={amount(t.net, true, true)} cls={colour(t.net)} />
            <Stat label="Balance after exit" value={amount(t.balance, true)} />
          </div>
        </div>
      ))}
    </div>
  )
}
