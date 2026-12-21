import { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  CircleAlert,
  CircleHelp,
  Database,
  FlaskConical,
  Layers,
  LayoutGrid,
  LoaderCircle,
  ShieldCheck,
  X,
} from 'lucide-react'
import '@fontsource-variable/inter/index.css'
import './style.css'
import './ict.css'
import { IctView } from './ictViews'
import type { IctReport, SharedTools } from './ict'
import { api, finished, longSource, Page, Report, State, Trade } from './types'
import { Overview } from './overview'
import { Journal, Options } from './analysis'
import { Backtest, DataSources } from './research'
import { Details, Modal, Notice } from './common'
import { Signals } from './signals'
import { Risk } from './risk'

const menu = {
  Overview: LayoutGrid,
  Signals: Activity,
  Options: Layers,
  Backtest: FlaskConical,
  Journal: BookOpen,
  Risk: ShieldCheck,
}
const views = { Overview, Signals, Options, Journal, Risk }
const pages = Object.keys(menu) as Page[]
function route() {
  return pages.find((p) => p.toLowerCase() === location.hash.slice(1).toLowerCase()) || 'Overview'
}
function Brand() {
  return (
    <a href="#overview" className="brand" aria-label="NiftyDesk overview">
      <svg viewBox="0 0 36 36" width="36" height="36" aria-hidden="true">
        <rect x="0" width="36" height="36" rx="10" fill="#057c65" />
        <path
          d="M6.5 19.8L12.5 14.5V26.2H6.5ZM15 11.8L21 6.5V24.4L15 29.7ZM23.5 11.8L29.5 6.5V18.3L23.5 23.6Z"
          fill="white"
        />
      </svg>
      NiftyDesk
    </a>
  )
}

function App() {
  const [page, setPage] = useState<Page>(route)
  const [state, setState] = useState<State>()
  const [report, setReport] = useState<Report | IctReport>()
  const [modal, setModal] = useState('')
  const [busy, setBusy] = useState(false)
  const [trade, inspect] = useState<Trade>()
  const [message, messageSet] = useState<{ text: string; error: boolean }>()
  const [error, setError] = useState('')
  const [dismissed, dismiss] = useState('')
  const cached = useRef(''),
    timer = useRef(0),
    loading = useRef(false),
    generation = useRef(0)
  const toast = useCallback((text: string, error = false) => {
    messageSet({ text, error })
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => messageSet(undefined), 5500)
  }, [])
  const refresh = useCallback(async () => {
    if (loading.current) return
    loading.current = true
    const ticket = generation.current
    try {
      const s = await api<State>('state')
      if (ticket !== generation.current) return
      if (cached.current !== s.run_id) {
        const r = await api<Report | IctReport>('report?run_id=' + encodeURIComponent(s.run_id))
        if (ticket !== generation.current) return
        cached.current = s.run_id
        setReport(r)
      }
      setState(s)
      setError('')
    } catch (e) {
      if (ticket === generation.current) setError((e as Error).message)
    } finally {
      if (ticket === generation.current) loading.current = false
    }
  }, [])
  useEffect(() => {
    refresh()
    const jump = () => {
      setPage(route())
      setModal('')
      inspect(undefined)
      window.scrollTo({ top: 0 })
    }
    window.addEventListener('hashchange', jump)
    return () => window.removeEventListener('hashchange', jump)
  }, [refresh])
  const viewKey = (state?.run_id || '') + '/' + (state?.ict?.account || '')
  useEffect(() => inspect(undefined), [viewKey])
  const interval =
    state?.ict?.replay?.status === 'playing'
      ? 250
      : state?.job?.status === 'running' ||
          (state?.paper && !finished(state.paper) && state.paper.status !== 'paused')
        ? 550
        : 3800
  useEffect(() => {
    const id = setInterval(refresh, interval)
    return () => clearInterval(id)
  }, [interval, refresh])
  useEffect(() => {
    document.title = page + ' · NiftyDesk'
  }, [page])
  const go = (p: Page) => {
    location.hash = p.toLowerCase()
  }
  const send = async (path: string, payload: unknown = {}, onError?: (message: string) => void) => {
    if (busy) return false
    setBusy(true)
    try {
      const data = await api<State>(path, payload)
      // Ignore any earlier poll that may still deliver the previous account or clock.
      generation.current++
      loading.current = false
      if (data.run_id && data.run_id === cached.current) {
        setState(data)
        setError('')
      } else await refresh()
      return true
    } catch (e) {
      if (onError) onError((e as Error).message)
      else toast((e as Error).message, true)
      return false
    } finally {
      setBusy(false)
    }
  }
  if (!state || !report)
    return (
      <div className="loading stack">
        <Brand />
        {error ? (
          <>
            <p>{error}</p>
            <button className="btn secondary" onClick={refresh}>
              Try again
            </button>
          </>
        ) : (
          <p>Opening the local workspace…</p>
        )}
      </div>
    )
  const t: SharedTools = {
    state,
    go,
    inspect,
    data: () => setModal('data'),
    toast,
    send,
    control: (action, speed = 5) => send('control', { action, speed }),
    busy,
  }
  function renderPage(selected: Page, r: Report | IctReport) {
    const key = selected + viewKey
    if (selected === 'Backtest') return <Backtest key={key} {...t} report={r} />
    if (r.kind === 'ict_v1') return <IctView key={key} page={selected} {...t} report={r} />
    const PageView = views[selected]
    return <PageView key={key} {...t} report={r} />
  }
  const j = state.job
  const active = state.ict ? state.ict.replay?.status === 'playing' : !finished(state.paper)
  return (
    <>
      <header className="mast">
        <div className="shell navshell">
          <Brand />
          <nav>
            {pages.map((p) => {
              const Icon = menu[p]
              return (
                <a key={p} href={'#' + p.toLowerCase()} aria-current={p === page ? 'page' : undefined}>
                  <Icon size={17} />
                  {p}
                  {p === 'Signals' && active && <i className="live-dot" />}
                </a>
              )
            })}
          </nav>
          <div className="row head-actions">
            <button
              aria-label="Open market data"
              className={'source ' + report.source}
              onClick={t.data}
            >
              <Database size={15} />
              {longSource(report.source)}
              <ChevronDown size={13} />
            </button>
            <button className="icon" aria-label="About this workspace" onClick={() => setModal('help')}>
              <CircleHelp size={20} />
            </button>
          </div>
        </div>
      </header>
      <main className="shell main">
        {error && <Notice warn>Connection interrupted. Displayed values may be stale. {error}</Notice>}
        {state.ict_notice && <Notice warn>{state.ict_notice}</Notice>}
        {j && j.id !== dismissed && (
          <div className={'job ' + j.status} role="status">
            <div className="row">
              {j.status === 'running' ? (
                <LoaderCircle size={18} className="spin" />
              ) : j.status === 'error' ? (
                <CircleAlert size={18} />
              ) : (
                <CheckCircle2 size={18} />
              )}
              <div>
                <b>
                  {j.kind === 'ict'
                    ? 'ICT V1'
                    : j.kind === 'backtest'
                      ? 'Backtest'
                      : j.kind === 'import'
                        ? 'CSV import'
                        : 'Data sync'}
                </b>{' '}
                · {j.message}
              </div>
            </div>
            {j.status === 'running' ? (
              <div className="row">
                <b>{j.progress}%</b>
                <button onClick={() => send('cancel')}>Cancel</button>
              </div>
            ) : (
              <button aria-label="Dismiss notification" className="icon" onClick={() => dismiss(j.id)}>
                <X size={16} />
              </button>
            )}
            {j.status === 'running' && <i style={{ width: j.progress + '%' }} />}
          </div>
        )}
        {renderPage(page, report)}
        <footer className="between wrap">
          <span>NiftyDesk &nbsp; / &nbsp; NSE · NIFTY 50 options &nbsp; / &nbsp; IST</span>
          <span>
            {report.source === 'demo'
              ? 'Synthetic demo · No real market performance'
              : 'Local research · Simulated fills'}{' '}
            &nbsp;·&nbsp; Paper only
          </span>
        </footer>
      </main>
      {message && (
        <div className={'toast ' + (message.error ? 'red' : '')} role="status">
          {message.error ? <CircleAlert size={17} /> : <CheckCircle2 size={17} />}
          <span>{message.text}</span>
          <button className="icon" aria-label="Dismiss" onClick={() => messageSet(undefined)}>
            <X size={16} />
          </button>
        </div>
      )}
      {trade && <Details trade={trade} onClose={() => inspect(undefined)} />}
      {modal === 'data' && <DataSources t={t} close={() => setModal('')} />}
      {modal === 'help' && (
        <Modal title="About NiftyDesk" onClose={() => setModal('')}>
          <div className="stack">
            <Notice>
              NiftyDesk simulates buying NIFTY 50 calls and puts. It cannot send real orders.
            </Notice>
            <div>
              <h3>Explore a session</h3>
              <p>
                Open Signals and start a replay. Pause the clock to examine a setup or step one minute
                at a time.
              </p>
            </div>
            <div>
              <h3>Work with market data</h3>
              <p>
                Use Market data to import one-minute CSV files. Choose Local market data in Backtest.
                Dhan paper streaming requires a trained ranked breakout. ICT V1 is historical only.
              </p>
            </div>
            <div>
              <h3>Read the results</h3>
              <p>
                Calls and puts share one balance and risk budget within each account. ICT V1 uses
                independent accounts for each setup, exit policy and slippage assumption. Paper trading
                has its own balance and journal. All dates and times use India Standard Time.
              </p>
            </div>
            <button className="btn primary" onClick={t.data}>
              <Database />
              Open market data
            </button>
          </div>
        </Modal>
      )}
    </>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
