import { useEffect, useState } from "react"
import { runPreset } from "../services/api"
import ScreenerTable from "./ScreenerTable"
import SectorBreakdown from "./SectorBreakdown"

const presets = [
  { id: "oversold", label: "Oversold" },
  { id: "breakout_watch", label: "Breakout Watch" },
]

function PresetResults({ preset, onSelectTicker }) {
  const [stocks, setStocks] = useState(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    let cancelled = false
    runPreset(preset)
      .then(data => { if (!cancelled) setStocks(data.results) })
      .catch(() => { if (!cancelled) setError(true) })
    return () => { cancelled = true }
  }, [preset])

  if (error) return <p className="state" role="alert">Could not load screener results.</p>
  if (!stocks) return <p className="state" role="status">Scanning NIFTY 50… The first scan can take about a minute.</p>
  return <>
    <p className="result-count" role="status">{stocks.length} {stocks.length === 1 ? "stock matches" : "stocks match"}</p>
    <ScreenerTable stocks={stocks} onSelectTicker={onSelectTicker} />
  </>
}

export default function Screener({ preset, onPresetChange, onSelectTicker }) {
  return <div className="section-stack">
    <section aria-labelledby="preset-title">
      <div className="section-heading"><h2 id="preset-title">Preset screens</h2><span>NIFTY 50</span></div>
      <div className="panel screen-panel">
        <div className="preset-bar"><div className="segmented" role="group" aria-label="Screening preset">
          {presets.map(option => <button key={option.id} aria-pressed={preset === option.id}
            onClick={() => onPresetChange(option.id)}>{option.label}</button>)}
        </div></div>
        <PresetResults key={preset} preset={preset} onSelectTicker={onSelectTicker} />
      </div>
    </section>
    <SectorBreakdown />
  </div>
}
