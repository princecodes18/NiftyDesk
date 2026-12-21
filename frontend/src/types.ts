import type { IctState, Strategy } from './ict'
export type Book = 'Options'
export type Bucket = 'ATM' | 'ITM' | 'OTM'
export type BacktestMode = 'strict' | 'exploratory'
export const modeLabel = (mode: BacktestMode = 'strict') =>
  mode === 'exploratory' ? 'Exploratory' : 'Strict'
export type Source = 'demo' | 'market'
export type Page = 'Overview' | 'Signals' | 'Options' | 'Backtest' | 'Journal' | 'Risk'
export const buckets: Bucket[] = ['ATM', 'ITM', 'OTM']
export const colours = { Options: '#009879', CE: '#5964dc', PE: '#009879' }
export type Settings = {
  capital: number
  per_trade: number
  daily_loss: number
  option_stop_pct: number
  max_lots: number
  slippage_ticks: number
  min_edge: number
  strike_steps: number
  include_expiry: boolean
  cutoff: string
  brokerage: number
}
export type Trade = {
  check_at?: string
  confirm_price?: number
  return_high?: number
  confirm_spot?: number
  close_stop?: number | null
  active_stop?: number
  partial?: {
    time: string
    qty: number
    exit: number
    net: number
    fees: number
  } | null
  final_exit?: number
  final_qty?: number
  trail_moves?: { time: string; close: number; stop: number }[]
  book: Book
  date: string
  symbol: string
  contract: string
  kind: 'CE' | 'PE'
  expiry: string
  expiry_day: boolean
  series: 'W' | 'M'
  bucket: Bucket
  side: 'Long'
  entry_time: string
  exit_time: string
  entry: number
  exit: number
  stop: number
  qty: number
  lot: number
  risk: number
  required: number
  gross: number
  fees: number
  slippage: number
  net: number
  balance?: number
  predicted: number | null
  signal: string
  reason: string
  holdout?: boolean
  charges: Record<string, number>
}
// Older strict reports contain only the entry date, time and contract name.
export type Gap = {
  partial?: Trade['partial']
  date: string
  time: string
  symbol: string
  gap_time?: string | null
  reason?: string
  bucket?: Bucket
  qty?: number
  entry?: number
  stop?: number
  risk?: number
  holdout?: boolean
}
export type Metric = {
  equity: number
  net: number
  return_pct: number
  drawdown: number
  trades: number
  win_pct: number | null
  wins: number
  profit_factor: number | null
  expectancy: number | null
  gross: number
  fees: number
  slippage: number
  sharpe: number | null
  unresolved?: Gap[]
  excluded?: Gap[]
  rejected?: Record<string, number>
}
export type Daily = {
  date: string
  net: number
  equity: number
  holdout: boolean
  incomplete: boolean
  excluded?: boolean
}
export type Account = {
  metrics: Metric
  curve: Daily[]
  trades: Trade[]
  momentum: Metric
  stress: Metric
  cash: Metric
  holdout: Metric | null
  trained: boolean
  available_days: number
}
export type Coverage = {
  date: string
  bars: Record<'INDEX' | 'CE' | 'PE', number>
  priced?: Record<'INDEX' | 'CE' | 'PE', number>
  required?: number
  has_open?: boolean
  notes: string[]
  close?: string
  expected?: number
  setups?: number
}
export type Fold = {
  train_start: string
  train_end: string
  test_start: string
  test_end: string
  holdout: boolean
  samples: Record<Book, number>
  sessions: number
}
export type Report = {
  kind?: 'ranked'
  strategy: 'ranked'
  mode: BacktestMode
  minimum_samples?: number
  accounts: Record<Book, Account>
  shadows: Record<Bucket, { metrics: Metric; trades: Trade[] }>
  coverage: Coverage[]
  folds: Fold[]
  full: boolean
  source: Source
  start: string
  end: string
  sessions: number
  signals: number
  settings: Settings
  test_start: string
  test_end: string
  replay_start: string
  features: string[]
}
export type Position = {
  symbol: string
  side: string
  entry_time: string
  qty: number
  entry: number
  stop: number
  mark: number | null
  net: number | null
  required: number
  risk: number
  predicted: number
  signal: string
}
export type PaperBook = {
  realized: number
  total: number
  trades: number
  position: Position | null
  blocked: boolean
  unresolved: boolean
  pending: string
  balance: number
  opening: number
}
export type Paper = {
  id: string
  run_id: string
  mode: 'stream' | 'replay'
  backtest_mode?: BacktestMode | null
  excluded?: Gap[]
  source: Source
  date: string
  settings: Settings
  speed: number
  status: string
  minute: number
  time: string
  entries_paused: boolean
  cutoff: number
  message: string
  spot: [number, number][]
  signals: {
    time: string
    direction: number
    book: Book
    symbol: string
    edge: number | null
    signal: string
    reason: string
    filled: boolean
    entry: number | null
    stop: number | null
  }[]
  trades: Trade[]
  books: Record<Book, PaperBook>
  trend: number
  last_tick?: number
  use_report?: boolean
}
export type Job = {
  kind: string
  progress: number
  message: string
  status: 'running' | 'complete' | 'error' | 'cancelled'
  id: string
}
export type State = {
  ict: IctState | null
  ict_notice: string
  ict_defaults: Settings
  strategy: Strategy
  run_id: string
  settings: Settings
  dhan_configured: boolean
  job: Job | null
  paper: Paper | null
}
export type Run = {
  strategy: Strategy
  selected_account?: string
  custom_settings?: boolean
  option_evaluation?: boolean
  source: Source
  id: string
  start: string
  end: string
  mode: BacktestMode
  excluded?: number
  suspended?: boolean
}
export type PaperRun = Pick<
  Paper,
  'source' | 'mode' | 'id' | 'date' | 'status' | 'trades' | 'backtest_mode' | 'excluded'
>
export type Tools = {
  state: State
  report: Report
  go: (page: Page) => void
  inspect: (t: Trade) => void
  data: () => void
  toast: (msg: string, error?: boolean) => void
  send: (url: string, payload?: unknown, onError?: (message: string) => void) => Promise<boolean>
  control: (action: string, speed?: number) => Promise<boolean>
  busy: boolean
}

export async function api<T>(url: string, payload?: unknown): Promise<T> {
  const form = payload instanceof FormData
  const res = await fetch(
    '/api/' + url,
    payload === undefined
      ? { cache: 'no-store' }
      : {
          method: 'POST',
          headers: {
            'X-NiftyDesk': '1',
            ...(form ? {} : { 'Content-Type': 'application/json' }),
          },
          body: form ? payload : JSON.stringify(payload),
        },
  )
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    throw new Error(data?.detail || 'Could not reach the dashboard service.')
  }
  return res.json()
}
const fmt = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
const fixed = new Intl.NumberFormat('en-IN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
export const amount = (n?: number | null, dec = false, sign = false) =>
  n == null
    ? '—'
    : (n < 0 ? '−' : sign && n > 0 ? '+' : '') + '₹' + (dec ? fixed : fmt).format(Math.abs(n))
export const pct = (n?: number | null, plus = false) =>
  n == null ? '—' : (plus && n > 0 ? '+' : '') + n.toFixed(2).replace(/\.00$/, '') + '%'
export const price = (n?: number | null) => (n == null ? '—' : fixed.format(n))
export const num = (n: number) => fmt.format(n)
export const decimal = (n?: number | null) => (n == null ? '—' : n.toFixed(2))
export const colour = (n?: number | null) => (!n ? '' : n > 0 ? 'positive' : 'negative')
// Avoid creating hundreds of locale formatters when the session table or
// replay selector is updated. Day labels always use UTC for stored ISO dates.
const dayFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
})
const shortDayFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  timeZone: 'UTC',
})
const monthFormat = new Intl.DateTimeFormat('en-GB', {
  month: 'short',
  year: '2-digit',
  timeZone: 'UTC',
})
const calendarText = (iso: string, format: Intl.DateTimeFormat) => {
  const day = new Date(iso + 'T12:00:00Z')
  return Number.isNaN(day.getTime()) ? '—' : format.format(day)
}
export const dateLabel = (iso: string, year = true) =>
  calendarText(iso, year ? dayFormat : shortDayFormat)
export const monthLabel = (iso: string) => calendarText(iso, monthFormat)
export const clock = (v: number) =>
  String(Math.floor((555 + v) / 60)).padStart(2, '0') + ':' + String((555 + v) % 60).padStart(2, '0')
export const today = () => new Date(Date.now() + 19800000).toISOString().slice(0, 10)
export const prevDay = (iso: string) =>
  new Date(new Date(iso + 'T12:00:00Z').getTime() - 86400000).toISOString().slice(0, 10)
export const longSource = (src: Source) => (src === 'demo' ? 'Synthetic demo' : 'Local market data')
export const byTime = (a: Trade, b: Trade) =>
  (b.date + b.entry_time).localeCompare(a.date + a.entry_time)
export const allTrades = (r: Report) => [...r.accounts.Options.trades].sort(byTime)
export const finished = (p: Paper | null) => !p || ['finished', 'incomplete'].includes(p.status)
