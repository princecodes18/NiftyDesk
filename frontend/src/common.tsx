import { useEffect, useId, useRef, useState, ReactNode } from 'react'
import { Activity, AlertCircle, ArrowRight, Layers3, MoveDownRight, MoveUpRight, X } from 'lucide-react'
import {
  amount,
  BacktestMode,
  modeLabel,
  colour,
  dateLabel,
  num,
  price,
  Trade,
  Tools,
  Report,
} from './types'

export function Modal({
  title,
  onClose,
  wide = false,
  children,
}: {
  title: string
  onClose: () => void
  wide?: boolean
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const label = useId()
  useEffect(() => {
    const el = ref.current!
    el.showModal()
    return () => el.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className={wide ? 'modal wide' : 'modal'}
      aria-labelledby={label}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
    >
      <div className="modal-in">
        <div className="modal-head between">
          <h2 id={label}>{title}</h2>
          <button className="icon" aria-label="Close" onClick={onClose}>
            <X size={19} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </dialog>
  )
}
export function Title({
  title,
  sub,
  children,
}: {
  title: string
  sub: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="title-bar between">
      <div>
        <h1>{title}</h1>
        <div className="subtitle">{sub}</div>
      </div>
      {children && <div className="actions row">{children}</div>}
    </div>
  )
}
export function Empty({ title, text }: { title: string; text?: string }) {
  return (
    <div className="empty">
      <Activity size={24} />
      <h3>{title}</h3>
      {text && <p>{text}</p>}
    </div>
  )
}
export function Notice({ children, warn = false }: { children: ReactNode; warn?: boolean }) {
  return (
    <div className={'notice ' + (warn ? 'warn' : '')}>
      <AlertCircle size={17} />
      <div>{children}</div>
    </div>
  )
}
export function ModeBadge({ mode }: { mode: BacktestMode }) {
  return (
    <span className={'chip ' + (mode === 'exploratory' ? 'amber' : 'green')}>
      {modeLabel(mode)} mode
    </span>
  )
}
export function Issues({ report: r }: { report: Report }) {
  const issues: string[] = []
  const a = r.accounts.Options
  const unresolved = a.metrics.unresolved?.[0]
  const excluded = a.metrics.excluded?.length ?? 0
  if (excluded) {
    issues.push(
      'Exploratory mode excluded ' +
        num(excluded) +
        (excluded === 1 ? ' model trade' : ' model trades') +
        ' and skipped the rest of each affected session. Results use closed trades only and may be biased. Review Price gaps in Backtest.',
    )
  }
  if (unresolved) {
    issues.push(
      modeLabel(r.mode) +
        ' mode stopped options trading after entry in ' +
        unresolved.symbol +
        ' at ' +
        unresolved.time +
        ' on ' +
        dateLabel(unresolved.date) +
        '. ' +
        (unresolved.gap_time
          ? 'No tradable candle at ' + unresolved.gap_time + ' IST. '
          : 'A price gap prevents a verified exit. ') +
        'Results are incomplete. Check this strike’s price and volume, then rerun the backtest.' +
        (r.mode === 'strict' && unresolved.gap_time
          ? ' To continue past a gap, run a new backtest in Exploratory mode.'
          : ''),
    )
  } else if (!a.trained) {
    const samples = r.folds.at(-1)?.samples.Options ?? 0
    const anyPrices = r.coverage.some((d) => d.bars.CE + d.bars.PE > 0)
    issues.push(
      (anyPrices ? '' : 'No priced call or put candles. ') +
        'The options model has ' +
        num(samples) +
        ' of ' +
        num(r.minimum_samples ?? 80) +
        ' required training examples.',
    )
  } else if (a.available_days < r.sessions) {
    issues.push(
      'Calls and puts were both priced on ' + a.available_days + ' of ' + r.sessions + ' sessions.',
    )
  }
  const blocked = r.coverage.filter((d) =>
    d.notes.some(
      (n) => n.includes('NSE session reference unavailable') || n.includes('Dhan options skipped'),
    ),
  ).length
  if (blocked)
    issues.unshift(
      'NSE contract lookup blocked option requests on ' +
        blocked +
        ' dates. Open Market data, retry missing options and run a new backtest.',
    )
  const indexGaps = r.coverage.filter((d) => d.bars.INDEX < (d.expected ?? 1))
  if (indexGaps.length === 1) {
    const d = indexGaps[0]
    issues.push(
      dateLabel(d.date) +
        ' has ' +
        d.bars.INDEX +
        ' of ' +
        d.expected +
        ' expected index minutes.' +
        (d.has_open === false
          ? ' No 09:15 open was available, so the strategy skipped this date.'
          : ''),
    )
  } else if (indexGaps.length > 1)
    issues.push(
      'Incomplete index data on ' +
        indexGaps.length +
        ' of ' +
        r.sessions +
        ' sessions. Check session coverage in Backtest.',
    )
  if (!r.full)
    issues.push('No separate holdout. It requires about 24 months of regularly populated history.')
  return issues.length ? <Notice warn>{issues.join(' ')}</Notice> : null
}
export function OptionIcon({ kind }: { kind?: Trade['kind'] }) {
  return (
    <span className={'book-icon ' + (kind === 'CE' ? 'call' : 'options')} aria-hidden="true">
      {kind === 'CE' ? (
        <MoveUpRight size={18} />
      ) : kind === 'PE' ? (
        <MoveDownRight size={18} />
      ) : (
        <Layers3 size={18} />
      )}
    </span>
  )
}
export function Stat({ label, value, cls = '' }: { label: string; value: ReactNode; cls?: string }) {
  return (
    <div className="stat">
      <span>{label}</span>
      <strong className={cls}>{value}</strong>
    </div>
  )
}
export function Tags({ t }: { t: Trade }) {
  return (
    <div className="row tagset">
      <span className={'chip ' + (t.kind === 'CE' ? 'indigo' : 'green')}>
        {t.kind === 'CE' ? 'Long call' : 'Long put'}
      </span>
      {t.bucket && <span className="chip">{t.bucket}</span>}
      {t.expiry_day && <span className="chip amber">Expiry day</span>}
      {t.holdout && <span className="chip">Holdout</span>}
    </div>
  )
}
export function Details({ trade: t, onClose }: { trade: Trade; onClose: () => void }) {
  return (
    <Modal title="Trade details" onClose={onClose}>
      <div className="stack">
        <div className="between wrap">
          <h2>{t.symbol}</h2>
          <Tags t={t} />
        </div>
        <div className="subtle">
          {dateLabel(t.date)} &nbsp;·&nbsp; {t.side} &nbsp;·&nbsp; {t.qty / t.lot} lot
          {t.qty / t.lot === 1 ? '' : 's'} × {num(t.lot)} units
        </div>
        <div className="quote-line">
          <Stat label={'Entry · ' + t.entry_time} value={amount(t.entry, true)} />
          <ArrowRight size={18} />
          <Stat
            label={t.partial ? 'Average sale' : 'Exit · ' + t.exit_time}
            value={amount(t.exit, true)}
          />
          <Stat label="Net P&L" value={amount(t.net, true, true)} cls={colour(t.net)} />
        </div>
        <div>
          <h3>Setup</h3>
          <p>{t.signal}</p>
          {t.check_at && (
            <p>
              Confirmation at {t.check_at} IST · Option {amount(t.confirm_price, true)} above the{' '}
              {amount(t.return_high, true)} return high · Spot {price(t.confirm_spot)} pts
            </p>
          )}
          {t.partial && (
            <p>
              Sold {t.partial.qty} units at {amount(t.partial.exit, true)} at {t.partial.time}, then{' '}
              {t.final_qty} units at {amount(t.final_exit, true)} at {t.exit_time}. Charges cover one
              buy and two sales.
            </p>
          )}
        </div>
        <div className="facts">
          {t.balance != null ? (
            <span>
              Balance after exit<b>{amount(t.balance, true)}</b>
            </span>
          ) : t.predicted != null ? (
            <span>
              Predicted net per lot<b>{amount(t.predicted, true, true)}</b>
            </span>
          ) : null}
          <span>
            {t.active_stop != null ? 'Initial stop' : 'Stop price'}
            <b>{amount(t.stop, true)}</b>
          </span>
          {t.close_stop != null && (
            <span>
              Close trigger<b>{amount(t.close_stop, true)}</b>
            </span>
          )}
          {!!t.trail_moves?.length && (
            <span>
              Last trailing stop<b>{amount(t.active_stop, true)}</b>
            </span>
          )}
          <span>
            Planned risk<b>{amount(t.risk, true)}</b>
          </span>
          <span>
            Exit reason<b>{t.reason}</b>
          </span>
          <span>
            Gross P&L
            <b className={colour(t.gross)}>{amount(t.gross, true, true)}</b>
          </span>
          <span>
            Slippage included in fills<b>{amount(t.slippage, true)}</b>
          </span>
        </div>
        {!!t.trail_moves?.length && (
          <details>
            <summary>Trailing stop history · {t.trail_moves.length} changes</summary>
            <div className="facts">
              {t.trail_moves.map((move) => (
                <span key={move.time}>
                  {move.time} IST · Close {amount(move.close, true)}{' '}
                  <b>Stop {amount(move.stop, true)}</b>
                </span>
              ))}
            </div>
          </details>
        )}
        <details>
          <summary className="between">
            Estimated charges <b>{amount(t.fees, true)}</b>
          </summary>
          <div className="facts">
            {Object.entries(t.charges).map(([k, v]) => (
              <span key={k}>
                {
                  (
                    {
                      brokerage: 'Brokerage',
                      exchange_ipft: 'Exchange + IPFT',
                      sebi: 'SEBI',
                      gst: 'GST',
                      stt: 'STT',
                      stamp: 'Stamp duty',
                    } as Record<string, string>
                  )[k]
                }
                <b>{amount(v, true)}</b>
              </span>
            ))}
          </div>
        </details>
      </div>
    </Modal>
  )
}
export function TradeTable({
  rows,
  inspect,
  compact = false,
}: {
  rows: Trade[]
  inspect: Tools['inspect']
  compact?: boolean
}) {
  if (!rows.length)
    return <Empty title="No matching trades" text="Adjust the filters or choose a different run." />
  return (
    <div className="scroll">
      <table className={'trade-table ' + (compact ? 'compact' : '')}>
        <thead>
          <tr>
            <th>Instrument</th>
            <th>Date · IST</th>
            <th>Moneyness</th>
            <th>Qty</th>
            <th>Entry</th>
            <th>Exit</th>
            {!compact && <th>Fees</th>}
            <th>Net P&L</th>
            <th>Exit reason</th>
            <th aria-label="View" />
          </tr>
        </thead>
        <tbody>
          {rows.map((t, i) => (
            <tr key={i} onClick={() => inspect(t)}>
              <td>
                <button
                  className="instrument"
                  onClick={(e) => {
                    e.stopPropagation()
                    inspect(t)
                  }}
                >
                  <OptionIcon kind={t.kind} />
                  {t.symbol}
                </button>
                <span className="mobile-detail">
                  {dateLabel(t.date, false)} · {t.entry_time} · {t.side} × {t.qty}
                </span>
              </td>
              <td>
                {dateLabel(t.date)} <span className="dim">{t.entry_time}</span>
              </td>
              <td>
                <span className="chip">{t.bucket}</span>
              </td>
              <td>{num(t.qty)}</td>
              <td>{price(t.entry)}</td>
              <td>
                {price(t.exit)}
                {t.partial && <small> · avg</small>}
              </td>
              {!compact && <td>{amount(t.fees, true)}</td>}
              <td className={'bold ' + colour(t.net)}>{amount(t.net, true, true)}</td>
              <td>
                <span className="reason">{t.reason}</span>
              </td>
              <td>
                <ArrowRight size={14} className="arrow" />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
export function MetricsTable({ children }: { children: ReactNode }) {
  const [expanded, toggle] = useState(false)
  return (
    <div>
      <div className="scroll">
        <table className={expanded ? '' : 'metrics-compact'}>{children}</table>
      </div>
      <button
        type="button"
        style={{ margin: '12px 14px' }}
        className="text-link mobile-mode"
        onClick={() => toggle(!expanded)}
      >
        {expanded ? 'Show summary' : 'Show all columns'}
      </button>
    </div>
  )
}
