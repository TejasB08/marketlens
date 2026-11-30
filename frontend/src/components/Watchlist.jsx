function Watchlist({ onSelectTicker, account }) {
  const { status, user, watchlist, refreshWatchlist, changeWatchlist, pendingTicker, signingOut } = account
  const { items, error, mutationError } = watchlist
  const loading = watchlist.status === "loading"

  return (
    <div>
      <div style={{ padding: "12px 20px", borderBottom: "1px solid #ccc" }}>
        <h2 style={{ margin: 0, fontSize: "18px" }}>Watchlist</h2>
      </div>

      {status === "ready" && !user && (
        <p style={{ padding: "0 20px", color: "#666" }}>Sign in with Google to save stocks to your watchlist.</p>
      )}

      {user && (
        <>
          {loading && <p role="status" style={{ padding: "0 20px" }}>Loading watchlist...</p>}
          {error && <div style={{ padding: "0 20px" }}>
            <p role="alert" style={{ color: "#b00020" }}>{error}</p>
            <button onClick={refreshWatchlist} disabled={signingOut}>Retry watchlist</button>
          </div>}
          {mutationError && <p role="alert" style={{ padding: "0 20px", color: "#b00020" }}>{mutationError}</p>}
          {watchlist.status === "ready" && items.length === 0 && (
            <p style={{ padding: "0 20px", color: "#666", fontSize: "14px" }}>
              No stocks yet. Add some from a stock's page.
            </p>
          )}
          {items.map(stock => (
            <div
              key={stock.ticker}
              style={{
                display: "flex", alignItems: "center", justifyContent: "space-between",
                gap: "8px", padding: "10px 20px", borderBottom: "1px solid #eee",
              }}
            >
              <button
                onClick={() => onSelectTicker(stock.ticker)}
                style={{
                  background: "none", border: "none", color: "#0066cc", cursor: "pointer",
                  padding: 0, font: "inherit", textAlign: "left",
                }}
              >
                {stock.ticker}
              </button>
              <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <div style={{ textAlign: "right" }}>
                  <div>{stock.current_price ?? "Unavailable"}</div>
                  {stock.change_percent != null && (
                    <div style={{ fontSize: "12px", color: stock.change_percent >= 0 ? "green" : "red" }}>
                      {stock.change_percent}%
                    </div>
                  )}
                </div>
                <button
                  onClick={() => changeWatchlist(stock.ticker, "remove")}
                  disabled={Boolean(pendingTicker) || loading || signingOut}
                  aria-label={`Remove ${stock.ticker}`}
                  style={{ color: "red", border: "none", background: "none", cursor: "pointer", fontSize: "16px" }}
                >
                  &times;
                </button>
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  )
}

export default Watchlist
