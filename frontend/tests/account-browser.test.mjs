import assert from 'node:assert/strict'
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

async function until(check, description) {
  const deadline = Date.now() + 8000
  do {
    const result = await check()
    if (result) return result
    await delay(50)
  } while (Date.now() < deadline)
  throw new Error('Timed out waiting for ' + description)
}

test('account controls, private watchlist and session expiration in the production UI', async () => {
  const profile = await mkdtemp(join(tmpdir(), 'marketlens-browser-'))
  let account = null
  let logins = 0
  let watchlistReads = 0
  let rejectWatchlist = false
  let failWatchlistRead = false
  const saved = new Map()
  const server = createServer(async (req, res) => {
    const path = new URL(req.url, 'http://localhost').pathname
    const send = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify(body))
    }
    const hasCsrf = req.headers['x-csrf-token'] === 'browser-fixture' && req.headers.origin === origin

    if (path === api + '/auth/session') return send(200, { user: account })
    if (path === api + '/auth/google/login') {
      const id = String(++logins)
      account = { id, display_name: 'Test account ' + id }
      saved.set(id, new Set())
      res.writeHead(303, { Location: '/', 'Set-Cookie': 'marketlens_csrf=browser-fixture; Path=/; SameSite=Lax' })
      return res.end()
    }
    if (path === api + '/auth/logout') {
      if (!hasCsrf) return send(403, {})
      account = null
      res.writeHead(204, { 'Set-Cookie': 'marketlens_csrf=; Path=/; Max-Age=0' })
      return res.end()
    }
    if (path.startsWith(api + '/watchlist')) {
      if (!account || rejectWatchlist) {
        account = null
        return send(401, {})
      }
      const entries = saved.get(account.id)
      if (req.method === 'GET') {
        watchlistReads += 1
        if (failWatchlistRead) {
          failWatchlistRead = false
          return send(503, {})
        }
        return send(200, { count: entries.size, tickers: [...entries].map(symbol => ({
          ticker: symbol, current_price: null, change_percent: null,
        })) })
      }
      if (!hasCsrf) return send(403, {})
      const symbol = decodeURIComponent(path.split('/').at(-1))
      if (req.method === 'POST') entries.add(symbol)
      if (req.method === 'DELETE') entries.delete(symbol)
      return send(200, {})
    }
    if (path === api + '/quote/' + ticker) {
      return send(200, { ticker, current_price: 100, change_percent: 1, indicators: { rsi: 45 } })
    }
    if (path.endsWith('/history')) return send(200, [])
    if (path === api + '/market/overview') return send(200, { NIFTY: { current_price: 100, change_percent: 1 } })
    if (path === api + '/market/movers') return send(200, { gainers: [], losers: [] })
    if (path === api + '/news') return send(200, { results: [] })

    const file = resolve(dist, '.' + (path === '/' ? '/index.html' : path))
    if (!file.startsWith(dist + sep)) return send(404, {})
    try {
      const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }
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
  let socket
  try {
    const debugPort = await until(async () => {
      if (browserError) throw browserError
      try {
        return (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split(/\r?\n/)[0]
      } catch (error) {
        if (error.code !== 'ENOENT') throw error
      }
    }, 'the browser debugger')
    const pages = await (await fetch('http://127.0.0.1:' + debugPort + '/json/list')).json()
    socket = new WebSocket(pages.find(page => page.type === 'page').webSocketDebuggerUrl)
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
      const result = await cdp('Runtime.evaluate', { expression, returnByValue: true })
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
    const search = async () => {
      await evaluate('const input = document.querySelector("input"); '
        + 'Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, '
        + JSON.stringify(ticker) + '); input.dispatchEvent(new Event("input", {bubbles:true}));')
      await click('Search')
    }

    await cdp('Page.navigate', { url: origin + '/?auth=failed' })
    await see('Google sign-in failed. Please try again.')
    await see('Sign in with Google to save stocks')
    await see('NIFTY')
    assert.equal(await evaluate('location.search'), '')
    assert.equal(watchlistReads, 0)
    assert.equal(await evaluate('document.querySelector("a[href$=\\"/auth/google/login\\"]")?.getAttribute("href")'),
      api + '/auth/google/login')

    await search()
    await see('Sign in to add to watchlist')
    failWatchlistRead = true
    await click('Sign in to add to watchlist')
    await see('Test account 1')
    await see('Could not load watchlist.')
    await click('Retry watchlist')
    await see('No stocks yet.')
    await search()
    await see('+ Add to Watchlist')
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
    await search()
    await see('+ Add to Watchlist')
    await click('+ Add to Watchlist')
    await see('Added to Watchlist')
    rejectWatchlist = true
    await remove()
    await see('Sign in to add to watchlist')
    assert.equal(await evaluate('document.querySelector("[aria-label=\\"Remove RELIANCE.NS\\"]")'), null)
  } finally {
    socket?.close()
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
