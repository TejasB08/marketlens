const decimals = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 12 })
const prices = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 12 })

export function number(value) {
  return Number.isFinite(value) ? decimals.format(value) : "Unavailable"
}

export function price(value, currency = true) {
  if (!Number.isFinite(value)) return "Unavailable"
  return (currency ? "₹" : "") + prices.format(value)
}

export function movement(value) {
  if (!Number.isFinite(value)) return "unavailable"
  if (value > 0) return "positive"
  if (value < 0) return "negative"
  return "neutral"
}
