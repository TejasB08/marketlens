const paths = {
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  sliders: "M3 7h4m6 0h8 M3 17h10m6 0h2 M7 4h6v6H7z M13 14h6v6h-6z",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0z M15 15l6 6",
  bookmark: "M6 4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4-6 4z",
  moon: "M20 15a8 8 0 0 1-10-11 9 9 0 1 0 10 11z",
  sun: "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0z M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
  up: "m4 16 6-6 4 4 6-8 M15 6h5v5",
  down: "m4 8 6 6 4-4 6 8 M15 18h5v-5",
  back: "M19 12H5m5-5-5 5 5 5",
  external: "M6 18 18 6M8 6h10v10",
  chevron: "m6 9 6 6 6-6",
  close: "m6 6 12 12m0-12L6 18",
  layers: "m2 8 10-5 10 5-10 5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  bank: "m2 8 10-5 10 5z M4 20h16M6 11v6m6-6v6m6-6v6",
  building: "M3 21h18M5 20V9h7m0 11V3h7v17M8 12v1m0 3v1m7-10h1m-1 4h1m-1 4h1",
}

export default function Icon({ name, size = 18 }) {
  return <svg aria-hidden="true" focusable="false" width={size} height={size} viewBox="0 0 24 24"
    fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d={paths[name]} />
  </svg>
}
