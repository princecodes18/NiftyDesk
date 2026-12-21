import { useState } from 'react'
import { Pause, Play, RotateCcw, StepForward } from 'lucide-react'
import { Notice, Stat } from './common'
import { Spot } from './charts'
import { amount, clock, colour, dateLabel, num, price } from './types'
import { IctTools, Playback } from './ict'
import { DateOptions, Unresolved, useStudyDate } from './ictShared'
import { Closed, Decisions, Timeline } from './ictTimeline'

export function lockStatus(p: Playback) {
  if (!p.book) return 'Index only'
  if (p.unresolved.length) return 'Unresolved · Blocked'
  if (p.book.daily_lock) return 'Daily loss lock'
  if (p.book.profit_lock) return 'Daily profit lock'
  if (p.book.waiting) return 'Awaiting confirmation'
  if (p.book.blocked) return 'Entries blocked'
  if (p.book.pending) return 'Exit pending'
  if (p.book.position) return 'Position open'
  if (p.status === 'finished') return 'Session closed'
  return 'No lock'
}

function ClockStatus({ p, t }: { p: Playback; t: IctTools }) {
  const book = p.book
  const position = book?.position
  const spot = p.spot.at(-1)
  return (
    <>
      <section className="card stack ict-clock" aria-label="Replay clock">
        <div className="between wrap">
          <div className="row wrap">
            <h2>
              {dateLabel(p.date)} · <time>{p.time} IST</time>
            </h2>
            <span
              className={
                'chip ' +
                (p.status === 'playing' ? 'green' : p.status === 'incomplete' ? 'red' : 'indigo')
              }
            >
              {p.status}
            </span>
            {p.pause_on_fill && <small>Pauses on fills and locks</small>}
          </div>
          <b>{lockStatus(p)}</b>
        </div>
        <div className="ict-meter">
          <div className="progress">
            <i style={{ width: (100 * p.minute) / p.cutoff + '%' }} />
          </div>
          <div className="between">
            <small>09:15</small>
            <small>Cutoff {clock(p.cutoff)}</small>
          </div>
        </div>
        {p.unresolved.length > 0 && <Unresolved rows={p.unresolved} />}
        {book && (
          <div className="tiles">
            <Stat label="Opening equity" value={amount(book.opening, true)} />
            <Stat label="Current equity" value={amount(book.equity, true)} />
            <Stat
              label={book.position?.partial ? 'Realized P&L today' : 'Closed P&L today'}
              value={amount(book.settled_net, true, true)}
              cls={colour(book.settled_net)}
            />
            <Stat label="Closed trades" value={p.trades.length} />
          </div>
        )}
        {book?.waiting && (
          <Notice>
            {book.waiting.contract} · Signal {book.waiting.signal_time}. Waiting until{' '}
            {book.waiting.check_at} IST for a completed premium close above{' '}
            {amount(book.waiting.return_high, true)}. No position yet.
          </Notice>
        )}
        {book?.profit_lock && (
          <Notice>
            Daily profit lock at {book.profit_lock.time} IST · {book.profit_lock.basis} · Observed net{' '}
            {amount(book.profit_lock.observed_net, true, true)} against{' '}
            {amount(book.profit_lock.target, true)}. New entries are blocked until the next session.
          </Notice>
        )}
        {book?.daily_lock && (
          <Notice warn>Daily loss threshold reached. Later entries are locked for this session.</Notice>
        )}
        {book?.pending && <Notice warn>Pending exit · {book.pending}</Notice>}
        {position && (
          <div className="ict-position stack slim">
            <div className="between wrap">
              <h3>{position.symbol}</h3>
              <b>
                {position.qty} units · {position.contract.lot} per lot · Tick{' '}
                {amount(position.contract.tick, true)}
              </b>
            </div>
            <div className="ict-small-grid">
              <Stat label={'Bought · ' + position.entry_time} value={amount(position.entry, true)} />
              <Stat
                label={position.trail_moves?.length ? 'Trailing stop' : 'Premium stop'}
                value={amount(position.stop, true)}
              />
              {position.close_stop != null && (
                <Stat label="Close trigger" value={amount(position.close_stop, true)} />
              )}
              {position.partial && (
                <Stat
                  label={position.partial.time + ' · Sold ' + position.partial.qty}
                  value={amount(position.partial.exit, true)}
                />
              )}
              <Stat label="Exit mark" value={amount(position.mark, true)} />
              <Stat
                label="Open P&L"
                value={amount(position.net, true, true)}
                cls={colour(position.net)}
              />
              <Stat label="Planned risk" value={amount(position.risk, true)} />
            </div>
          </div>
        )}
        {!!p.trades.length && <Closed trades={[...p.trades].reverse()} inspect={t.inspect} />}
        {p.status === 'finished' && (
          <Notice>
            Replay reconciled with the saved {book ? 'account and index events' : 'index events'}.
          </Notice>
        )}
        <div className="between wrap">
          <h3>NIFTY 50 · Completed minutes</h3>
          <b>
            {spot ? price(spot[1]) + ' pts · ' + clock(spot[0]) + ' candle' : 'Awaiting first candle'}
          </b>
        </div>
        <Spot points={p.spot} />
        <p>
          Prior sessions ·{' '}
          {p.history.length ? p.history.map((day) => dateLabel(day)).join(' · ') : 'None available'}.
          The chart uses completed index candles. Position marks use eligible option opens with
          simulated slippage.
        </p>
      </section>
      {!!p.decisions.length && (
        <section className="card stack" aria-label="Replay decisions">
          <h2>Option decisions · {num(p.decisions.length)}</h2>
          <Decisions rows={[...p.decisions].reverse()} />
        </section>
      )}
      <Timeline key={p.id} events={p.events} live />
    </>
  )
}

export function IctReplay(t: IctTools) {
  const { report: r, state, busy, send } = t
  const { account, can_replay, replay: p } = state.ict!
  const [selectedDay, choose] = useStudyDate(t)
  const [speed, setSpeed] = useState(p?.speed ?? 5)
  const [pause, setPause] = useState(p?.pause_on_fill ?? true)
  const playing = p?.status === 'playing'
  // Keep pause reachable if a journal date changed while the server clock was running.
  const date = playing ? p.date : selectedDay
  const same = p?.date === date
  const editable = !!p && ['paused', 'playing'].includes(p.status)
  const selection = { run_id: r.id, account }
  const start = () =>
    send('ict/replay', {
      ...selection,
      date_iso: date,
      speed,
      pause_on_fill: pause,
      play: true,
    })
  const control = (action: string, speed?: number) =>
    send('ict/control', { ...selection, replay_id: p?.id, action, speed })
  return (
    <>
      <section className="card stack">
        {can_replay ? (
          <>
            <div>
              <h2>Historical replay</h2>
              <p>
                Start from the saved {r.option_evaluation ? 'account balance, risk state and ' : ''}
                session history. One step advances the decision clock by one minute.
              </p>
            </div>
            <div className="ict-controls">
              <label>
                Session
                <select
                  aria-label="Replay date"
                  value={date}
                  onChange={(e) => choose(e.target.value)}
                  disabled={playing || busy}
                >
                  <DateOptions r={r} account={account} clock />
                </select>
              </label>
              <label>
                Speed
                <select
                  aria-label="Replay speed"
                  value={same && editable ? p.speed : speed}
                  disabled={busy}
                  onChange={async (e) => {
                    const n = Number(e.target.value)
                    if (!same || !editable || (await control('speed', n))) setSpeed(n)
                  }}
                >
                  {[1, 5, 15, 30].map((n) => (
                    <option key={n} value={n}>
                      {n} min/s
                    </option>
                  ))}
                </select>
              </label>
              {(!same || !editable) && (
                <button className="btn primary" disabled={busy || playing} onClick={start}>
                  <Play />
                  Start replay
                </button>
              )}
              {same && editable && (
                <>
                  <button
                    className="btn primary"
                    disabled={busy}
                    onClick={() => control(playing ? 'pause' : 'resume')}
                  >
                    {playing ? (
                      <>
                        <Pause />
                        Pause replay
                      </>
                    ) : (
                      <>
                        <Play />
                        Resume replay
                      </>
                    )}
                  </button>
                  <button
                    className="btn secondary"
                    disabled={busy || playing}
                    onClick={() => control('step')}
                  >
                    <StepForward />
                    Step 1m
                  </button>
                </>
              )}
              {same && (
                <button
                  className="btn secondary"
                  disabled={busy || playing}
                  onClick={() => control('restart')}
                >
                  <RotateCcw />
                  Restart
                </button>
              )}
            </div>
            {r.option_evaluation && (!same || !editable) && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={pause}
                  disabled={busy || playing}
                  onChange={(e) => setPause(e.target.checked)}
                />{' '}
                Pause on fills and locks
              </label>
            )}
            {p && !same && (
              <Notice>
                Starting this date will replace the saved replay for {dateLabel(p.date)} on this
                account. Your study and journal stay unchanged.{' '}
                <button className="text-link" onClick={() => choose(p.date)}>
                  Return to saved replay
                </button>
              </Notice>
            )}
          </>
        ) : (
          <Notice>
            Reference accounts are comparison-only. Select an ICT setup above for historical replay.
          </Notice>
        )}
        <div className="row wrap ict-disabled">
          <button className="btn secondary" disabled>
            Connect Dhan
          </button>
          <button className="btn secondary" disabled>
            Pause entries
          </button>
          <button className="btn secondary" disabled>
            Exit all
          </button>
          <small>Offline only · Connected feeds and manual interventions are disabled.</small>
        </div>
      </section>
      {same && <ClockStatus p={p} t={t} />}
    </>
  )
}
