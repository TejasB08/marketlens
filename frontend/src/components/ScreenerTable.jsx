import Change from "./Change"
import { number, price } from "../format"

export default function ScreenerTable({ stocks, onSelectTicker }) {
  if (stocks.length === 0) return <p className="state">No stocks match this screen right now.</p>
  return <div className="table-scroll" role="region" aria-label="Screener results" tabIndex="0">
    <table><thead><tr>
      {["Ticker", "Price", "Change %", "RSI", "EMA 20", "EMA 50", "MACD"].map(label => <th key={label}>{label}</th>)}
    </tr></thead>
      <tbody>{stocks.map(stock => <tr key={stock.ticker}>
        <th scope="row"><button className="ticker-button" onClick={() => onSelectTicker(stock.ticker)}>{stock.ticker}</button></th>
        <td>{price(stock.current_price)}</td><td><Change value={stock.change_percent} /></td>
        {["rsi", "ema20", "ema50", "macd"].map(field => <td key={field} className={Number.isFinite(stock[field]) ? "" : "unavailable"}>
          {number(stock[field])}
        </td>)}
      </tr>)}</tbody>
    </table>
  </div>
}
