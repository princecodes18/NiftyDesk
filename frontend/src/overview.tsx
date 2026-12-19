import { ArrowDownRight, ArrowRight, ArrowUpRight, CalendarDays, FlaskConical, Play } from 'lucide-react'
import {
  allTrades,
  amount,
  books,
  colour,
  colours,
  dateLabel,
  decimal,
  finished,
  num,
  pct,
  Tools,
} from './types'
import { BookIcon, Issues, Stat, Title, TradeTable } from './common'
import { Equity, Outcomes, Spark } from './charts'

export function Overview(t: Tools) {
  const { report: r, state, go, inspect } = t
  const idle = finished(state.paper)
  return (
    <>
      <Title
        title="Portfolio overview"
        sub={
          <>
            <CalendarDays size={15} />
            {dateLabel(r.test_start)} – {dateLabel(r.test_end)} <i /> Out-of-sample results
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
        {books.map((b) => {
          const a = r.accounts[b],
            m = a.metrics
          const up = m.net >= 0
          return (
            <section className={'card account ' + b.toLowerCase()} key={b}>
              <div className="between">
                <div className="row book-head">
                  <BookIcon book={b} />
                  <h2>{b} account</h2>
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
                      <span className="subtle">net P&L</span>
                    </div>
                  ) : (
                    <button className="text-link" onClick={t.data}>
                      Check data coverage <ArrowRight size={15} />
                    </button>
                  )}
                </div>
                {a.trained && <Spark values={a.curve.map((d) => d.equity)} color={colours[b]} />}
              </div>
              <div className="account-stats">
                <Stat label="Trades" value={num(m.trades)} />
                <Stat label="Profit factor" value={decimal(m.profit_factor)} />
                <Stat label="Sharpe ratio" value={decimal(m.sharpe)} />
                <Stat label="Max drawdown" value={a.trained ? pct(m.drawdown) : '—'} />
              </div>
            </section>
          )
        })}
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
