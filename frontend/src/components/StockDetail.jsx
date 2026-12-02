import { useEffect, useState } from "react"
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts"
import { getQuote, getHistory } from "../services/api"
import { GoogleSignIn } from "./AuthControls"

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

  if (loading) return <p>Loading {ticker}...</p>
  if (error) return <p style={{ color: "red" }}>{error}</p>
  if (!data) return null

  const { rsi, ema20, ema50, macd, macd_signal: macdSignal } = data.indicators ?? {}
  const hasRsi = Number.isFinite(rsi)
  const oversold = hasRsi && rsi < 30
  const overbought = hasRsi && rsi > 70
  const hasMacd = Number.isFinite(macd)
  const canCompareMacd = hasMacd && Number.isFinite(macdSignal)
  const bullish = canCompareMacd && macd > macdSignal

  return (
    <div>
      {/* Price Section */}
      <div style={{ marginBottom: "24px" }}>
        <h2>{data.ticker}</h2>
        <h3 style={{ fontSize: "32px", margin: "8px 0" }}>
          {data.current_price == null ? "Unavailable" : `₹${data.current_price}`}
        </h3>
        <p style={{ color: data.change_percent == null ? "#666" : data.change_percent < 0 ? "red" : "green", fontSize: "18px" }}>
          {data.change_percent == null ? "Change unavailable" : `${data.change_percent}% today`}
        </p>
        <p style={{ color: "#666" }}>Volume: {data.volume?.toLocaleString()}</p>
      </div>
      {status === "ready" && !user && <GoogleSignIn>Sign in to add to watchlist</GoogleSignIn>}
      {user && (
        <button
          onClick={() => changeWatchlist(data.ticker, "add")}
          disabled={watchlistBusy || added}
          style={{
            padding: "8px 16px", borderRadius: "6px", border: "1px solid #0066cc",
            background: added ? "#e6f0ff" : "white", color: "#0066cc", cursor: "pointer",
          }}
        >
          {added ? "✓ Added to Watchlist" : pendingTicker === ticker ? "Saving..." : "+ Add to Watchlist"}
        </button>
      )}

      {/* Indicators Section */}
      <div>
        <h3>Technical Indicators</h3>
        <div style={{ display: "flex", gap: "16px", flexWrap: "wrap" }}>

          <div style={{ border: "1px solid #ccc", padding: "16px", borderRadius: "8px", minWidth: "120px" }}>
            <p style={{ color: "#666", margin: "0" }}>RSI</p>
            <p style={{
              fontSize: "24px", margin: "4px 0",
              color: !hasRsi ? "#666" : oversold ? "green" : overbought ? "red" : "black",
            }}>
              {hasRsi ? rsi : "Unavailable"}
            </p>
            {hasRsi && (
              <p style={{ fontSize: "12px", color: "#666" }}>
                {oversold ? "Oversold" : overbought ? "Overbought" : "Neutral"}
              </p>
            )}
          </div>

          <div style={{ border: "1px solid #ccc", padding: "16px", borderRadius: "8px", minWidth: "120px" }}>
            <p style={{ color: "#666", margin: "0" }}>EMA 20</p>
            <p style={{ fontSize: "24px", margin: "4px 0" }}>{ema20}</p>
          </div>

          <div style={{ border: "1px solid #ccc", padding: "16px", borderRadius: "8px", minWidth: "120px" }}>
            <p style={{ color: "#666", margin: "0" }}>EMA 50</p>
            <p style={{ fontSize: "24px", margin: "4px 0" }}>{ema50}</p>
          </div>

          <div style={{ border: "1px solid #ccc", padding: "16px", borderRadius: "8px", minWidth: "120px" }}>
            <p style={{ color: "#666", margin: "0" }}>MACD</p>
            <p style={{
              fontSize: "24px", margin: "4px 0",
              color: !canCompareMacd ? "#666" : bullish ? "green" : "red",
            }}>
              {hasMacd ? macd : "Unavailable"}
            </p>
            {hasMacd && (
              <p style={{ fontSize: "12px", color: "#666" }}>
                {!canCompareMacd ? "Unavailable" : bullish ? "Bullish" : "Bearish"}
              </p>
            )}
          </div>
        </div>
      </div>
          {/* Chart Section */}
          {history && (
            <div style={{ marginTop: "32px" }}>
              <h3>6 Month Price Chart</h3>
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={history}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis
                    dataKey="date"
                    tick={{ fontSize: 11 }}
                    tickFormatter={(val) => val.slice(5)}
                  />
                  <YAxis
                    domain={["auto", "auto"]}
                    tick={{ fontSize: 11 }}
                    tickFormatter={(val) => `₹${val}`}
                  />
                  <Tooltip
                    formatter={(value) => [`₹${value}`, "Close"]}
                    labelFormatter={(label) => `Date: ${label}`}
                  />
                  <Line
                    type="monotone"
                    dataKey="close"
                    stroke="#0066cc"
                    dot={false}
                    strokeWidth={2}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}

        </div>
  )
}

export default StockDetail