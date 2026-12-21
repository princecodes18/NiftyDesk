import type { Metric, Settings, Source, Tools, Trade, Report, Position, Gap } from './types'

export const strategies = {
  ranked: 'Ranked breakout',
  raid: 'Liquidity raid, structure shift and FVG return',
  raid_ladder: 'Multi-timeframe raid',
  pm_sweep: 'Afternoon low sweep',
  open_reclaim: 'Opening shift, later sweep and reclaim',
  compare: 'Compare ICT V1',
  diagnose: 'Index diagnostics',
}
export type Strategy = keyof typeof strategies
export type StudyType = Exclude<Strategy, 'ranked'>
export const classification: Partial<Record<Strategy, string>> = {
  raid: 'Primary · Long CE or PE',
  raid_ladder: 'Experimental variant · Long CE or PE',
  pm_sweep: 'Experimental · Long CE only',
  open_reclaim: 'Experimental · Long CE only',
}
const references: Record<string, string> = {
  ranked: 'Ranked breakout',
  momentum: 'ATM momentum',
  cash: 'Cash',
}
export const setupOf = (key: string) => key.split('.')[0]
export const setupTitle = (key: string) =>
  references[setupOf(key)] ?? strategies[setupOf(key) as Strategy]
export const shortName = (key: string) =>
  setupOf(key) === 'raid'
    ? 'Liquidity raid'
    : setupOf(key) === 'open_reclaim'
      ? 'Opening reclaim'
      : setupTitle(key)
export const variant = (key: string) =>
  [
    references[setupOf(key)] ? 'Reference' : key.includes('.common') ? 'Common exits' : 'Native exits',
    key.endsWith('.2x') ? '2× slippage' : '',
  ]
    .filter(Boolean)
    .join(' · ')
export const accountName = (key: string) => shortName(key) + ' · ' + variant(key)
export const shortId = (key: string) => key.slice(-8)
export const pretty = (key: string) => key.replaceAll('_', ' ')
export const total = (counts: Record<string, number>) =>
  Object.values(counts).reduce((sum, v) => sum + v, 0)

export type EventRecord = {
  strategy: string
  date: string
  minute: number
  decision: string
  earliest_execution: string | null
  setup_expiry: string | null
  kind: 'state' | 'signal' | 'reject'
  from: string
  state: string
  reason: string
  rejection: string | null
  direction: number
  evidence: string[]
  index_levels: Record<string, number>
  known_at: Record<string, string>
  facts: Record<string, unknown>
}
export type Decision = {
  date: string
  time: string
  minute: number
  direction: number
  strategy: string
  trigger: string
  contract?: string | null
  filled: boolean
  reason: string
  balance_before?: number
  kind?: string
  expiry?: string
  strike?: number
  prior_premium?: number
  entry?: number
  qty?: number
  lot?: number
  stop?: number
  reference?: number
  risk?: number
  required?: number
}
export type SessionRow = {
  date: string
  holdout: boolean
  incomplete: boolean
  net: number | null
  equity: number | null
  daily_lock?: boolean
}
type Counts = Record<string, number>
type IctMetric = Metric & {
  drawdown_inr: number
  slippage_plus_fees: number
  exits: Counts
  charges: Counts
}
export type Period = {
  start: string
  end: string
  sessions: number
  status: string
  opening: number | null
  signals: number
  signal_sides: Counts
  fills: number
  CE: number
  PE: number
  closed: number
  small_sample: boolean
  unresolved: number
  blocked_from_prior: boolean
  untrained_sessions: number
  rejected: Counts
  metrics: IctMetric | null
  settled_only: IctMetric | null
}
export type IctAccount = {
  config_hash: string
  slippage_ticks: number
  all: Period
  pre_holdout: Period | null
  holdout: Period | null
  months: Record<string, Period>
  positive_months: number
  negative_months: number
  flat_months: number
  incomplete_months: number
  unresolved: Gap[]
  curve: SessionRow[]
}
export type SessionCoverage = {
  date: string
  session_close: string
  cutoff: string
  expected: number
  index_complete: boolean
  has_open: boolean
  priced: Record<'INDEX' | 'CE' | 'PE', number>
  longest: Record<'INDEX' | 'CE' | 'PE', number>
  warnings: number
  test: boolean
  holdout: boolean
  eligible: boolean
}
export type IctReport = {
  kind: 'ict_v1'
  id: string
  strategy: StudyType
  version: string
  source: Source
  first: string
  last: string
  start: string
  end: string
  status: string
  settings: Settings
  custom_settings: boolean
  created_at: string
  verified_contracts: boolean
  synthetic: boolean
  option_evaluation: boolean
  settings_hash: string
  snapshot_hash: string
  freeze_hash: string
  input_hash: string
  input_source: string
  setup_hashes: Record<string, string>
  sessions: number
  test_dates: string[]
  eligible_sessions: number
  full_chronology: boolean
  calendar_gaps_over_15_days: [string, string][]
  folds: Array<{
    train_start: string
    train_end: string
    train_sessions: number
    test_start: string
    test_end: string
    sessions: number
    holdout: boolean
    ranked_train_rows?: number
    trained?: boolean
  }>
  coverage: SessionCoverage[]
  reconciled_account_sessions: number
  diagnostics: Record<
    string,
    {
      signals: Counts
      rejections: Counts
      holdout_signals: Counts
      holdout_rejections: Counts
      days: Record<string, { events: number; rejections: number; signals: number }>
    }
  >
  accounts: Record<string, IctAccount>
}
export type Trace = {
  run_id: string
  account: string
  date: string
  config_hash: string
  events: EventRecord[]
  decisions: Decision[]
  trades: Trade[]
  unresolved: Gap[]
  closing: SessionRow | null
}
export type Playback = Omit<Trace, 'closing'> & {
  id: string
  minute: number
  time: string
  speed: number
  status: 'paused' | 'playing' | 'finished' | 'incomplete'
  cutoff: number
  history: string[]
  pause_on_fill: boolean
  spot: [number, number][]
  book: null | {
    opening: number | null
    equity: number | null
    settled_equity: number
    settled_net: number
    blocked: boolean
    pending: string
    daily_lock: boolean
    last_exit: number
    position:
      | null
      | (Omit<Position, 'predicted'> & {
          contract: { kind: string; strike: number; tick: number; lot: number; expiry: string }
        })
  }
}
export type IctState = {
  run_id: string
  account: string
  strategy: StudyType
  can_replay: boolean
  replay: Playback | null
}
export type SharedTools = Omit<Tools, 'report'>
export type DashboardTools = SharedTools & { report: Report | IctReport }
export type IctTools = SharedTools & { report: IctReport }
