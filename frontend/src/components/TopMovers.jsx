import { useEffect, useState } from "react"
import { getTopMovers } from "../services/api"

import Change from "./Change"
import Icon from "./Icon"
import { price } from "../format"

function TopMovers({ onSelectTicker }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    getTopMovers()
      .then(result => {
        setData(result)
        setLoading(false)
      })
      .catch(err => {
        console.error("Failed to fetch top movers", err)
        setLoading(false)
      })
  }, [])

  return <section aria-labelledby="movers-title">
    <div className="section-heading"><h2 id="movers-title">Top movers</h2><span>NIFTY 50</span></div>
    {loading ? <p className="panel state" role="status">Loading top movers...</p>
      : !data ? <p className="panel state" role="alert">Could not load top movers.</p>
      : <div className="movers-grid panel">
        {["gainers", "losers"].map(group => <div className="mover-list" key={group}>
          <h3><span className={`direction-icon ${group === "gainers" ? "positive" : "negative"}`}>
            <Icon name={group === "gainers" ? "up" : "down"} size={17} /></span>
            {group === "gainers" ? "Gainers" : "Losers"}
          </h3>
          {data[group].length === 0 ? <p className="state">No {group} available.</p>
            : <table aria-label={group}><thead><tr><th>Ticker</th><th>Price</th><th>Change</th></tr></thead>
              <tbody>{data[group].map(stock => <tr key={stock.ticker}>
                <th scope="row"><button className="ticker-button" onClick={() => onSelectTicker(stock.ticker)}>{stock.ticker}</button></th>
                <td>{price(stock.current_price)}</td><td><Change value={stock.change_percent} /></td>
              </tr>)}</tbody></table>}
        </div>)}
      </div>}
  </section>
}

export default TopMovers
