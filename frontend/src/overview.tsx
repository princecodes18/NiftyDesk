import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  CalendarDays,
  FlaskConical,
  Play,
} from 'lucide-react'
import {
  allTrades,
  amount,
  colour,
  colours,
  dateLabel,
  decimal,
  finished,
  num,
  pct,
  Tools,
} from './types'
import { Empty, OptionIcon, Issues, ModeBadge, Stat, Title, TradeTable } from './common'
import { Equity, Outcomes, Spark } from './charts'

export function Overview(t: Tools) {
  const { report: r, state, go, inspect } = t
  const idle = finished(state.paper)
  const a = r.accounts.Options
  const m = a.metrics
  const up = m.net >= 0
  const split = (['CE', 'PE'] as const).map((kind) => {
    const trades = a.trades.filter((trade) => trade.kind === kind)
    return {
      kind,
      name: kind === 'CE' ? 'Calls' : 'Puts',
      count: trades.length,
      share: (100 * trades.length) / Math.max(1, a.trades.length),
      win: trades.length
        ? (100 * trades.filter((trade) => trade.net > 0).length) / trades.length
        : null,
      net: trades.reduce((sum, trade) => sum + trade.net, 0),
    }
  })
  return (
    <>
      <Title
        title="Options overview"
        sub={
          <>
            <CalendarDays size={15} />
            {dateLabel(r.test_start)} – {dateLabel(r.test_end)} <i /> Out-of-sample results{' '}
            <ModeBadge mode={r.mode} />
          </>
        }
      >
        <button className="btn secondary" onClick={() => go('Backtest')}>
          <FlaskConical />
          Backtest
        </button>
        <button className="btn primary" onClick={() => go('Signals')}>
          <Play size={15} fill="currentColor" />
          {idle ? 'Paper trading' : 'View session'}
        </button>
      </Title>
      <Issues report={r} />
      <div className="grid two">
        <section className="card account">
          <div className="between">
            <div className="row book-head">
              <OptionIcon />
              <h2>Options account</h2>
            </div>
            <span className="subtle">Initial {amount(r.settings.capital)}</span>
          </div>
          <div className="between amount-row">
            <div>
              <strong className="big-money">
                {a.trained ? amount(m.equity, true) : 'Unavailable'}
              </strong>
              {a.trained ? (
                <div className={'row account-return ' + colour(m.net)}>
                  <span className={'chip ' + (up ? 'green' : 'red')}>
                    {up ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}
                    {pct(m.return_pct, true)}
                  </span>
                  <strong>{amount(m.net, true, true)}</strong>
                  <span className="subtle">
                    {m.unresolved?.length || m.excluded?.length ? 'closed P&L' : 'net P&L'}
                  </span>
                </div>
              ) : (
                <button className="text-link" onClick={t.data}>
                  Check data coverage <ArrowRight size={15} />
                </button>
              )}
            </div>
            {a.trained && (
              <Spark
                values={a.curve.filter((d) => !d.incomplete).map((d) => d.equity)}
                color={colours.Options}
              />
            )}
          </div>
          <div className="account-stats">
            <Stat label="Trades" value={num(m.trades)} />
            <Stat label="Profit factor" value={decimal(m.profit_factor)} />
            <Stat
              label="Sharpe ratio"
              value={m.unresolved?.length || m.excluded?.length ? '—' : decimal(m.sharpe)}
            />
            <Stat label="Max drawdown" value={a.trained ? pct(m.drawdown) : '—'} />
          </div>
        </section>
        <section className="card option-mix">
          <div className="between">
            <h2>Calls vs puts</h2>
            <button className="text-link" onClick={() => go('Options')}>
              Strike analysis <ArrowRight size={15} />
            </button>
          </div>
          {a.trades.length ? (
            <>
              <div>
                <div className="between mix-labels">
                  {split.map((item) => (
                    <span key={item.kind}>
                      <i className="dot" style={{ background: colours[item.kind] }} />
                      {item.name} <b>{item.share.toFixed(1)}%</b>
                    </span>
                  ))}
                </div>
                <div className="mix-bar" aria-hidden="true">
                  {split.map((item) => (
                    <i key={item.kind} style={{ flex: item.count, background: colours[item.kind] }} />
                  ))}
                </div>
              </div>
              <div className="mix-table">
                <div>
                  <span>Type</span>
                  <span>Trades</span>
                  <span>Win rate</span>
                  <span>Net P&amp;L</span>
                </div>
                {split.map((item) => (
                  <div key={item.kind}>
                    <b>
                      <span className={'chip ' + (item.kind === 'CE' ? 'indigo' : 'green')}>
                        {item.kind}
                      </span>
                    </b>
                    <b>{num(item.count)}</b>
                    <b>{pct(item.win)}</b>
                    <b className={colour(item.net)}>
                      {item.count ? amount(item.net, true, true) : '—'}
                    </b>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <Empty title="No closed trades" />
          )}
        </section>
      </div>
      <div className="grid split">
        <Equity report={r} />
        <Outcomes report={r} />
      </div>
      <section className="card flush">
        <div className="card-head between">
          <h2>Recent trades</h2>
          <button className="text-link" onClick={() => go('Journal')}>
            View journal <ArrowRight size={15} />
          </button>
        </div>
        <TradeTable rows={allTrades(r).slice(0, 5)} inspect={inspect} compact />
      </section>
    </>
  )
}
