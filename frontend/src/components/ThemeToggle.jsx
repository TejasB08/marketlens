import { useState, useSyncExternalStore } from "react"
import Icon from "./Icon"

const darkMode = window.matchMedia("(prefers-color-scheme: dark)")
function subscribe(callback) {
  darkMode.addEventListener("change", callback)
  return () => darkMode.removeEventListener("change", callback)
}

export default function ThemeToggle() {
  const [preference, setPreference] = useState(document.documentElement.dataset.theme)
  const systemDark = useSyncExternalStore(subscribe, () => darkMode.matches)
  const dark = preference ? preference === "dark" : systemDark
  const next = dark ? "light" : "dark"
  const label = `Switch to ${next} theme`

  function toggle() {
    document.documentElement.dataset.theme = next
    setPreference(next)
    try {
      localStorage.setItem("marketlens-theme", next)
    } catch {
      // The selection still applies for this page.
    }
  }

  return <button className="theme-toggle" onClick={toggle} aria-label={label} title={label}>
    <Icon name={dark ? "sun" : "moon"} />
  </button>
}
