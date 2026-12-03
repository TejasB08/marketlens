import { useEffect, useState } from "react"
import { getSectorBreakdown } from "../services/api"

import Change from "./Change"
import { movement } from "../format"

function SectorBreakdown() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    getSectorBreakdown()
      .then(result => {
        setData(result)
        setLoading(false)
      })
      .catch(err => {
        console.error("Failed to fetch sector breakdown", err)
        setLoading(false)
      })
  }, [])

  return <section aria-labelledby="sector-title">
    <div className="section-heading"><h2 id="sector-title">Sector breakdown</h2><span>Average daily change</span></div>
    {loading ? <p className="panel state" role="status">Loading sector breakdown...</p>
      : !data ? <p className="panel state" role="alert">Could not load sector breakdown.</p>
      : data.length === 0 ? <p className="panel state">No sector data available.</p>
      : <div className="sector-grid">
        {data.map(sector => <article key={sector.sector} className={`sector-tile ${movement(sector.avg_change_percent)}`}>
          <h3>{sector.sector}</h3><Change value={sector.avg_change_percent} />
          <p>{sector.stock_count} {sector.stock_count === 1 ? "stock" : "stocks"}</p>
        </article>)}
      </div>}
  </section>
}

export default SectorBreakdown
