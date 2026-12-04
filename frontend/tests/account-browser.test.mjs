import assert from 'node:assert/strict'
import { marketFixture, verifyResearchWorkspace } from './research-workspace.mjs'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { dirname, extname, join, resolve, sep } from 'node:path'
import { test } from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'

const browserPath = process.env.MARKETLENS_TEST_BROWSER
  ?? 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const dist = resolve('dist')
const api = '/api/v1'
const ticker = 'RELIANCE.NS'
const unavailableTicker = 'UNAVAILABLE.NS'

async function until(check, description) {
  const deadline = Date.now() + 8000
  do {
    const result = await check()
    if (result) return result
    await delay(50)
  } while (Date.now() < deadline)
  throw new Error('Timed out waiting for ' + description)
}

// Resolved light-theme colors. Each case checks the value, signal and rendered color.
const neutralColor = 'rgb(86, 108, 117)'
const green = 'rgb(19, 108, 74)'
const red = 'rgb(174, 59, 72)'
const neutralText = 'rgb(23, 45, 55)'
const unavailable = ['Unavailable', null, neutralColor]
// JSON number syntax is preserved so the browser parses this as a non-finite number.
const overflow = JSON.rawJSON('1e309')
const indicatorCases = [
  ['SHORT.NS', { rsi: null, macd: null, macd_signal: null }, unavailable, unavailable],
  ['NOSIGNAL.NS', { macd: 0 }, unavailable, ['0', 'Unavailable', neutralColor]],
  ['INVALID.NS', { rsi: '10', macd: '1', macd_signal: 0 }, unavailable, unavailable],
  ['OVERFLOW.NS', { rsi: overflow, macd: overflow, macd_signal: 0 }, unavailable, unavailable],
  ['BADSIGNAL.NS', { rsi: 70, macd: 1, macd_signal: overflow }, ['70', 'Neutral', neutralText], ['1', 'Unavailable', neutralColor]],
  ['NOINDICATORS.NS', undefined, unavailable, unavailable],
  ['ZERO.NS', { rsi: 0, macd: 0, macd_signal: -1 }, ['0', 'Oversold', green], ['0', 'Bullish', green]],
  ['LOW.NS', { rsi: 25, macd: 0.5, macd_signal: 0 }, ['25', 'Oversold', green], ['0.5', 'Bullish', green]],
  ['STRONG.NS', { rsi: 71, macd: -1, macd_signal: 0 }, ['71', 'Overbought', red], ['-1', 'Bearish', red]],
  ['EQUAL.NS', { rsi: 30, macd: 0, macd_signal: 0 }, ['30', 'Neutral', neutralText], ['0', 'Bearish', red]],
]

function readIndicatorCards() {
  return [...document.querySelectorAll('main p')]
    .filter(label => ['RSI', 'MACD'].includes(label.textContent))
    .map(label => {
      const [, value, signal] = label.parentElement.children
      return [value.textContent, signal?.textContent ?? null, getComputedStyle(value).color]
    })
}

test('production account UI isolates old sessions and responses across two tabs', async t => {
  const profile = await mkdtemp(join(tmpdir(), 'marketlens-browser-'))
  let marketScenario = null
  let logins = 0
  let rotations = 0
  let latestSession
  let watchlistReads = 0
  let failWatchlistRead = false
  let foreignOwnerOnce = false
  const sessions = new Map()
  const saved = new Map()
  const rejected = []
  const holds = new Map()
  function holdNext(path) {
    let seen, release
    const started = new Promise(resolve => { seen = resolve })
    const wait = new Promise(resolve => { release = resolve })
    holds.set(path, { seen, wait })
    return { started, release }
  }
  async function pause(path, data) {
    const held = holds.get(path)
    if (!held) return
    holds.delete(path)
    held.seen(data)
    await held.wait
  }
  const server = createServer(async (req, res) => {
    const path = new URL(req.url, 'http://localhost').pathname
    const send = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
      res.end(JSON.stringify(body))
    }
    const key = /(?:^|;\s*)marketlens_session=([^;]+)/.exec(req.headers.cookie ?? '')?.[1]
    const session = sessions.get(key)
    const account = session?.active ? session.user : null
    const hasCsrf = account && req.headers['x-csrf-token'] === session.csrf
    const reject = () => {
      rejected.push(req.method + ' ' + path)
      return send(403, {})
    }

    if (path === api + '/auth/session') {
      const data = account ? { user: account, csrf_token: session.csrf } : { user: null }
      await pause('session', data)
      return send(200, data)
    }
    if (path === api + '/auth/google/login' || path.startsWith('/fixture/switch/')) {
      const redirect = path === api + '/auth/google/login'
      const id = redirect ? String(++logins) : path.split('/').at(-1)
      const nextKey = 'fixture-session-' + (++rotations)
      const csrf = 'fixture-csrf-' + rotations
      if (session) session.active = false
      latestSession = { user: { id, display_name: 'Test account ' + id }, csrf, active: true }
      sessions.set(nextKey, latestSession)
      if (!saved.has(id)) saved.set(id, new Set())
      const cookies = [
        'marketlens_session=' + nextKey + '; Path=/; HttpOnly; SameSite=Lax',
        // A legacy cookie may survive an upgrade. It must not authorize a stale tab.
        'marketlens_csrf=' + csrf + '; Path=/; SameSite=Lax',
      ]
      res.writeHead(redirect ? 303 : 204, { Location: '/', 'Set-Cookie': cookies })
      return res.end()
    }
    if (path === api + '/auth/logout') {
      if (req.headers.origin !== origin || (account && !hasCsrf)) return reject()
      if (session) session.active = false
      res.writeHead(204)
      return res.end()
    }
    if (path.startsWith(api + '/watchlist')) {
      if (!account) return send(401, {})
      const entries = saved.get(account.id)
      if (req.method === 'GET') {
        if (!hasCsrf) return reject()
        watchlistReads += 1
        if (failWatchlistRead) {
          failWatchlistRead = false
          return send(503, {})
        }
        const owner_id = foreignOwnerOnce ? 'foreign' : account.id
        const symbols = foreignOwnerOnce ? ['FOREIGN.NS'] : [...entries]
        foreignOwnerOnce = false
        const tickers = symbols.map(symbol => {
          const quote = marketScenario ? marketFixture('/quote/' + symbol)?.[1] : null
          return { ticker: symbol, current_price: quote?.current_price ?? null, change_percent: quote?.change_percent ?? null }
        })
        const data = { owner_id, count: symbols.length, tickers }
        await pause('watchlist', data)
        return send(200, data)
      }
      if (!hasCsrf || req.headers.origin !== origin) return reject()
      const symbol = decodeURIComponent(path.split('/').at(-1))
      if (req.method === 'POST' && !entries.has(symbol) && entries.size >= 25) {
        return send(409, { detail: {
          code: 'watchlist_limit_reached', limit: 25,
          message: 'Your watchlist is full (25 stocks). Remove a stock before adding another.',
        } })
      }
      if (req.method === 'POST') entries.add(symbol)
      if (req.method === 'DELETE') entries.delete(symbol)
      return send(200, { owner_id: account.id })
    }
    if (marketScenario) {
      const fixture = marketFixture(path.slice(api.length), marketScenario)
      if (fixture) {
        await pause(path.slice(api.length))
        return send(...fixture)
      }
    }
    const quotePrefix = api + '/quote/'
    if (path.startsWith(quotePrefix)) {
      const [symbol, resource] = path.slice(quotePrefix.length).split('/')
      const fixture = indicatorCases.find(([fixtureTicker]) => fixtureTicker === symbol)
      if (fixture) {
        if (resource === 'history') return send(200, [
          { date: '2026-01-01', close: 99 },
          { date: '2026-01-02', close: 100 },
        ])
        return send(200, { ticker: symbol, current_price: 100, change_percent: 0, volume: 123, indicators: fixture[1] })
      }
    }
    if (path === api + '/quote/' + ticker) {
      return send(200, { ticker, current_price: 100, change_percent: 0, indicators: { rsi: 45 } })
    }
    if (path === api + '/quote/' + unavailableTicker) {
      return send(200, { ticker: unavailableTicker, current_price: null, change_percent: null, indicators: { rsi: 45 } })
    }
    if (path.endsWith('/history')) return send(200, [])
    if (path === api + '/market/overview') return send(200, {
      NIFTY_50: { current_price: 100, change_percent: 0 },
      SENSEX: { current_price: null, change_percent: null },
    })
    if (path === api + '/market/movers') return send(200, { gainers: [], losers: [] })
    if (path === api + '/market/sector-breakdown') return send(200, [])
    if (path.startsWith(api + '/screener/preset/')) return send(200, { results: [
      { ticker, current_price: 100, change_percent: 0 },
      { ticker: unavailableTicker, current_price: 50, change_percent: null },
    ] })
    if (path === api + '/news') return send(200, { results: [
      { title: 'UTC headline', link: 'https://example.test/dated', publisher: 'Test feed', published: 'Jan 01, 2024' },
      { title: 'Undated headline', link: 'https://example.test/undated', publisher: 'Undated feed', published: null },
    ] })

    const file = resolve(dist, '.' + (path === '/' ? '/index.html' : path))
    if (!file.startsWith(dist + sep)) return send(404, {})
    try {
      const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml' }
      const body = await readFile(file)
      res.writeHead(200, { 'Content-Type': types[extname(file)] ?? 'application/octet-stream' })
      res.end(body)
    } catch {
      send(404, {})
    }
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const origin = 'http://127.0.0.1:' + server.address().port
  const browser = spawn(browserPath, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--disable-background-networking',
    '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank',
  ], { stdio: 'ignore', windowsHide: true })
  let browserError
  browser.on('error', error => { browserError = error })
  const sockets = []
  try {
    const debugPort = await until(async () => {
      if (browserError) throw browserError
      try {
        return (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split(/\r?\n/)[0]
      } catch (error) {
        if (error.code !== 'ENOENT' && error.code !== 'EBUSY') throw error
      }
    }, 'the browser debugger')
    const pages = () => fetch('http://127.0.0.1:' + debugPort + '/json/list').then(response => response.json())
    async function connectPage(targetId) {
      const page = await until(async () => (await pages()).find(
        entry => entry.type === 'page' && (!targetId || entry.id === targetId),
      ), 'the page target')
      const socket = new WebSocket(page.webSocketDebuggerUrl)
      sockets.push(socket)
      await once(socket, 'open')
      let sequence = 0
      const cdp = (method, params) => new Promise((resolveCommand, rejectCommand) => {
        const id = ++sequence
        const listener = event => {
          const message = JSON.parse(event.data)
          if (message.id !== id) return
          socket.removeEventListener('message', listener)
          if (message.error) rejectCommand(new Error(message.error.message))
          else resolveCommand(message.result)
        }
        socket.addEventListener('message', listener)
        socket.send(JSON.stringify({ id, method, params }))
      })
      const evaluate = async expression => {
        const result = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
        if (result.exceptionDetails) throw new Error(result.exceptionDetails.text)
        return result.result.value
      }
      const see = text => until(
        () => evaluate('document.body?.innerText.includes(' + JSON.stringify(text) + ')'), text,
      )
      const click = text => until(
        () => evaluate('(() => { const target = [...document.querySelectorAll("button, a")].find('
          + 'el => el.textContent.trim() === ' + JSON.stringify(text) + '); '
          + 'if (!target || target.disabled) return false; target.click(); return true })()'),
        text + ' to be enabled',
      )
      const search = async (symbol = ticker) => {
        await evaluate('(() => { const input = document.querySelector("input"); '
          + 'Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, '
          + JSON.stringify(symbol) + '); input.dispatchEvent(new Event("input", {bubbles:true})); })()')
        await click('Search')
      }

      await cdp('Emulation.setDeviceMetricsOverride', { width: 1440, height: 950, deviceScaleFactor: 1, mobile: false })
      await cdp('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] })
      await cdp('Network.enable')
      await cdp('Network.setCacheDisabled', { cacheDisabled: true })
      return { cdp, evaluate, see, click, search }
    }
    const { cdp, evaluate, see, click, search } = await connectPage()
    await cdp('Page.navigate', { url: origin + '/?auth=failed' })
    await see('Google sign-in failed. Please try again.')
    await see('Sign in with Google to save stocks')
    await see('NIFTY')
    await see('SENSEX')
    await see('Change unavailable')
    assert(await evaluate('[...document.querySelectorAll("main .index-foot .change")].some(p => p.textContent === "0.00%")'))
    await see('Jan 01, 2024')
    await see('Undated headline')
    assert(await evaluate('[...document.querySelectorAll("main a")].some(a => '
      + 'a.firstElementChild?.textContent === "Undated headline" && a.lastElementChild?.textContent === "Undated feed")'))
    assert.equal(await evaluate('location.search'), '')
    assert.equal(watchlistReads, 0)
    assert.equal(await evaluate('document.querySelector("a[href$=\\"/auth/google/login\\"]")?.getAttribute("href")'),
      api + '/auth/google/login')

    await click('Screener')
    await see(unavailableTicker)
    const changes = await evaluate('[...document.querySelectorAll("tbody tr")].map(tr => tr.cells[2].textContent)')
    assert.deepEqual(changes, ['0.00%', 'Unavailable'])

    await t.test('stock details render unavailable and finite indicator signals correctly', async () => {
      for (const [symbol, , expectedRsi, expectedMacd] of indicatorCases) {
        await search(symbol)
        await see(symbol)
        await see('6 Month Price Chart')
        const cards = await evaluate('(' + readIndicatorCards.toString() + ')()')
        assert.deepEqual(cards, [expectedRsi, expectedMacd], symbol)
      }
      await see('0.00% today')
      assert(await evaluate('[...document.querySelectorAll(".quote-stat")].some(stat => '
        + 'stat.querySelector(".caption").textContent === "Volume" && stat.querySelector("strong").textContent === "123")'))
      await see('Sign in to add to watchlist')
      await until(() => evaluate('Boolean(document.querySelector("main .recharts-line-curve"))'), 'the price line')
    })

    await search(unavailableTicker)
    await see('Change unavailable')
    await search()
    await see('0.00% today')
    await see('Sign in to add to watchlist')
    failWatchlistRead = true
    await click('Sign in to add to watchlist')
    await see('Test account 1')
    await see('Could not load watchlist.')
    await click('Retry watchlist')
    await see('No stocks yet.')
    await search()
    await see('+ Add to Watchlist')
    const full = saved.get('1')
    for (let index = 0; index < 25; index += 1) full.add('LIMIT' + index + '.NS')
    await click('+ Add to Watchlist')
    await see('Your watchlist is full (25 stocks). Remove a stock before adding another.')
    assert.equal(full.size, 25)
    assert(!full.has(ticker))
    full.delete('LIMIT0.NS')
    await click('+ Add to Watchlist')
    await see('Added to Watchlist')
    await see('Unavailable')
    assert(saved.get('1').has(ticker))

    const remove = () => evaluate('document.querySelector("[aria-label=\\"Remove RELIANCE.NS\\"]")?.click()')
    await remove()
    await see('+ Add to Watchlist')
    await click('+ Add to Watchlist')
    await see('Added to Watchlist')
    await click('Sign out')
    await see('Sign in to add to watchlist')
    assert.equal(await evaluate('document.querySelector("[aria-label=\\"Remove RELIANCE.NS\\"]")'), null)

    await click('Sign in with Google')
    await see('Test account 2')
    await see('No stocks yet.')
    assert(saved.get('1').has(ticker))
    const { targetId } = await cdp('Target.createTarget', { url: 'about:blank', background: true })
    const second = await connectPage(targetId)
    await second.cdp('Page.navigate', { url: origin + '/' })
    await second.see('Test account 2')
    await see('No stocks yet.')
    const switchInSecond = async (id, announce = false) => {
      const route = JSON.stringify('/fixture/switch/' + id)
      assert.equal(await second.evaluate('fetch(' + route + ', {method:"POST"}).then(r => r.status)'), 204)
      if (announce) {
        await second.cdp('Page.navigate', { url: origin + '/' })
        await second.see('Test account ' + id)
      }
    }

    await search()
    await see('+ Add to Watchlist')
    await switchInSecond('3')
    await click('+ Add to Watchlist')
    await see('Test account 3')
    assert(!saved.get('3').has(ticker))
    assert(rejected.includes('POST ' + api + '/watchlist/' + ticker))

    await click('+ Add to Watchlist')
    await see('Added to Watchlist')
    saved.set('4', new Set([ticker]))
    await switchInSecond('4')
    await remove()
    await see('Test account 4')
    assert(saved.get('4').has(ticker))
    assert(rejected.includes('DELETE ' + api + '/watchlist/' + ticker))

    await switchInSecond('5')
    await click('Sign out')
    await see('Test account 5')
    assert(latestSession.active)
    assert(rejected.includes('POST ' + api + '/auth/logout'))

    const asideContains = text => evaluate('document.querySelector("aside")?.innerText.includes('
      + JSON.stringify(text) + ')')
    await evaluate('window.privateMarkers = []; new MutationObserver(() => { '
      + 'window.privateMarkers.push(document.querySelector("aside")?.innerText); '
      + '}).observe(document.querySelector("aside"), {subtree:true, childList:true, characterData:true});')

    // A response with mismatched ownership is invalid even when no tab has signaled a change.
    foreignOwnerOnce = true
    await click('+ Add to Watchlist')
    await see('Added to Watchlist')
    assert(!await evaluate('window.privateMarkers.some(text => text.includes("FOREIGN.NS"))'))

    saved.get('5').add('OLDACCOUNT.NS')
    const switchedRead = holdNext('watchlist')
    await remove()
    const switchedData = await switchedRead.started
    assert.equal(switchedData.owner_id, '5')
    assert(switchedData.tickers.some(row => row.ticker === 'OLDACCOUNT.NS'))
    saved.set('6', new Set(['NEWACCOUNT.NS']))
    await switchInSecond('6', true)
    await see('Test account 6')
    await see('NEWACCOUNT.NS')
    assert(!await asideContains(ticker))
    switchedRead.release()
    await delay(100)
    assert(await asideContains('NEWACCOUNT.NS'))
    assert(!await evaluate('window.privateMarkers.some(text => text.includes("OLDACCOUNT.NS"))'))

    const rotatedRead = holdNext('watchlist')
    await click('+ Add to Watchlist')
    const oldData = await rotatedRead.started
    assert.equal(oldData.owner_id, '6')
    assert(oldData.tickers.some(row => row.ticker === ticker))
    const previousCsrf = latestSession.csrf
    saved.set('6', new Set(['NEWSESSION.NS']))
    await switchInSecond('6', true)
    await see('NEWSESSION.NS')
    assert.notEqual(latestSession.csrf, previousCsrf)
    rotatedRead.release()
    await delay(100)
    assert(await asideContains('NEWSESSION.NS'))
    assert(!await asideContains('NEWACCOUNT.NS'))
    assert(!await asideContains(ticker))

    latestSession.active = false
    const expiredPoll = holdNext('session')
    await evaluate('window.dispatchEvent(new Event("focus"))')
    assert.deepEqual(await expiredPoll.started, { user: null })
    await switchInSecond('7', true)
    await see('Test account 7')
    expiredPoll.release()
    await delay(100)
    assert(await asideContains('Test account 7'))
    assert(!await asideContains('NEWSESSION.NS'))

    // The same broadcast sent after logout clears both tabs.
    await second.click('Sign out')
    await see('Sign in to add to watchlist')
    await second.see('Sign in with Google to save stocks')

    await t.test('research journeys, themes and responsive layouts', async () => {
      marketScenario = 'normal'
      saved.set('3', new Set(['INFY.NS', 'TATASTEEL.NS']))
      await verifyResearchWorkspace({ cdp, evaluate, see, click, search, until, origin, holdNext,
        setScenario: value => { marketScenario = value },
      })
    })
  } finally {
    for (const socket of sockets) socket.close()
    if (browser.pid && browser.exitCode === null) {
      const exited = once(browser, 'exit')
      browser.kill()
      await exited
    }
    server.closeAllConnections()
    await new Promise(resolveClose => server.close(resolveClose))
    assert.equal(dirname(resolve(profile)), resolve(tmpdir()))
    assert(profile.startsWith(join(tmpdir(), 'marketlens-browser-')))
    await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 })
  }
})
