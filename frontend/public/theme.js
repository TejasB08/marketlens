// Apply an explicit preference before first paint. CSS follows the OS by default.
try {
  const theme = localStorage.getItem("marketlens-theme")
  if (theme === "dark" || theme === "light") document.documentElement.dataset.theme = theme
} catch {
  // Browser storage may be unavailable in a restricted browsing context.
}
