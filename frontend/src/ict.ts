import type { Metric, Settings, Source, Tools, Trade, Report, Position, Gap } from './types'

export const strategies = {
  ranked: 'Ranked breakout',
  raid: 'Liquidity raid, structure shift and FVG return',
  raid_premium: 'Liquidity raid · Option premium study',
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
  raid_premium: 'Raid, structure shift and FVG return · Options only',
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
const premiumLabels: Record<string, string> = {
  'raid.daily': 'Original + day lock',
  'raid.close': 'Close stop',
  'raid.confirm': 'Dual confirmation',
  'raid.confirm_close': 'Dual + close stop',
  'raid.confirm_lock': 'Dual + day lock',
  'raid.trail': 'Dual + trail',
  'raid.trail_lock': 'Dual + trail + day lock',
  'raid.partial': 'Dual + trail + partial',
  'raid.partial_lock': 'Dual + trail + partial + day lock',
  'raid.premium': 'Premium + trail',
  'raid.premium_lock': 'Premium + trail + day lock',
  'raid.runner': 'Premium + runner',
  'raid.runner_lock': 'Premium + runner + day lock',
}
export const executionLabel = (key: string) => premiumLabels[key.replace(/\.2x$/, '')] ?? 'Original V1'
export const variant = (key: string) =>
  [
    premiumLabels[key.replace(/\.2x$/, '')] ??
      (references[setupOf(key)]
        ? 'Reference'
        : key.includes('.common')
          ? 'Common exits'
          : 'Native exits'),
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
export type PremiumRule = {
  confirm: boolean
  premium_only: boolean
  on_close: boolean
  runner: boolean
  trail: boolean
  partial: boolean
  lock: boolean
  step_r: number
  hard_pct: number
  close_pct: number | null
  daily_target: number | null
  policy_hash: string
}
type ProfitLock = {
  date: string
  time: string
  basis: string
  observed_net: number
  target: number
}
export type StopCase = {
  date: string
  contract: string
  entry_time: string
  stop_time: string
  exit: number
  actual_net: number
  protection: number
  target: number
  spot_low: number | null
  spot_high: number | null
  timing: 'same_minute' | 'premium_first' | 'unknown' | 'spot_first'
  reason: string
  later_time: string | null
  later_price: number | null
  later_net: number | null
  difference: number | null
}
export type Decision = {
  signal_time?: string
  return_high?: number
  confirm_price?: number
  confirm_spot?: number
  check_at?: string
  close_stop?: number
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
  policy_hash?: string
  scaled?: number
  trailed?: number
  lot_counts?: Record<string, number>
  goal?: { target: number; met: boolean; difference: number } | null
  sampling?: {
    net: [number, number]
    vs_native: [number, number] | null
    draws: number
    block_sessions: number
  } | null
  stop_review?: {
    stops: number
    early: number
    overlap: number
    unknown: number
    spot_first: number
    missing_later: number
    improved: number
    worse: number
    recovered: number
    rows: StopCase[]
  }
  lock_review?: {
    peer: string
    triggered: number
    shortfall: number
    skipped: number
    net_change: number | null
    drawdown_change: number | null
    rows: (ProfitLock & {
      final_net: number | null
      unlocked_net: number | null
      difference: number | null
    })[]
  }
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
  premium?: {
    version: string
    primary: string
    target: number
    goal_pct: number
    policies: Record<string, PremiumRule>
    policies_hash: string
  }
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
    profit_lock?: ProfitLock | null
    daily_target?: number | null
    waiting?: {
      signal_time: string
      contract: string
      return_high: number
      check_at: string
    } | null
    position:
      | null
      | (Omit<Position, 'predicted'> & {
          contract: {
            kind: string
            strike: number
            tick: number
            lot: number
            expiry: string
          }
          close_stop?: number | null
          initial_stop?: number
          partial?: Trade['partial']
          trail_moves?: Trade['trail_moves']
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
