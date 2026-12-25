import { useState } from "react"
import Icon from "./Icon"

export default function SearchBar({ onSearch }) {
  const [input, setInput] = useState("")

  function submit(event) {
    event.preventDefault()
    const ticker = input.trim().toUpperCase()
    if (ticker) onSearch(ticker)
  }

  return <form className="ticker-search" role="search" onSubmit={submit}>
    <Icon name="search" size={17} />
    <input aria-label="Stock ticker" placeholder="Search NSE stock (e.g., TCS, INFY, RELIANCE)" value={input}
      autoComplete="off" spellCheck={false} onChange={event => setInput(event.target.value)} />
    <button type="submit">Search</button>
  </form>
}
