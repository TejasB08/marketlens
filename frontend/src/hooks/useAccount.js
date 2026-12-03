import { useCallback, useEffect, useRef, useState } from "react"
import { addToWatchlist, getSession, getWatchlist, logout, removeFromWatchlist } from "../services/api"

const EMPTY_WATCHLIST = { items: [], status: "idle", error: null, mutationError: null }
const CHECKING_SESSION = { status: "loading", user: null, csrfToken: null }
const SESSION_CHANGED = "session-changed"

function isSessionRejection(error) {
  return error.response?.status === 401 || error.response?.status === 403
}

export function useAccount() {
  const [auth, setAuth] = useState(CHECKING_SESSION)
  const [sessionRetry, setSessionRetry] = useState(0)
  const [signingOut, setSigningOut] = useState(false)
  const [logoutError, setLogoutError] = useState(false)
  const [watchlist, setWatchlist] = useState(EMPTY_WATCHLIST)
  const [watchlistRevision, setWatchlistRevision] = useState(0)
  const [pendingTicker, setPendingTicker] = useState(null)
  const { csrfToken } = auth
  const userId = auth.user?.id ?? null
  const activeSession = useRef(null)
  const generation = useRef(0)
  const activeMutation = useRef(null)
  const channel = useRef(null)
  const announceInitialSession = useRef(true)

  const resetPrivateState = useCallback(() => {
    generation.current += 1
    activeSession.current = null
    activeMutation.current = null
    setPendingTicker(null)
    setSigningOut(false)
    setLogoutError(false)
    setWatchlist(EMPTY_WATCHLIST)
  }, [])

  const retrySession = useCallback(() => {
    resetPrivateState()
    setAuth(CHECKING_SESSION)
    setSessionRetry(value => value + 1)
  }, [resetPrivateState])

  useEffect(() => {
    if (typeof BroadcastChannel !== "function") return
    const connection = new BroadcastChannel("marketlens-auth")
    channel.current = connection
    connection.onmessage = ({ data }) => {
      if (data === SESSION_CHANGED) retrySession()
    }
    return () => {
      channel.current = null
      connection.close()
    }
  }, [retrySession])

  useEffect(() => {
    let controller
    const checkSession = () => {
      controller?.abort()
      const request = new AbortController()
      controller = request
      const current = generation.current
      getSession(request.signal).then(({ user, csrf_token: token }) => {
        if (request.signal.aborted || current !== generation.current) return
        if (user && (typeof token !== "string" || !token)) {
          resetPrivateState()
          setAuth({ ...CHECKING_SESSION, status: "error" })
          return
        }
        const nextToken = user ? token : null
        const previous = activeSession.current
        if ((previous?.id ?? null) !== (user?.id ?? null) || (previous?.token ?? null) !== nextToken) {
          resetPrivateState()
          if (user) {
            activeSession.current = { id: user.id, token: nextToken }
            setWatchlist({ ...EMPTY_WATCHLIST, status: "loading" })
          }
        }
        setAuth({ status: "ready", user, csrfToken: nextToken })
        if (announceInitialSession.current) {
          announceInitialSession.current = false
          if (user) channel.current?.postMessage(SESSION_CHANGED)
        }
      }).catch(() => {
        if (!request.signal.aborted && current === generation.current) {
          setAuth(previous => previous.status === "ready" ? previous : { ...CHECKING_SESSION, status: "error" })
        }
      })
    }
    checkSession()
    window.addEventListener("focus", checkSession)
    const timer = window.setInterval(() => {
      if (activeSession.current && document.visibilityState === "visible") checkSession()
    }, 60_000)
    return () => {
      controller?.abort()
      window.removeEventListener("focus", checkSession)
      window.clearInterval(timer)
    }
  }, [sessionRetry, resetPrivateState])

  useEffect(() => {
    if (!userId || !csrfToken || activeSession.current?.token !== csrfToken) return
    const controller = new AbortController()
    const current = generation.current
    getWatchlist(csrfToken, controller.signal).then(({ owner_id, tickers }) => {
      if (controller.signal.aborted || current !== generation.current) return
      if (owner_id !== userId) {
        retrySession()
        return
      }
      setWatchlist(previous => ({ ...previous, items: tickers, status: "ready", error: null }))
    }).catch(error => {
      if (controller.signal.aborted || current !== generation.current) return
      if (isSessionRejection(error)) {
        retrySession()
      } else {
        setWatchlist(previous => ({ ...previous, status: "error", error: "Could not load watchlist." }))
      }
    })
    return () => controller.abort()
  }, [userId, csrfToken, watchlistRevision, sessionRetry, retrySession])

  const refreshWatchlist = () => {
    setWatchlist(previous => ({ ...previous, status: "loading", error: null }))
    setWatchlistRevision(value => value + 1)
  }

  const signOut = async () => {
    if (!csrfToken || activeSession.current?.token !== csrfToken || signingOut) return
    setSigningOut(true)
    setLogoutError(false)
    const current = generation.current
    try {
      await logout(csrfToken)
      if (current === generation.current) {
        channel.current?.postMessage(SESSION_CHANGED)
        retrySession()
      }
    } catch (error) {
      if (current === generation.current) {
        if (isSessionRejection(error)) retrySession()
        else setLogoutError(true)
      }
    } finally {
      if (current === generation.current) setSigningOut(false)
    }
  }

  const changeWatchlist = async (ticker, action) => {
    if (!csrfToken || activeSession.current?.token !== csrfToken || activeMutation.current || signingOut) return
    const request = Symbol()
    const current = generation.current
    activeMutation.current = request
    setPendingTicker(ticker)
    setWatchlist(previous => ({ ...previous, mutationError: null }))
    try {
      const { owner_id } = await (action === "add"
        ? addToWatchlist(ticker, csrfToken)
        : removeFromWatchlist(ticker, csrfToken))
      if (current !== generation.current) return
      if (owner_id !== userId) {
        retrySession()
        return
      }
      if (action === "remove") {
        setWatchlist(previous => ({
          ...previous, items: previous.items.filter(stock => stock.ticker !== ticker),
        }))
      }
      refreshWatchlist()
    } catch (error) {
      if (current !== generation.current) return
      if (isSessionRejection(error)) {
        retrySession()
      } else {
        const detail = error.response?.data?.detail
        const atLimit = error.response?.status === 409 && detail?.code === "watchlist_limit_reached"
        const message = atLimit && typeof detail.message === "string"
          ? detail.message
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
    user: auth.user, status: auth.status, retrySession, signOut, signingOut, logoutError,
    watchlist, refreshWatchlist, changeWatchlist, pendingTicker,
  }
}
