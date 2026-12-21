import { useEffect, useState } from 'react'
import { api, dateLabel, price, Trade } from './types'
import { Notice } from './common'

type Candle = [number, number, number, number] | null
type Reading = {
  time: string
  spot: Candle
  option: Candle
  stop: number | null
  open_only: boolean
}
type TradePath = {
  contract: string
  entry: string
  exit: string
  protection: number
  target: number
  later: string | null
  rows: Reading[]
}

function rangeText(candle: Candle, open: boolean) {
  if (!candle) return 'Unavailable'
  if (open) return 'Open ' + price(candle[0])
  return price(candle[2]) + ' – ' + price(candle[1]) + ' · Close ' + price(candle[3])
}

function Plot({
  rows,
  field,
  trade,
  path,
  cursor,
  move,
}: {
  rows: Reading[]
  field: 'option' | 'spot'
  trade: Trade
  path: TradePath
  cursor: number
  move: (index: number) => void
}) {
  const premium = field === 'option'
  const data = rows.map((r) => r[field])
  const levels = premium
    ? [
        trade.entry,
        trade.stop,
        trade.final_exit ?? trade.exit,
        ...rows.flatMap((r) => (r.stop == null ? [] : [r.stop])),
      ]
    : [path.target, path.protection]
  const points = [...levels, ...data.flatMap((b) => (b ? [b[1], b[2]] : []))]
  const hi = Math.max(...points)
  const lo = Math.min(...points)
  const span = hi - lo || 1
  const n = rows.length
  const x = (i: number) => ((i + 0.5) / n) * 1000
  const y = (v: number) => 124 - ((v - lo) / span) * 112
  const entry = rows.findIndex((r) => r.time === path.entry)
  const exit = rows.findIndex((r) => r.time === path.exit)
  const colour = premium ? '#087b64' : '#515bcb'
  const lines = data.flatMap((bar, i) => {
    if (!bar) return []
    return [(data[i - 1] ? 'L' : 'M') + x(i) + ' ' + y(bar[3])]
  })
  const stops = rows.flatMap((r, i) => {
    if (r.stop == null) return []
    return [(i === entry ? 'M' : 'L') + x(i - 0.5) + ' ' + y(r.stop) + ' H ' + x(i + 0.5)]
  })
  const highlight = data[cursor]
  const line = (v: number, c: string) => (
    <line x1="0" x2="1000" y1={y(v)} y2={y(v)} stroke={c} strokeDasharray="5 4" />
  )
  return (
    <div className="raid-plot">
      <div className="between wrap">
        <b style={{ color: colour }}>{premium ? 'Option premium · ₹' : 'NIFTY 50 · Points'}</b>
        <small>
          {premium ? (
            <>
              Entry {price(trade.entry)} · <strong>Active stop {price(rows[cursor].stop)}</strong>
            </>
          ) : (
            <>
              Target {price(path.target)} · <strong>Protection {price(path.protection)}</strong>
            </>
          )}
        </small>
      </div>
      <div className="raid-graphic">
        <div className="raid-axis">
          <span>{price(hi)}</span>
          <span>{price((hi + lo) / 2)}</span>
          <span>{price(lo)}</span>
        </div>
        <svg
          viewBox="0 0 1000 136"
          preserveAspectRatio="none"
          role="img"
          aria-label={
            premium
              ? 'Option ranges, closes and active stop'
              : 'Index ranges, closes, protection and target'
          }
          onPointerMove={(e) => {
            if (e.pointerType === 'mouse' || e.buttons) {
              const box = e.currentTarget.getBoundingClientRect()
              move(Math.min(n - 1, Math.max(0, Math.floor((n * (e.clientX - box.left)) / box.width))))
            }
          }}
          onPointerDown={(e) => {
            const box = e.currentTarget.getBoundingClientRect()
            move(Math.min(n - 1, Math.max(0, Math.floor((n * (e.clientX - box.left)) / box.width))))
          }}
        >
          <rect width={x(entry - 0.5)} height="136" fill="#f3f5fd" />
          {exit < n - 1 && (
            <rect x={x(exit + 0.5)} width={1000 - x(exit + 0.5)} height="136" fill="#fff3dc" />
          )}
          {[12, 68, 124].map((a) => (
            <line key={a} x1="0" x2="1000" y1={a} y2={a} stroke="#e3e7ed" />
          ))}
          {premium ? (
            line(trade.entry, '#7f8da2')
          ) : (
            <>
              {line(path.target, '#087b64')}
              {line(path.protection, '#c04553')}
            </>
          )}
          {data.map(
            (b, i) =>
              b && (
                <line
                  key={i}
                  x1={x(i)}
                  x2={x(i)}
                  y1={y(b[1])}
                  y2={y(b[2])}
                  stroke={colour}
                  strokeWidth={Math.max(1, Math.min(6, 340 / n))}
                  strokeOpacity=".32"
                />
              ),
          )}
          <path d={lines.join(' ')} stroke={colour} strokeWidth="2" fill="none" />
          {premium && (
            <path
              d={stops.join(' ')}
              fill="none"
              stroke="#c04553"
              strokeWidth="2"
              strokeLinejoin="round"
            />
          )}
          {[entry, exit].map((i, j) => (
            <line key={j} x1={x(i)} x2={x(i)} y1="0" y2="136" stroke="#8794aa" strokeDasharray="2 3" />
          ))}
          <line x1={x(cursor)} x2={x(cursor)} y1="0" y2="136" stroke="#253552" />
          {highlight && (
            <circle
              cx={x(cursor)}
              cy={y(highlight[3])}
              r="4.5"
              fill={colour}
              stroke="white"
              strokeWidth="1.5"
            />
          )}
        </svg>
      </div>
    </div>
  )
}

function Aligned({ path, trade }: { path: TradePath; trade: Trade }) {
  const [later, showLater] = useState(false)
  const exit = path.rows.findIndex((row) => row.time === path.exit)
  const [index, move] = useState(exit)
  const rows = later ? path.rows : path.rows.slice(0, exit + 1)
  const at = rows[index]
  const shared = { rows, trade, path, cursor: index, move }
  return (
    <div className="stack slim">
      <div className="between wrap">
        <p>
          {trade.symbol} · {dateLabel(trade.date)} · {path.entry} – {path.exit} IST · {trade.reason}
        </p>
        {path.later && (
          <label className="check">
            <input
              type="checkbox"
              checked={later}
              onChange={(e) => {
                showLater(e.target.checked)
                move(exit)
              }}
            />
            Show hypothetical path to {path.later}
          </label>
        )}
      </div>
      <Plot {...shared} field="spot" />
      <Plot {...shared} field="option" />
      <div className="raid-time">
        <span>{rows[0].time}</span>
        <input
          type="range"
          aria-label="Inspect minute"
          aria-valuetext={at.time + ' IST'}
          min={0}
          max={rows.length - 1}
          value={index}
          step={1}
          onChange={(e) => move(e.target.valueAsNumber)}
        />
        <span>{rows.at(-1)!.time}</span>
      </div>
      <div className="between wrap raid-readings">
        <b>
          {at.time} IST
          {index > exit
            ? ' · Hypothetical'
            : index === exit
              ? ' · Exit'
              : at.time === path.entry
                ? ' · Entry'
                : ''}
        </b>
        <span>Index · {rangeText(at.spot, at.open_only)}</span>
        <span>Option · {rangeText(at.option, at.open_only)}</span>
      </div>
      <small>
        Slide or point to inspect a minute. The lines join closes and the bars show each minute’s range.
        Dotted vertical lines mark entry and exit. An exit at the open uses the open alone. A stop
        candle can include prices after the stop.{' '}
        {later && 'The gold area follows the same option after sale for comparison only. '}
        {trade.partial && 'Sold ' + trade.partial.qty + ' units at ' + trade.partial.time + '. '}
        {'Final fill ₹' + price(trade.final_exit ?? trade.exit) + '.'}
      </small>
    </div>
  )
}

// This retrospective panel is only mounted in the saved Journal. The replay
// clock never requests post-trade prices.
export function PremiumPath({
  run,
  account,
  trades,
}: {
  run: string
  account: string
  trades: Trade[]
}) {
  const [entry, select] = useState(trades[0].entry_time)
  const trade = trades.find((t) => t.entry_time === entry)!
  const params = new URLSearchParams({ run_id: run, account, day: trade.date, entry }).toString()
  const [response, save] = useState<{ params: string; path?: TradePath; error?: string }>()
  useEffect(() => {
    let current = true
    api<TradePath>('ict/premium-path?' + params)
      .then((path) => {
        if (current) save({ params, path })
      })
      .catch((error) => {
        if (current) save({ params, error: error.message })
      })
    return () => {
      current = false
    }
  }, [params])
  return (
    <section className="card stack" aria-label="Spot and premium history">
      <div className="between wrap">
        <h2>Spot and premium history</h2>
        {trades.length > 1 && (
          <select
            className="raid-choice"
            aria-label="Chart trade"
            value={entry}
            onChange={(e) => select(e.target.value)}
          >
            {trades.map((t) => (
              <option key={t.entry_time} value={t.entry_time}>
                {t.entry_time} · {t.symbol}
              </option>
            ))}
          </select>
        )}
      </div>
      {response?.params !== params ? (
        <p>Loading frozen prices…</p>
      ) : response.path ? (
        <Aligned key={params} path={response.path} trade={trade} />
      ) : (
        <Notice warn>{response.error}</Notice>
      )}
    </section>
  )
}
