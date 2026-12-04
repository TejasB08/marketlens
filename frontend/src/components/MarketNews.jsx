import { useEffect, useState } from "react"
import { getMarketNews } from "../services/api"

import Icon from "./Icon"

function MarketNews() {
  const [news, setNews] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    getMarketNews(12)
      .then(result => {
        setNews(result.results)
        setLoading(false)
      })
      .catch(err => {
        console.error("Failed to fetch market news", err)
        setLoading(false)
      })
  }, [])

  return <section aria-labelledby="news-title">
    <div className="section-heading"><h2 id="news-title">Market news</h2></div>
    {loading ? <p className="panel state" role="status">Loading news...</p>
      : !news ? <p className="panel state" role="alert">Could not load market news.</p>
      : news.length === 0 ? <p className="panel state">No market news available right now.</p>
      : <div className="news-grid">{news.map(item => {
        const linked = /^https?:\/\//i.test(item.link ?? "")
        const content = <>
          <h3>{item.title}{linked && <Icon name="external" size={14} />}</h3>
          <p className="news-meta">
            {item.publisher && <strong>{item.publisher}</strong>}
            {item.published && <span>{item.published}</span>}
            {!item.publisher && !item.published && "Source details unavailable"}
          </p>
        </>
        return <article className="panel news-card" key={item.title}>
          {linked ? <a href={item.link} target="_blank" rel="noopener noreferrer">{content}</a> : <div>{content}</div>}
        </article>
      })}</div>}
  </section>
}

export default MarketNews
