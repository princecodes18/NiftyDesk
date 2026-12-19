import { useState } from 'react'
import { Cast, Database, FastForward, Pause, Play, PlugZap, SkipForward, Unplug } from 'lucide-react'
import { amount, books, clock, colour, dateLabel, finished, longSource, price, Tools } from './types'
import { BookIcon, Empty, Notice, Stat, Title, TradeTable } from './common'
import { Spot } from './charts'
import { Guards } from './risk'

export function Signals(t: Tools) {
  const {
    report: r,
    state: { paper: p, dhan_configured: configured },
    busy,
    send,
    control,
  } = t
  const [mode, setMode] = useState<'stream' | 'replay'>(p?.mode || 'replay')
  const [day, setDay] = useState(r.test_end)
  const [speed, setSpeed] = useState(5)
  const [original, setOriginal] = useState(true)
  const running = p?.status === 'playing'
  const open = p && p.status !== 'incomplete' && books.some((b) => !!p.books[b].position)
  const active = p && !finished(p)
  const stream = p?.mode === 'stream'
  const available = (!active || p?.status === 'paused' || p?.status === 'offline') && !open
  const dates = r.coverage
    .map((d) => d.date)
    .filter((d) => d >= r.replay_start)
    .reverse()
  const speedList = [1, 5, 15, 30].map((n) => (
    <option key={n} value={n}>
      {n} min/s
    </option>
  ))
  return (
    <>
      <Title
        title="Signals & paper trading"
        sub="Follow the NIFTY 50 strategy one minute at a time. All fills are simulated."
      >
        <button className="btn secondary" onClick={t.data}>
          <Database />
          Data sources
        </button>
      </Title>
      {available && (
        <section className="card stack">
          <div className="between wrap">
            <div className="segments big">
              <button aria-pressed={mode === 'replay'} onClick={() => setMode('replay')}>
                <FastForward size={16} />
                Session replay
              </button>
              <button aria-pressed={mode === 'stream'} onClick={() => setMode('stream')}>
                <Cast size={16} />
                Dhan feed
              </button>
            </div>
            <span className="subtle">
              {mode === 'replay'
                ? longSource(r.source) + ' · final evaluation window'
                : configured
                  ? 'Credentials detected'
                  : 'Credentials required'}
            </span>
          </div>
          {mode === 'replay' ? (
            <>
              <div className="row wrap replay-form">
                <label>
                  Trading session
                  <select value={day} onChange={(e) => setDay(e.target.value)}>
                    {dates.map((d) => (
                      <option key={d} value={d}>
                        {dateLabel(d)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Speed
                  <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                    {speedList}
                  </select>
                </label>
                <label>
                  Starting balances
                  <select
                    value={original ? 'run' : 'new'}
                    onChange={(e) => setOriginal(e.target.value === 'run')}
                  >
                    <option value="run">Saved run balances and settings</option>
                    <option value="new">Fresh accounts with current limits</option>
                  </select>
                </label>
                <button
                  className="btn primary"
                  disabled={busy}
                  onClick={() => send('replay', { date_iso: day, speed, use_report: original })}
                >
                  <Play fill="currentColor" />
                  {p ? 'New replay' : 'Start replay'}
                </button>
              </div>
              <p>
                Use the final model trained through {dateLabel(r.folds.at(-1)!.train_end)}. The clock
                advances one candle at a time. Pause to step through a setup.
              </p>
            </>
          ) : (
            <>
              <p>
                Start during regular NSE market hours. Reconnecting on the same day restores your session
                with entries paused. Balances carry to the next trading day for the same report and
                starting capital. No broker orders can be placed.
              </p>
              {(!configured || r.source === 'demo') && (
                <Notice>
                  Verify local Dhan access and select a backtest trained on real market data. Synthetic
                  models stay offline.
                </Notice>
              )}
              <div className="row">
                <button
                  className="btn primary"
                  disabled={busy || !configured || r.source === 'demo'}
                  onClick={() => send('stream')}
                >
                  <PlugZap />
                  Connect paper feed
                </button>
              </div>
            </>
          )}
        </section>
      )}
      {p && (
        <div className="grid split align-start">
          <section className="card stack">
            <div className="between wrap">
              <div className="row">
                <h2>
                  {stream ? 'Dhan stream' : 'Replay'} · {dateLabel(p.date)}
                </h2>
                <span className={'chip ' + (['playing', 'streaming'].includes(p.status) ? 'green' : '')}>
                  {p.status}
                </span>
              </div>
              <span className="subtle">
                {longSource(p.source)} · {p.time} IST
              </span>
            </div>
            <div className="between wrap">
              <div>
                <span className="subtle">NIFTY 50</span>
                <strong className="spot-price">{price(p.spot.at(-1)?.[1])}</strong>
              </div>
              <div className="row wrap">
                <span className={'chip ' + (p.trend === 1 ? 'green' : p.trend === -1 ? 'red' : '')}>
                  15m · {p.trend === 1 ? 'Uptrend' : p.trend === -1 ? 'Downtrend' : 'Waiting'}
                </span>
                <span className="chip">Exit by {clock(p.cutoff)}</span>
              </div>
            </div>
            <Spot points={p.spot} />
            {p.message && <Notice warn={p.status !== 'finished'}>{p.message}</Notice>}
            {active && !stream && (
              <div className="row wrap">
                <button
                  className="btn primary"
                  disabled={busy}
                  onClick={() => control(running ? 'pause' : 'resume')}
                >
                  {running ? <Pause /> : <Play />}
                  {running ? 'Pause replay' : 'Resume'}
                </button>
                <button className="btn secondary" disabled={busy} onClick={() => control('step')}>
                  <SkipForward />
                  Step 1m
                </button>
                <label>
                  <select
                    aria-label="Replay speed"
                    disabled={busy}
                    value={p.speed}
                    onChange={(e) => control('speed', Number(e.target.value))}
                  >
                    {speedList}
                  </select>
                </label>
              </div>
            )}
            {active && stream && (
              <div className="row">
                {p.status === 'offline' ? (
                  <button className="btn primary" disabled={busy} onClick={() => send('stream')}>
                    <PlugZap />
                    Reconnect
                  </button>
                ) : (
                  <button
                    className="btn secondary"
                    disabled={busy || !!open}
                    onClick={() => control('disconnect')}
                  >
                    <Unplug />
                    Disconnect
                  </button>
                )}
              </div>
            )}
          </section>
          <Guards {...t} />
        </div>
      )}
      {!p && (
        <div className="grid three">
          {[
            [
              '15m',
              'Direction',
              'Read the completed 15-minute NIFTY candle. Skip flat or incomplete periods.',
            ],
            ['5m', 'Setup', 'Identify the high and low of the previous complete five-minute range.'],
            [
              '1m',
              'Entry',
              'Look for a fresh break aligned with the trend. Require a positive net forecast and enough risk budget.',
            ],
          ].map(([interval, title, desc]) => (
            <section key={title} className="card stack">
              <div className="row">
                <span className="chip indigo">{interval}</span>
                <h2>{title}</h2>
              </div>
              <p>{desc}</p>
            </section>
          ))}
        </div>
      )}
      {p && (
        <>
          <div className="grid two">
            {books.map((b) => {
              const a = p.books[b],
                pos = a.position
              return (
                <section className="card stack" key={b}>
                  <div className="between">
                    <div className="row">
                      <BookIcon book={b} />
                      <h2>{b}</h2>
                    </div>
                    <b className={colour(a.total)}>{amount(a.total, true, true)}</b>
                  </div>
                  <div className="between wrap">
                    <Stat label="Balance" value={amount(a.balance, true)} />
                    <Stat label="Realized" value={amount(a.realized, true)} />
                    <Stat label="Closed trades" value={a.trades} />
                  </div>
                  {a.unresolved && (
                    <Notice warn>
                      A prior stream ended with an unpriced position. This account is locked. A different
                      market backtest can start a fresh series on the next trading day.
                    </Notice>
                  )}
                  {a.pending && (
                    <Notice warn>
                      {p.status === 'incomplete'
                        ? 'Unresolved exit · ' + a.pending + '. Closed P&L excludes this position.'
                        : a.pending + ' awaiting an executable quote.'}
                    </Notice>
                  )}
                  {pos ? (
                    <>
                      <h3>
                        {pos.symbol} · {pos.side} × {pos.qty}
                      </h3>
                      <div className="between wrap">
                        <Stat label="Entry" value={price(pos.entry)} />
                        <Stat label="Stop" value={price(pos.stop)} />
                        <Stat label="Last mark" value={price(pos.mark)} />
                        <Stat
                          label="Open P&L"
                          value={amount(pos.net, true, true)}
                          cls={colour(pos.net)}
                        />
                      </div>
                    </>
                  ) : (
                    <p>No open position</p>
                  )}
                </section>
              )
            })}
          </div>
          <section className="card flush">
            <div className="card-head between">
              <h2>Signal log</h2>
              <span className="subtle">{p.signals.length} decisions</span>
            </div>
            {p.signals.length ? (
              <div className="scroll log">
                <table>
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Contract</th>
                      <th>Setup</th>
                      <th>Net forecast</th>
                      <th>Entry</th>
                      <th>Stop</th>
                      <th>Decision</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...p.signals].reverse().map((s, i) => (
                      <tr key={i}>
                        <td>{s.time}</td>
                        <td className="bold">{s.symbol}</td>
                        <td className="wrap-cell">{s.signal}</td>
                        <td className={colour(s.edge)}>{amount(s.edge, true, true)}</td>
                        <td>{price(s.entry)}</td>
                        <td>{price(s.stop)}</td>
                        <td>
                          <span className={'chip ' + (s.filled ? 'green' : '')}>{s.reason}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty
                title="No decisions yet"
                text="The strategy needs at least 15 completed minutes and a fresh breakout."
              />
            )}
          </section>
          {p.trades.length > 0 && (
            <section className="card flush">
              <div className="card-head">
                <h2>Session trades</h2>
              </div>
              <TradeTable rows={[...p.trades].reverse()} inspect={t.inspect} />
            </section>
          )}
        </>
      )}
    </>
  )
}
