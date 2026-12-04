import { useEffect, useState } from "react"
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts"
import { getQuote, getHistory } from "../services/api"
import { GoogleSignIn } from "./AuthControls"

import Change from "./Change"
import { number, price } from "../format"

function Indicator({ name, value, tone = "neutral", signal }) {
  return <div className="panel indicator">
    <p className="caption">{name}</p>
    <p className={`indicator-value ${Number.isFinite(value) ? tone : "unavailable"}`}>{number(value)}</p>
    {signal && <p className="indicator-signal">{signal}</p>}
  </div>
}

function StockDetail({ ticker, account }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [history, setHistory] = useState(null)
  const { status, user, watchlist, changeWatchlist, pendingTicker, signingOut } = account
  const added = watchlist.items.some(stock => stock.ticker === ticker)
  const watchlistBusy = Boolean(pendingTicker) || watchlist.status === "loading" || signingOut

  useEffect(() => {
    let active = true
    getQuote(ticker)
      .then(result => {
        if (!active) return
        setData(result)
        setLoading(false)
        return getHistory(ticker)
      })
      .then(result => {
        if (active) setHistory(result)
      })
      .catch(() => {
        if (!active) return
        setError("Could not find stock. Please check the ticker symbol.")
        setLoading(false)
      })
    return () => { active = false }
  }, [ticker])

  if (loading) return <p className="panel state" role="status">Loading {ticker}...</p>
  if (error) return <p className="panel state" role="alert">{error}</p>
  if (!data) return null

  const { rsi, ema20, ema50, macd, macd_signal: macdSignal } = data.indicators ?? {}
  const hasRsi = Number.isFinite(rsi)
  const oversold = hasRsi && rsi < 30
  const overbought = hasRsi && rsi > 70
  const hasMacd = Number.isFinite(macd)
  const canCompareMacd = hasMacd && Number.isFinite(macdSignal)
  const bullish = canCompareMacd && macd > macdSignal

  return <div className="section-stack">
    <section className="quote-header" aria-label="Stock quote">
      <div className="quote-identity"><p className="eyebrow"><span className="market-mark" aria-hidden="true" />Stock research</p>
        <h1>{data.ticker}</h1></div>
      <div className="quote-action">
        {status === "ready" && !user && <GoogleSignIn>Sign in to add to watchlist</GoogleSignIn>}
        {user && <button className="button accent-button" onClick={() => changeWatchlist(data.ticker, "add")}
          disabled={watchlistBusy || added}>
          {added ? "✓ Added to Watchlist" : pendingTicker === ticker ? "Saving..." : "+ Add to Watchlist"}
        </button>}
        {user && account.watchlist.mutationError && <p className="mobile-error" role="alert">{account.watchlist.mutationError}</p>}
      </div>
      <div className="quote-summary">
        <div><span className="caption">Last price</span>
          <p className="quote-price">{price(data.current_price)}</p>
          <Change value={data.change_percent} missing="Change unavailable" suffix=" today" /></div>
        <div className="quote-stat"><span className="caption">Previous close</span><strong>{price(data.previous_close)}</strong></div>
        <div className="quote-stat"><span className="caption">Volume</span><strong>{number(data.volume)}</strong></div>
      </div>
    </section>
    <section className="panel chart-panel" aria-labelledby="chart-title">
      <div className="section-heading"><h2 id="chart-title">6 Month Price Chart</h2><span className="chart-key">Daily close · INR</span></div>
      {!history ? <p className="state" role="status">Loading price history...</p>
        : !history.length ? <p className="state">Price history unavailable.</p>
        : <div className="chart-area">
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <LineChart data={history} margin={{ top: 12, right: 14, bottom: 4, left: 0 }}
              title={`Six months of daily closing prices for ${data.ticker}, in rupees`}>
              <CartesianGrid vertical={false} stroke="var(--grid)" strokeDasharray="3 4" />
              <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={10} minTickGap={28}
                tick={{ fill: "var(--muted)", fontSize: 11 }} tickFormatter={value => value.slice(5)} />
              <YAxis domain={["auto", "auto"]} tickLine={false} axisLine={false} width="auto" tickMargin={9}
                tick={{ fill: "var(--muted)", fontSize: 11 }} tickFormatter={value => `₹${number(value)}`} />
              <Tooltip isAnimationActive={false} cursor={{ stroke: "var(--muted)", strokeDasharray: "3 3" }}
                contentStyle={{ background: "var(--surface)", border: "1px solid var(--edge)", borderRadius: 6 }}
                labelStyle={{ color: "var(--ink)" }} itemStyle={{ color: "var(--accent)" }}
                formatter={value => [price(value), "Close"]} />
              <Line type="monotone" dataKey="close" stroke="var(--chart)" strokeWidth={2.5} isAnimationActive={false}
                dot={history.length === 1} activeDot={{ r: 4, stroke: "var(--surface)", fill: "var(--chart)" }} />
            </LineChart>
          </ResponsiveContainer>
        </div>}
    </section>
    <section aria-labelledby="indicator-title">
      <div className="section-heading"><h2 id="indicator-title">Technical indicators</h2></div>
      <div className="indicator-grid">
        <Indicator name="RSI" value={rsi} tone={oversold ? "positive" : overbought ? "negative" : "neutral"}
          signal={hasRsi && (oversold ? "Oversold" : overbought ? "Overbought" : "Neutral")} />
        <Indicator name="EMA 20" value={ema20} /><Indicator name="EMA 50" value={ema50} />
        <Indicator name="MACD" value={macd} tone={!canCompareMacd ? "unavailable" : bullish ? "positive" : "negative"}
          signal={hasMacd && (!canCompareMacd ? "Unavailable" : bullish ? "Bullish" : "Bearish")} />
      </div>
    </section>
  </div>
}

export default StockDetail
