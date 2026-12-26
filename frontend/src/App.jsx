import { useEffect, useRef, useState } from "react"
import AuthControls from "./components/AuthControls"
import { useAccount } from "./hooks/useAccount"
import MarketOverview from "./components/MarketOverview"
import TopMovers from "./components/TopMovers"
import MarketNews from "./components/MarketNews"
import SearchBar from "./components/SearchBar"
import StockDetail from "./components/StockDetail"
import Screener from "./components/Screener"
import Watchlist from "./components/Watchlist"
import ThemeToggle from "./components/ThemeToggle"
import Icon from "./components/Icon"
import "./App.css"
import { Analytics } from '@vercel/analytics/react'

export default function App() {
  const [view, setView] = useState("home")
  const [selectedTicker, setSelectedTicker] = useState(null)
  const [screenerPreset, setScreenerPreset] = useState("oversold")
  const account = useAccount()
  const [loginFailed] = useState(() => new URLSearchParams(window.location.search).get("auth") === "failed")
  const [watchlistOpen, setWatchlistOpen] = useState(loginFailed)
  const main = useRef(null)
  const heading = view === "home" ? "Market overview" : "Stock screener"

  useEffect(() => {
    if (!loginFailed) return
    const url = new URL(window.location.href)
    url.searchParams.delete("auth")
    window.history.replaceState(window.history.state, "", url)
  }, [loginFailed])

  function showView(nextView, ticker = null) {
    setView(nextView)
    setSelectedTicker(ticker)
    setWatchlistOpen(false)
    window.scrollTo(0, 0)
    main.current?.focus({ preventScroll: true })
  }
  const selectTicker = ticker => showView(view, ticker)

  return <>
    <a className="skip-link" href="#workspace">Skip to research</a>
    <header className="masthead">
      <div className="masthead-inner">
        <button className="wordmark" onClick={() => showView("home")} aria-label="MarketLens home">
          <img src="/favicon.svg" width="37" height="37" alt="" />MarketLens
        </button>
        <nav aria-label="Research views">
          <button aria-current={view === "home" && !selectedTicker ? "page" : undefined}
            onClick={() => showView("home")}><Icon name="overview" size={16} />Overview</button>
          <button aria-current={view === "screener" && !selectedTicker ? "page" : undefined}
            onClick={() => showView("screener")}><Icon name="sliders" size={17} />Screener</button>
        </nav>
        <SearchBar onSearch={selectTicker} />
        <ThemeToggle />
      </div>
    </header>

    <div className="workspace">
      <button className="rail-toggle" aria-expanded={watchlistOpen} aria-controls="account-rail"
        onClick={() => setWatchlistOpen(open => !open)}>
        <Icon name="bookmark" size={16} /> Watchlist &amp; account <Icon name="chevron" size={16} />
      </button>
      <aside id="account-rail" aria-label="Watchlist and account" className={`rail panel ${watchlistOpen ? "open" : ""}`}>
        <Watchlist account={account} onSelectTicker={selectTicker} />
        <AuthControls account={account} loginFailed={loginFailed} />
      </aside>
      <main id="workspace" tabIndex="-1" ref={main}>
        {selectedTicker ? <>
          <button className="back-link" onClick={() => showView(view)}>
            <Icon name="back" size={15} />Back to {view === "home" ? "overview" : "screener"}
          </button>
          <StockDetail key={selectedTicker} ticker={selectedTicker} account={account} />
        </> : <>
          <div className="page-intro">
            <p className="eyebrow"><span className="market-mark" aria-hidden="true" />Indian equities</p>
            <h1>{heading}</h1>
          </div>
          {view === "home" ? <div className="section-stack">
            <MarketOverview />
            <TopMovers onSelectTicker={selectTicker} />
            <MarketNews />
          </div> : <Screener preset={screenerPreset} onPresetChange={setScreenerPreset} onSelectTicker={selectTicker} />}
        </>}
      </main>
    </div>
    <Analytics />
  </>
}
