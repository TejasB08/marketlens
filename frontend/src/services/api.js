import axios from 'axios'

const BASE_URL = '/api/v1'

export const GOOGLE_LOGIN_URL = `${BASE_URL}/auth/google/login`

function csrfConfig() {
  const cookieName = window.location.protocol === 'https:'
    ? '__Host-marketlens_csrf'
    : 'marketlens_csrf'
  const prefix = `${cookieName}=`
  const cookie = document.cookie.split(';').map(value => value.trim())
    .find(value => value.startsWith(prefix))
  return { headers: { 'X-CSRF-Token': cookie?.slice(prefix.length) ?? '' } }
}

export const getSession = async (signal) => {
  const response = await axios.get(`${BASE_URL}/auth/session`, { signal })
  return response.data
}

export const logout = () => axios.post(`${BASE_URL}/auth/logout`, null, csrfConfig())

export const getQuote = async (ticker) => {
  const response = await axios.get(`${BASE_URL}/quote/${encodeURIComponent(ticker)}`)
  return response.data
}

export const getMarketOverview = async () => {
  const response = await axios.get(`${BASE_URL}/market/overview`)
  return response.data
}

export const getHistory = async (ticker) => {
  const response = await axios.get(`${BASE_URL}/quote/${encodeURIComponent(ticker)}/history`)
  return response.data
}

export const scanUniverse = async () => {
  const response = await axios.get(`${BASE_URL}/screener/scan`)
  return response.data
}

export const runPreset = async (presetName) => {
  const response = await axios.get(`${BASE_URL}/screener/preset/${presetName}`)
  return response.data
}

export const getTopMovers = async (limit = 5) => {
  const response = await axios.get(`${BASE_URL}/market/movers?limit=${limit}`)
  return response.data
}

export const getSectorBreakdown = async () => {
  const response = await axios.get(`${BASE_URL}/market/sector-breakdown`)
  return response.data
}

export const getMarketNews = async (limit = 10) =>{
  const response = await axios.get(`${BASE_URL}/news?limit=${limit}`)
  return response.data
}

export const getWatchlist = async (signal) => {
  const response = await axios.get(`${BASE_URL}/watchlist`, { signal })
  return response.data
}

export const addToWatchlist = async (ticker) => {
  const response = await axios.post(`${BASE_URL}/watchlist/${encodeURIComponent(ticker)}`, null, csrfConfig())
  return response.data
}

export const removeFromWatchlist = async (ticker) => {
  const response = await axios.delete(`${BASE_URL}/watchlist/${encodeURIComponent(ticker)}`, csrfConfig())
  return response.data
}