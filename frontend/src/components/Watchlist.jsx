import Change from "./Change"
import Icon from "./Icon"
import { price } from "../format"

export default function Watchlist({ onSelectTicker, account }) {
  const { status, user, watchlist, refreshWatchlist, changeWatchlist, pendingTicker, signingOut } = account
  const { items, error, mutationError } = watchlist
  const loading = watchlist.status === "loading"

  return <section aria-labelledby="watchlist-title">
    <header className="rail-heading">
      <Icon name="bookmark" /><h2 id="watchlist-title">Watchlist</h2>
      {user && watchlist.status === "ready" && <span className="count">{items.length}</span>}
    </header>
    {status === "ready" && !user && <div className="watch-empty">
      <span className="bookmark-art" aria-hidden="true"><Icon name="bookmark" size={28} /></span>
      <h3>Your saved stocks</h3>
      <p>Sign in with Google to save stocks to your watchlist.</p>
    </div>}
    {user && <>
      {loading && <p className="state" role="status">Loading watchlist...</p>}
      {error && <div className="rail-message"><p role="alert">{error}</p>
        <button className="button" onClick={refreshWatchlist} disabled={signingOut}>Retry watchlist</button>
      </div>}
      {mutationError && <p className="rail-message" role="alert">{mutationError}</p>}
      {watchlist.status === "ready" && items.length === 0 &&
        <p className="state">No stocks yet. Add some from a stock's page.</p>}
      {items.length > 0 && <ul className="watch-rows">
        {items.map(stock => <li key={stock.ticker}>
          <button className="watch-stock" onClick={() => onSelectTicker(stock.ticker)}>
            <strong>{stock.ticker}</strong>
            <span className="watch-quote"><span>{price(stock.current_price)}</span><Change value={stock.change_percent} /></span>
          </button>
          <button className="remove" aria-label={`Remove ${stock.ticker}`}
            disabled={Boolean(pendingTicker) || loading || signingOut}
            onClick={() => changeWatchlist(stock.ticker, "remove")}><Icon name="close" size={15} /></button>
        </li>)}
      </ul>}
    </>}
  </section>
}
