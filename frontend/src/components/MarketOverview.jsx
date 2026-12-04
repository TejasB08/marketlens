import { useEffect, useState } from "react"
import { getMarketOverview } from "../services/api"

import Change from "./Change"
import Icon from "./Icon"
import { price } from "../format"

const indices = [
  { key: "NIFTY_50", name: "NIFTY 50", exchange: "NSE", icon: "layers" },
  { key: "BANK_NIFTY", name: "BANK NIFTY", exchange: "NSE", icon: "bank" },
  { key: "SENSEX", name: "SENSEX", exchange: "BSE", icon: "building" },
]

function MarketOverview() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    getMarketOverview()
      .then(result => {
        setData(result)
        setLoading(false)
      })
      .catch(err => {
        console.error("Failed to fetch market overview", err)
        setLoading(false)
      })
  }, [])

  return <section aria-labelledby="index-title">
    <div className="section-heading"><h2 id="index-title">Benchmark indices</h2><span>Index points</span></div>
    {loading ? <p className="panel state" role="status">Loading market data...</p>
      : !data ? <p className="panel state" role="alert">Could not load market data.</p>
      : <div className="index-grid">
        {indices.map(({ key, name, exchange, icon }) => {
          const values = data[key]
          return <article key={key} className="index-card">
            <div className="index-top"><div><span className="caption">{exchange}</span><h3>{name}</h3></div>
              <span className="index-icon"><Icon name={icon} size={21} /></span>
            </div>
            <p className={`index-value ${Number.isFinite(values?.current_price) ? "" : "missing"}`}>{price(values?.current_price, false)}</p>
            <div className="index-foot"><Change value={values?.change_percent} missing="Change unavailable" />
              {Number.isFinite(values?.change_percent) && <span>Day change</span>}
            </div>
          </article>
        })}
      </div>}
  </section>
}

export default MarketOverview
