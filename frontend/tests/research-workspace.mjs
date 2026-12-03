import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'

// Synthetic public market responses, used only by the production-bundle browser test.
const quotes = [
  ['RELIANCE.NS', 1428.75, 2.46], ['TATAMOTORS.NS', 714.60, 2.12],
  ['INFY.NS', 1609.40, 1.85], ['HDFCBANK.NS', 975.25, 1.62], ['LT.NS', 3847.10, 1.38],
  ['TATASTEEL.NS', 161.85, -2.14], ['WIPRO.NS', 251.60, -1.82], ['ITC.NS', 429.45, -1.59],
  ['MARUTI.NS', 12583.80, -1.27], ['ONGC.NS', 248.20, -0.96],
].map(([ticker, current_price, change_percent]) => ({ ticker, current_price, change_percent }))

const history = Array.from({ length: 182 }, (_, day) => {
  const date = new Date(Date.UTC(2025, 6, 1 + day))
  if ([0, 6].includes(date.getUTCDay())) return null
  const close = 1280 + day * 0.78 + 25 * Math.sin(day / 10) + 13 * Math.sin(day / 3.1) + 8 * Math.sin(day * 2.3)
  return { date: date.toISOString().slice(0, 10), close: Number(close.toFixed(2)) }
}).filter(Boolean)
history.at(-1).close = quotes[0].current_price

const news = [
  ['Banking shares advance as lenders report quarterly business updates', 'Market Desk'],
  ['Technology stocks in focus ahead of earnings season', 'Equity Review'],
  ['Automakers release monthly sales figures across vehicle segments', 'Industry Brief'],
  ['Energy companies outline capital spending plans for the year', null],
].map(([title, publisher], index) => ({
  title, publisher, published: index === 3 ? null : 'Dec 30, 2025',
  link: index === 3 ? null : 'https://example.test/article/' + index,
}))

export function marketFixture(path, scenario = 'normal') {
  if (scenario === 'error' && path.startsWith('/market/')) return [503, {}]
  if (path === '/market/overview') return [200, {
    NIFTY_50: { current_price: 24836.55, change_percent: 0.68 },
    BANK_NIFTY: { current_price: 55214.80, change_percent: 0.9 },
    SENSEX: { current_price: 81207.17, change_percent: -0.1 },
  }]
  if (path === '/market/movers') return [200, { gainers: quotes.slice(0, 5), losers: quotes.slice(5) }]
  if (path === '/news') {
    if (scenario === 'error') return [503, {}]
    return [200, { results: scenario === 'empty' ? [] : news }]
  }
  if (path === '/market/sector-breakdown') return [200, [
    ['Financial Services', 1.38, 11], ['Information Technology', 0.96, 5], ['Automobile', 0.71, 6],
    ['Capital Goods', 0.42, 3], ['Consumer Goods', 0, 4], ['Healthcare', -0.24, 4],
    ['Oil & Gas', -0.68, 5], ['Metals', -1.12, 4], ['Telecom', null, 0],
  ].map(([sector, avg_change_percent, stock_count]) => ({ sector, avg_change_percent, stock_count }))]
  if (path.startsWith('/screener/preset/')) {
    if (scenario === 'error') return [503, {}]
    const breakout = path.endsWith('/breakout_watch')
    const stocks = breakout ? quotes.slice(0, 3) : quotes.slice(5, 9)
    return [200, { results: scenario === 'empty' ? [] : stocks.map((stock, index) => ({
      ...stock, rsi: (breakout ? 52 : 24) + index, ema20: stock.current_price - 5,
      ema50: stock.current_price - 10, macd: breakout ? 4.8 : -1.78,
    })) }]
  }
  if (path.startsWith('/quote/')) {
    const [, , ticker, resource] = path.split('/')
    const quote = quotes.find(stock => stock.ticker === ticker)
    if (!quote) return [404, {}]
    if (resource === 'history') return [200, ticker === quotes[0].ticker ? history : []]
    return [200, { ...quote, volume: 12854620, previous_close: 1394.45,
      indicators: { rsi: 58.64, ema20: 1403.28, ema50: 1376.51, macd: 12.82, macd_signal: 10.14 } }]
  }
  return null
}

export async function verifyResearchWorkspace({ cdp, evaluate, see, click, search, until, origin, holdNext, setScenario }) {
  const output = process.env.MARKETLENS_SCREENSHOT_DIR
  if (output) await mkdir(output, { recursive: true })
  async function capture(name) {
    if (!output) return
    await evaluate('new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
    const params = { format: 'png' }
    if (!name.includes('mobile')) {
      const { cssContentSize } = await cdp('Page.getLayoutMetrics')
      params.captureBeyondViewport = true
      params.clip = { ...cssContentSize, scale: 1 }
    }
    const { data } = await cdp('Page.captureScreenshot', params)
    await writeFile(join(output, name + '.png'), Buffer.from(data, 'base64'))
  }
  async function viewport(width, height = 950) {
    const mobile = width <= 390
    await cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile })
    await cdp('Emulation.setTouchEmulationEnabled', { enabled: mobile })
    // Recharts sizes its SVG in a ResizeObserver after the viewport change.
    await evaluate('new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
  }
  const systemTheme = value => cdp('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-color-scheme', value }],
  })
  const background = () => evaluate('getComputedStyle(document.documentElement).backgroundColor')
  const go = () => cdp('Page.navigate', { url: origin + '/' })
  const assertFits = async (description) => {
    assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'), description + ' overflows the page')
    assert(await evaluate('[...document.querySelectorAll(".mover-list table, .recharts-responsive-container")].every(el => '
      + 'el.getBoundingClientRect().right <= el.parentElement.getBoundingClientRect().right + 1)'), description + ' clips content')
  }
  async function assertMatchingBenchmarks() {
    const styles = await evaluate(`[...document.querySelectorAll('.index-card')].map(card => {
      const { backgroundColor, borderColor, color, padding } = getComputedStyle(card)
      const { fontSize, fontWeight } = getComputedStyle(card.querySelector('.index-value'))
      return [backgroundColor, borderColor, color, padding, fontSize, fontWeight]
    })`)
    assert.equal(styles.length, 3)
    assert.deepEqual(styles, [styles[0], styles[0], styles[0]])
  }
  const toggle = () => evaluate('document.querySelector(".theme-toggle").click()')
  const publicReads = () => evaluate('performance.getEntriesByType("resource").filter(r => r.name.includes("/api/v1/")).length')
  await cdp('Page.bringToFront')
  await systemTheme('dark')
  await go()
  await see('24,836.55')
  await see(news[0].title)
  assert.equal(await background(), 'rgb(16, 26, 33)')
  assert.equal(await evaluate('localStorage.getItem("marketlens-theme")'), null)
  await systemTheme('light')
  await until(async () => (await background()) === 'rgb(244, 246, 247)', 'system theme change')
  for (const width of [1920, 1440, 1024, 768, 390]) {
    await viewport(width)
    await assertFits('overview at ' + width)
  }
  await viewport(1440)
  assert(await evaluate('[...document.querySelectorAll(".news-card a")].every(a => a.target === "_blank" && a.relList.contains("noopener") && a.relList.contains("noreferrer"))'))
  assert.equal(await evaluate('document.querySelectorAll(".news-card:last-child a").length'), 0)
  assert(await evaluate('document.querySelector(".wordmark img").naturalWidth > 0'))
  await assertMatchingBenchmarks()
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.index-foot .change')].map(change => change.textContent)`),
    ['+0.68%', '+0.90%', '-0.10%'])
  await capture('01-overview-light')
  const reads = await publicReads()
  await toggle()
  await until(async () => (await background()) === 'rgb(16, 26, 33)', 'dark toggle')
  assert.equal(await publicReads(), reads)
  await assertMatchingBenchmarks()
  await capture('02-overview-dark')
  await go()
  await see(news[0].title)
  assert.equal(await background(), 'rgb(16, 26, 33)')
  assert.deepEqual(await evaluate('Object.keys(localStorage)'), ['marketlens-theme'])
  await click('RELIANCE.NS')
  await see('1,28,54,620')
  await until(() => evaluate('Boolean(document.querySelector(".recharts-line-curve"))'), 'six-month closing prices')
  await capture('04-stock-dark')
  await toggle()
  await capture('03-stock-light')
  for (const width of [1920, 1440, 1024, 768, 390]) {
    await viewport(width)
    await assertFits('stock detail at ' + width)
    assert(await evaluate('document.querySelector(".recharts-surface").getBoundingClientRect().width > 200'))
  }
  const chart = await evaluate('document.querySelector(".recharts-line-curve").getBoundingClientRect().toJSON()')
  await cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: chart.x + chart.width / 2, y: chart.y + chart.height / 2 })
  await until(() => evaluate('getComputedStyle(document.querySelector(".recharts-tooltip-wrapper")).visibility === "visible"'), 'chart tooltip')
  await viewport(1440)
  await click('Screener')
  await see('4 stocks match')
  await see('Financial Services')
  assert(await evaluate('[...document.querySelectorAll(".sector-tile")].some(tile => tile.innerText.includes("11 stocks"))'))
  const slowScan = holdNext('/screener/preset/breakout_watch')
  await click('Breakout Watch')
  await slowScan.started
  try {
    await see('Scanning NIFTY 50')
    await click('Oversold')
    await see('4 stocks match')
  } finally {
    slowScan.release()
  }
  await click('Breakout Watch')
  await see('3 stocks match')
  await capture('05-screener')
  for (const width of [1920, 1440, 1024, 768, 390]) {
    await viewport(width)
    await assertFits('screener at ' + width)
  }
  assert(await evaluate('document.querySelector(".table-scroll").scrollWidth > document.querySelector(".table-scroll").clientWidth'))
  await evaluate('document.querySelector(".table-scroll").scrollLeft = 180')
  assert(await evaluate('document.querySelector(".table-scroll").scrollLeft > 0'))
  await click('INFY.NS')
  await see('Price history unavailable.')
  await click('Back to screener')
  await see('3 stocks match')
  assert.equal(await evaluate('document.querySelector(".segmented [aria-pressed=true]").textContent'), 'Breakout Watch')
  await click('Overview')
  await viewport(390, 844)
  await see(news[0].title)
  assert.equal(await evaluate('getComputedStyle(document.querySelector("aside")).display'), 'none')
  await capture('06-mobile-overview')
  await evaluate('document.querySelector(".rail-toggle").focus()')
  assert.equal(await evaluate('document.activeElement.className'), 'rail-toggle')
  for (const type of ['rawKeyDown', 'keyUp']) {
    await cdp('Input.dispatchKeyEvent', { type, key: ' ', code: 'Space', windowsVirtualKeyCode: 32 })
  }
  await see('Sign in with Google to save stocks')
  assert.equal(await evaluate('document.querySelector(".rail-toggle").getAttribute("aria-expanded")'), 'true')
  await click('Sign in with Google')
  await until(() => evaluate('document.querySelector(".identity")?.textContent.includes("Test account 3")'), 'mock Google return')
  await click('Watchlist & account')
  await see('Test account 3')
  await search('  reliance.ns  ')
  await see('+ Add to Watchlist')
  await click('+ Add to Watchlist')
  await see('Added to Watchlist')
  await click('Watchlist & account')
  await see('TATASTEEL.NS')
  await capture('07-mobile-watchlist')

  await viewport(1440, 320)
  await evaluate(`(() => {
    window.scrollTo(0, document.documentElement.scrollHeight)
    const list = document.querySelector('.rail > section')
    list.scrollTop = list.scrollHeight
  })()`)
  assert(await evaluate(`(() => {
    const masthead = document.querySelector('.masthead').getBoundingClientRect()
    const heading = document.querySelector('.rail-heading').getBoundingClientRect()
    return scrollY > 0 && document.querySelector('.rail > section').scrollTop > 0 && heading.top >= masthead.bottom
  })()`), 'The watchlist heading clears the masthead at the end of the page')
  const scrollbar = () => evaluate("getComputedStyle(document.querySelector('.rail > section')).scrollbarColor")
  assert.equal(await scrollbar(), 'rgb(86, 108, 117) rgb(242, 246, 246)')
  await toggle()
  assert.equal(await scrollbar(), 'rgb(161, 181, 188) rgb(33, 50, 59)')
  await toggle()
  await viewport(390, 844)
  await evaluate('window.scrollTo(0, 0)')

  await evaluate('[...document.querySelectorAll(".watch-stock")].find(el => el.textContent.startsWith("RELIANCE.NS")).click()')
  assert.equal(await evaluate('document.querySelector(".rail-toggle").getAttribute("aria-expanded")'), 'false')
  await click('Watchlist & account')
  await evaluate(`document.querySelector('[aria-label="Remove RELIANCE.NS"]').click()`)
  await see('+ Add to Watchlist')
  assert.equal(await evaluate(`document.querySelector('[aria-label="Remove RELIANCE.NS"]')`), null)
  await click('Sign out')
  await see('Sign in to add to watchlist')
  await search('UNKNOWN.NS')
  await see('Could not find stock.')
  setScenario('empty')
  await click('Overview')
  await see('No market news available right now.')
  await click('Screener')
  await see('No stocks match this screen right now.')
  setScenario('error')
  await click('Overview')
  await see('Could not load market data.')
  await see('Could not load top movers.')
  await see('Could not load market news.')
  await click('Screener')
  await see('Could not load sector breakdown.')
  await see('Could not load screener results.')
}
