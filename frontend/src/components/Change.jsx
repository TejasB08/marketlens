import { movement } from "../format"

const changeFormatter = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  signDisplay: "exceptZero",
})

export default function Change({ value, missing = "Unavailable", suffix = "" }) {
  const tone = movement(value)
  return <span className={`change ${tone}`}>
    {tone === "unavailable" ? missing : `${changeFormatter.format(value)}%${suffix}`}
  </span>
}
