import { useCallback, useEffect, useRef, useState } from "react"
import { addToWatchlist, getSession, getWatchlist, logout, removeFromWatchlist } from "../services/api"

const EMPTY_WATCHLIST = { items: [], status: "idle", error: null, mutationError: null }

export function useAccount() {
  const [auth, setAuth] = useState({ status: "loading", user: null })
  const [sessionRetry, setSessionRetry] = useState(0)
  const [signingOut, setSigningOut] = useState(false)
  const [logoutError, setLogoutError] = useState(false)
  const [watchlist, setWatchlist] = useState(EMPTY_WATCHLIST)
  const [watchlistRevision, setWatchlistRevision] = useState(0)
  const [pendingTicker, setPendingTicker] = useState(null)
  const userId = auth.user?.id ?? null
  const activeUser = useRef(null)
  const generation = useRef(0)
  const activeMutation = useRef(null)

  const setActiveUser = useCallback((user) => {
    const nextId = user?.id ?? null
    if (activeUser.current !== nextId) {
      generation.current += 1
      activeUser.current = nextId
      activeMutation.current = null
      setPendingTicker(null)
      setLogoutError(false)
      setWatchlist(nextId ? { ...EMPTY_WATCHLIST, status: "loading" } : EMPTY_WATCHLIST)
    }
    setAuth({ status: "ready", user })
  }, [])

  useEffect(() => {
    let controller
    const checkSession = () => {
      controller?.abort()
      const request = new AbortController()
      controller = request
      const current = generation.current
      getSession(request.signal).then(({ user }) => {
        if (!request.signal.aborted && current === generation.current) setActiveUser(user)
      }).catch(() => {
        if (!request.signal.aborted && current === generation.current) {
          setAuth(previous => previous.status === "ready" ? previous : { status: "error", user: null })
        }
      })
    }
    checkSession()
    window.addEventListener("focus", checkSession)
    const timer = window.setInterval(() => {
      if (activeUser.current && document.visibilityState === "visible") checkSession()
    }, 60_000)
    return () => {
      controller?.abort()
      window.removeEventListener("focus", checkSession)
      window.clearInterval(timer)
    }
  }, [sessionRetry, setActiveUser])

  useEffect(() => {
    if (!userId) return
    const controller = new AbortController()
    const current = generation.current
    getWatchlist(controller.signal).then(({ tickers }) => {
      if (!controller.signal.aborted && current === generation.current) {
        setWatchlist(previous => ({ ...previous, items: tickers, status: "ready", error: null }))
      }
    }).catch(error => {
      if (controller.signal.aborted || current !== generation.current) return
      if (error.response?.status === 401) {
        setActiveUser(null)
      } else {
        setWatchlist(previous => ({ ...previous, status: "error", error: "Could not load watchlist." }))
      }
    })
    return () => controller.abort()
  }, [userId, watchlistRevision, setActiveUser])

  const retrySession = () => {
    setAuth({ status: "loading", user: null })
    setSessionRetry(value => value + 1)
  }

  const refreshWatchlist = () => {
    setWatchlist(previous => ({ ...previous, status: "loading", error: null }))
    setWatchlistRevision(value => value + 1)
  }

  const signOut = async () => {
    setSigningOut(true)
    setLogoutError(false)
    const current = generation.current
    try {
      await logout()
      if (current === generation.current) setActiveUser(null)
    } catch (error) {
      if (current === generation.current) {
        if (error.response?.status === 401) setActiveUser(null)
        else setLogoutError(true)
      }
    } finally {
      setSigningOut(false)
    }
  }

  const changeWatchlist = async (ticker, action) => {
    if (!userId || activeMutation.current || signingOut) return
    const request = Symbol()
    const current = generation.current
    activeMutation.current = request
    setPendingTicker(ticker)
    setWatchlist(previous => ({ ...previous, mutationError: null }))
    try {
      await (action === "add" ? addToWatchlist(ticker) : removeFromWatchlist(ticker))
      if (current !== generation.current) return
      if (action === "remove") {
        setWatchlist(previous => ({
          ...previous, items: previous.items.filter(stock => stock.ticker !== ticker),
        }))
      }
      refreshWatchlist()
    } catch (error) {
      if (current !== generation.current) return
      if (error.response?.status === 401) {
        setActiveUser(null)
      } else {
        const message = error.response?.status === 403
          ? "Could not verify your session. Reload the page and try again."
          : `Could not ${action} ${ticker} ${action === "add" ? "to" : "from"} your watchlist.`
        setWatchlist(previous => ({ ...previous, mutationError: message }))
      }
    } finally {
      if (activeMutation.current === request) {
        activeMutation.current = null
        setPendingTicker(null)
      }
    }
  }

  return {
    ...auth, retrySession, signOut, signingOut, logoutError,
    watchlist, refreshWatchlist, changeWatchlist, pendingTicker,
  }
}
