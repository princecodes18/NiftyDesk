import { useEffect, useId, useRef, useState, ReactNode } from 'react'
import {
  Activity,
  AlertCircle,
  ArrowRight,
  CandlestickChart,
  Layers3,
  MoveDownRight,
  MoveUpRight,
  X,
} from 'lucide-react'
import { amount, Book, colour, dateLabel, num, price, Trade, Tools, Report, books } from './types'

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
export function Issues({ report: r }: { report: Report }) {
  const issues = books.flatMap((b) => {
    const a = r.accounts[b]
    const unresolved = a.metrics.unresolved?.[0]
    if (unresolved)
      return [
        b +
          ' stopped after entering ' +
          unresolved.symbol +
          ' at ' +
          unresolved.time +
          ' on ' +
          dateLabel(unresolved.date) +
          '. The position has a price gap. Results are incomplete.',
      ]
    if (!a.trained) {
      const samples = r.folds.at(-1)?.samples[b] ?? 0
      const anyPrices = r.coverage.some((d) =>
        b === 'Futures' ? d.bars.FUT > 0 : d.bars.CE + d.bars.PE > 0,
      )
      const cause = anyPrices
        ? ''
        : b === 'Futures'
          ? 'No priced futures candles. '
          : 'No priced call or put candles. '
      return [
        cause +
          b +
          ' model has ' +
          num(samples) +
          ' of ' +
          num(r.minimum_samples ?? 80) +
          ' required training examples.',
      ]
    }
    if (a.available_days < r.sessions)
      return [b + ' has data for ' + a.available_days + ' of ' + r.sessions + ' sessions.']
    return []
  })
  const blocked = r.coverage.filter((d) =>
    d.notes.some(
      (n) => n.includes('NSE session reference unavailable') || n.includes('Dhan derivatives skipped'),
    ),
  ).length
  if (blocked)
    issues.unshift(
      'NSE contract lookup blocked derivative requests on ' +
        blocked +
        ' dates. Open Market data, retry missing derivatives and run a new backtest.',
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
        (d.has_open === false ? ' No 09:15 open was available, so the strategy skipped this date.' : ''),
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
    issues.push(
      'Exploratory run. A separate holdout requires about 24 months of regularly populated history.',
    )
  return issues.length ? <Notice warn>{issues.join(' ')}</Notice> : null
}
export function BookIcon({ book }: { book: Book }) {
  return (
    <span className={'book-icon ' + book.toLowerCase()}>
      {book === 'Futures' ? <CandlestickChart size={18} /> : <Layers3 size={18} />}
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
      <span className={'chip ' + (t.book === 'Futures' ? 'indigo' : 'green')}>{t.book}</span>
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
          <Stat label={'Exit · ' + t.exit_time} value={amount(t.exit, true)} />
          <Stat label="Net P&L" value={amount(t.net, true, true)} cls={colour(t.net)} />
        </div>
        <div>
          <h3>Setup</h3>
          <p>{t.signal}</p>
        </div>
        <div className="facts">
          <span>
            Predicted net per lot<b>{amount(t.predicted, true, true)}</b>
          </span>
          <span>
            Stop price<b>{amount(t.stop, true)}</b>
          </span>
          <span>
            Planned risk<b>{amount(t.risk, true)}</b>
          </span>
          <span>
            Exit reason<b>{t.reason}</b>
          </span>
          <span>
            Gross P&L<b className={colour(t.gross)}>{amount(t.gross, true, true)}</b>
          </span>
          <span>
            Slippage included in fills<b>{amount(t.slippage, true)}</b>
          </span>
        </div>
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
            <th>Side</th>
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
                  <BookIcon book={t.book} />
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
                <span className={'side ' + (t.side === 'Long' ? 'positive' : 'negative')}>
                  {t.side === 'Long' ? <MoveUpRight size={13} /> : <MoveDownRight size={13} />}
                  {t.side}
                </span>
              </td>
              <td>{num(t.qty)}</td>
              <td>{price(t.entry)}</td>
              <td>{price(t.exit)}</td>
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
export function AccountToggle({ value, onChange }: { value: Book; onChange: (b: Book) => void }) {
  return (
    <div className="segments big">
      {books.map((b) => (
        <button key={b} aria-pressed={value === b} onClick={() => onChange(b)}>
          {b}
        </button>
      ))}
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
