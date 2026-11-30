from threading import Lock
from time import monotonic

import yfinance as yf
import pandas as pd
from app.utils.cache import stock_cache


_WATCHLIST_FAILURE_TTL = 30
_WATCHLIST_FAILURE_LIMIT = 512
_WATCHLIST_MAX_INFLIGHT = 4
_watchlist_lock = Lock()
_watchlist_failures: dict[str, float] = {}
_watchlist_inflight: set[str] = set()


def get_stock_data(ticker: str, period: str = "6mo") -> dict | None:
    """
    Fetches stock data from yfinance.
    ticker: e.g. "RELIANCE.NS"
    period: how much history to fetch e.g. "1mo", "6mo", "1y"
    """
    cache_key = f"{ticker}_{period}"
    cached = stock_cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        stock = yf.Ticker(ticker)

        # Current price info
        info = stock.info
        current_price = info.get("currentPrice") or info.get("regularMarketPrice")
        previous_close = info.get("previousClose")
        volume = info.get("volume")

        # Calculate change percent
        if current_price and previous_close:
            change_percent = ((current_price - previous_close) / previous_close) * 100
        else:
            change_percent = None

        # Historical OHLCV data for charts and indicators
        history = stock.history(period=period)

        if history.empty:
            return None

        result = {
            "ticker": ticker,
            "current_price": current_price,
            "previous_close": previous_close,
            "change_percent": round(change_percent, 2) if change_percent else None,
            "volume": volume,
            "history": history  # this is a pandas DataFrame
        }

        stock_cache.set(cache_key, result)
        return result

    except Exception as e:
        print(f"Error fetching data for {ticker}: {e}")
        return None


def _get_watchlist_stock_data(ticker: str, period: str) -> dict | None:
    cache_key = f"{ticker}_{period}"
    with _watchlist_lock:
        cached = stock_cache.get(cache_key)
        if cached is not None:
            return cached
        deadline = _watchlist_failures.pop(cache_key, None)
        if deadline is not None and deadline > monotonic():
            _watchlist_failures[cache_key] = deadline
            return None
        if cache_key in _watchlist_inflight or len(_watchlist_inflight) >= _WATCHLIST_MAX_INFLIGHT:
            return None
        _watchlist_inflight.add(cache_key)

    try:
        # Recheck the shared cache inside get_stock_data before fetching.
        data = get_stock_data(ticker, period)
        if data is None:
            with _watchlist_lock:
                if len(_watchlist_failures) >= _WATCHLIST_FAILURE_LIMIT:
                    del _watchlist_failures[next(iter(_watchlist_failures))]
                _watchlist_failures[cache_key] = monotonic() + _WATCHLIST_FAILURE_TTL
        return data
    finally:
        with _watchlist_lock:
            _watchlist_inflight.remove(cache_key)


def batch_fetch_stocks(tickers: list[str], period: str = "6mo", *, watchlist: bool = False) -> dict:
    """
    Fetches data for multiple tickers by looping over get_stock_data.
    Returns {ticker: data_dict}. Tickers that fail to fetch are
    silently skipped rather than crashing the whole scan.

    Cached tickers resolve instantly, so a rescan after tweaking a
    filter is fast even though this is a plain loop, not parallel.
    """
    results = {}
    fetch_stock = _get_watchlist_stock_data if watchlist else get_stock_data
    for ticker in tickers:
        data = fetch_stock(ticker, period=period)
        if data is not None:
            results[ticker] = data
    return results