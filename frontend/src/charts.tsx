import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { ChevronDown, Maximize2 } from 'lucide-react'
import { amount, Book, books, clock, colours, dateLabel, monthLabel, num, price, Report } from './types'
import { Modal, Empty } from './common'

type Line = { name: string; color: string; values: number[] }
function trace(xs: number[], ys: number[]) {
  return xs.map((x, i) => (i ? 'L' : 'M') + x.toFixed(2) + ' ' + ys[i].toFixed(2)).join(' ')
}
export function Spark({ values, color }: { values: number[]; color: string }) {
  const id = 'spark' + useId().replace(/[^\w]/g, '')
  const lo = Math.min(...values),
    hi = Math.max(...values),
    h = 54
  if (values.length < 2) return null
  const route = trace(
    values.map((_, i) => (178 * i) / (values.length - 1)),
    values.map((y) => (hi === lo ? h / 2 : 4 + ((hi - y) * (h - 10)) / (hi - lo))),
  )
  return (
    <svg className="spark" aria-hidden="true" viewBox="0 0 178 54" preserveAspectRatio="none">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity=".20" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={route + ' L178 ' + h + ' L0 ' + h + 'Z'} fill={'url(#' + id + ')'} />
      <path
        d={route}
        fill="none"
        stroke={color}
        strokeWidth="1.65"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  )
}
function scaleLabel(n: number, gap: number) {
  if (n >= 100000 && gap >= 1000) return '₹' + (n / 100000).toFixed(n % 10000 ? 2 : 1) + 'L'
  if (n >= 1000 && gap >= 1000) return '₹' + (n / 1000).toFixed(gap < 10000 ? 1 : 0) + 'k'
  return amount(n, gap < 1)
}
export function LineChart({
  x,
  series,
  spot = false,
  tall = false,
  anchor,
}: {
  x: string[]
  series: Line[]
  spot?: boolean
  tall?: boolean
  anchor?: number
}) {
  const id = 'line' + useId().replace(/[^\w]/g, '')
  const el = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(670)
  const [hover, setHover] = useState<number | null>(null)
  useEffect(() => {
    if (!el.current) return
    const observer = new ResizeObserver((entries) =>
      setW(Math.max(220, Math.floor(entries[0].contentRect.width))),
    )
    observer.observe(el.current)
    return () => observer.disconnect()
  }, [])
  const h = tall ? Math.min(490, Math.max(260, window.innerHeight - 320)) : spot ? 210 : 246
  const values = series.flatMap((s) => s.values)
  if (!x.length || !values.length)
    return (
      <div ref={el}>
        <Empty title="Waiting for prices" text="Chart updates as completed minutes arrive." />
      </div>
    )
  const low = Math.min(...values),
    high = Math.max(...values)
  const range = Math.max(high - low, high * 0.002, 1)
  const magnitude = 10 ** Math.floor(Math.log10(range / 4))
  const step =
    ([1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8, 10].find((n) => n * magnitude >= range / 5) ?? 10) *
    magnitude
  const min = Math.floor((high === low ? low - range / 2 : low) / step) * step
  const max = Math.max(min + step, Math.ceil((high === low ? high + range / 2 : high) / step) * step)
  const ticks = Math.round((max - min) / step)
  const left = spot
    ? 59
    : Math.max(46, Math.max(...[min, max].map((n) => scaleLabel(n, step).length)) * 6.8 + 13)
  const right = 13,
    top = 12,
    bottom = h - 32
  const px = (i: number) => left + ((w - left - right) * i) / Math.max(1, x.length - 1)
  const py = (n: number) => top + ((max - n) * (bottom - top)) / (max - min)
  const labels = Math.max(2, Math.min(Math.floor((w - left) / 85), x.length, spot ? 6 : 9))
  const xs = x.map((_, i) => px(i))
  const idx = hover == null ? null : Math.max(0, Math.min(hover, x.length - 1))
  return (
    <div
      ref={el}
      className="chart"
      style={{ height: h }}
      tabIndex={0}
      role="img"
      aria-label={series
        .map((s) => s.name + ' from ' + price(s.values[0]) + ' to ' + price(s.values.at(-1)))
        .join('. ')}
      onPointerMove={(e) =>
        setHover(
          Math.round(
            ((e.clientX - e.currentTarget.getBoundingClientRect().left - left) * (x.length - 1)) /
              (w - left - right),
          ),
        )
      }
      onPointerLeave={() => setHover(null)}
      onBlur={() => setHover(null)}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
          e.preventDefault()
          setHover(
            Math.max(
              0,
              Math.min((idx ?? x.length - 1) + (e.key === 'ArrowLeft' ? -1 : 1), x.length - 1),
            ),
          )
        }
      }}
    >
      <svg viewBox={'0 0 ' + w + ' ' + h} width="100%" height={h} aria-hidden="true">
        {Array.from({ length: ticks + 1 }, (_, i) => {
          const n = min + i * step
          return (
            <g key={i}>
              <line
                x1={left}
                x2={w - right}
                y1={py(n)}
                y2={py(n)}
                stroke="#e4e8ef"
                strokeDasharray={i ? '3 4' : '0'}
              />
              <text x={left - 11} y={py(n) + 4} textAnchor="end">
                {spot ? num(n) : scaleLabel(n, step)}
              </text>
            </g>
          )
        })}
        {anchor != null && anchor > min && anchor < max && (
          <line
            x1={left}
            x2={w - right}
            y1={py(anchor)}
            y2={py(anchor)}
            stroke="#a7b0c2"
            strokeDasharray="5 5"
          />
        )}
        {Array.from({ length: Math.min(labels, x.length) }, (_, k) => {
          const i = Math.round((k * (x.length - 1)) / (labels - 1)),
            v = x[i]
          return (
            <text
              key={k}
              x={px(i)}
              y={h - 6}
              textAnchor={k === 0 ? 'start' : k === labels - 1 ? 'end' : 'middle'}
            >
              {spot ? v : x.length > 90 ? monthLabel(v) : dateLabel(v, false)}
            </text>
          )
        })}
        {series.map((s, j) => {
          const route = trace(xs, s.values.map(py)),
            fill = id + j
          return (
            <g key={s.name}>
              <defs>
                <linearGradient id={fill} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={s.color} stopOpacity=".12" />
                  <stop offset="100%" stopColor={s.color} stopOpacity=".005" />
                </linearGradient>
              </defs>
              <path
                d={route + ' L' + xs.at(-1) + ' ' + bottom + ' L' + left + ' ' + bottom + 'Z'}
                fill={'url(#' + fill + ')'}
              />
              <path
                d={route}
                fill="none"
                stroke={s.color}
                strokeWidth={spot ? 1.8 : 2.15}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              <circle
                cx={xs.at(-1)}
                cy={py(s.values.at(-1)!)}
                r="4"
                stroke="#fff"
                strokeWidth="1.8"
                fill={s.color}
              />
            </g>
          )
        })}
        {idx != null && (
          <g>
            <line
              x1={px(idx)}
              x2={px(idx)}
              y1={top}
              y2={bottom}
              stroke="#9ba5b6"
              strokeDasharray="3 4"
            />
            {series.map((s) => (
              <circle
                key={s.name}
                r="4.5"
                cx={px(idx)}
                cy={py(s.values[idx])}
                fill={s.color}
                stroke="#fff"
                strokeWidth="2"
              />
            ))}
          </g>
        )}
      </svg>
      {idx != null && (
        <div
          className="chart-tip"
          style={{ left: Math.max(0, Math.min(w - 184, px(idx) + (px(idx) > w * 0.56 ? -195 : 12))) }}
        >
          <div>{spot ? x[idx] + ' IST' : dateLabel(x[idx])}</div>
          {series.map((s) => (
            <div className="between" key={s.name}>
              <span>
                <i className="dot" style={{ background: s.color }} />
                {s.name}
              </span>
              <b>{spot ? price(s.values[idx]) : amount(s.values[idx], true)}</b>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function Equity({ report }: { report: Report }) {
  const [range, setRange] = useState('All')
  const [visible, setVisible] = useState<Book[]>(books)
  const [large, setLarge] = useState(false)
  const len = range === 'All' ? 0 : -Number.parseInt(range) * 21
  const plotted = useMemo(
    () =>
      books
        .filter((b) => visible.includes(b) && report.accounts[b].trained)
        .map((b) => ({
          name: b,
          color: colours[b],
          values: report.accounts[b].curve.slice(len).map((x) => x.equity),
        })),
    [visible, report, len],
  )
  const x = report.accounts.Futures.curve.slice(len).map((d) => d.date)
  const panel = (expanded: boolean) => (
    <>
      <div className="between plot-head">
        <h2>Equity curve</h2>
        <div className="row">
          <div className="segments">
            {['1M', '3M', '6M', 'All'].map((r) => (
              <button key={r} onClick={() => setRange(r)} aria-pressed={r === range}>
                {r}
              </button>
            ))}
          </div>
          {!expanded && (
            <button
              aria-label="Expand equity curve"
              className="icon expand"
              onClick={() => setLarge(true)}
            >
              <Maximize2 size={16} />
            </button>
          )}
        </div>
      </div>
      <div className="legend row">
        {books.map((b) => (
          <button
            key={b}
            aria-pressed={visible.includes(b)}
            disabled={!report.accounts[b].trained}
            onClick={() =>
              setVisible(
                visible.includes(b) && plotted.length > 1
                  ? visible.filter((v) => v !== b)
                  : Array.from(new Set([...visible, b])),
              )
            }
          >
            <i className="dot" style={{ background: colours[b] }} />
            {b}
          </button>
        ))}
      </div>
      {plotted.length ? (
        <LineChart x={x} series={plotted} tall={expanded} anchor={report.settings.capital} />
      ) : (
        <Empty title="Not enough model history" />
      )}
    </>
  )
  return (
    <section className="card equity">
      {panel(false)}
      {large && (
        <Modal title="Account performance" wide onClose={() => setLarge(false)}>
          {panel(true)}
        </Modal>
      )}
    </section>
  )
}
export function Outcomes({ report }: { report: Report }) {
  const [book, setBook] = useState<Book>(report.accounts.Options.trained ? 'Options' : 'Futures')
  const a = report.accounts[book]
  const winners = a.trades.filter((t) => t.net > 0),
    losses = a.trades.filter((t) => t.net < 0)
  const n = a.trades.length,
    win = winners.length / Math.max(1, n),
    lose = losses.length / Math.max(1, n)
  const groups = [
    {
      label: 'Winning trades',
      c: '#079775',
      qty: winners.length,
      avg: winners.reduce((s, t) => s + t.net, 0) / winners.length,
    },
    {
      label: 'Losing trades',
      c: '#f47c73',
      qty: losses.length,
      avg: losses.reduce((s, t) => s + t.net, 0) / losses.length,
    },
  ]
  return (
    <section className="card outcomes">
      <div className="between">
        <h2>Trade outcomes</h2>
        <label className="small-select">
          <select
            aria-label="Trade outcomes account"
            value={book}
            onChange={(e) => setBook(e.target.value as Book)}
          >
            {books.map((b) => (
              <option key={b}>{b}</option>
            ))}
          </select>
          <ChevronDown size={13} />
        </label>
      </div>
      {n === 0 ? (
        <Empty title="No closed trades" />
      ) : (
        <>
          <div className="donut">
            <svg
              viewBox="0 0 172 172"
              aria-label={winners.length + ' wins and ' + losses.length + ' losses'}
            >
              <circle cx="86" cy="86" r="73" stroke="#eef0f4" strokeWidth="15" fill="none" />
              {[win, lose].map((share, i) => (
                <circle
                  key={i}
                  pathLength="100"
                  cx="86"
                  cy="86"
                  r="73"
                  strokeDasharray={Math.max(0, share * 100 - (share === 1 ? 0 : 0.85)) + ' 100'}
                  strokeDashoffset={i ? -win * 100 - 0.425 : -0.425}
                  stroke={groups[i].c}
                  strokeWidth="15"
                  fill="none"
                  transform="rotate(-90 86 86)"
                />
              ))}
            </svg>
            <div>
              <strong>{(win * 100).toFixed(1)}%</strong>
              <span>Win rate</span>
            </div>
          </div>
          <div className="outcome-rows">
            {groups.map((g) => (
              <div key={g.label} className="between">
                <span>
                  <i className="dot" style={{ background: g.c }} />
                  {g.label}
                </span>
                <b>{num(g.qty)}</b>
                <small className={g.avg > 0 ? 'positive' : 'negative'}>
                  {g.qty ? amount(g.avg, false, true) + ' avg' : '—'}
                </small>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  )
}
export function Spot({ points }: { points: [number, number][] }) {
  return (
    <LineChart
      x={points.map((v) => clock(v[0]))}
      series={[{ name: 'NIFTY 50', color: '#5866dc', values: points.map((v) => v[1]) }]}
      spot
    />
  )
}
