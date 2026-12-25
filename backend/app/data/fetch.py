import logging
from math import isfinite
from numbers import Integral, Real
from threading import Condition, Lock

import yfinance as yf
import pandas as pd
from app.utils.cache import SimpleCache, stock_cache


logger = logging.getLogger(__name__)
_WATCHLIST_MAX_INFLIGHT = 4
_watchlist_lock = Lock()
_watchlist_failures = SimpleCache(ttl_seconds=30, max_entries=512)
_watchlist_inflight: set[str] = set()
_inflight_condition = Condition()
_inflight_tickers: dict[tuple[str, str], list] = {}
_partial_stock_cache = SimpleCache(ttl_seconds=15, max_entries=512)


def normalize_ticker(symbol: str) -> str:
    ticker = symbol.strip().upper()
    if ticker.startswith("^") or ticker.endswith((".NS", ".BO")):
        return ticker
    return f"{ticker}.NS"


def _finite_number(value: object) -> int | float | None:
    if not isinstance(value, Real) or isinstance(value, bool):
        return None
    try:
        if isfinite(value):
            return int(value) if isinstance(value, Integral) else float(value)
    except OverflowError:
        pass
    return None


def _get_cached_stock(cache_key: str) -> dict | None:
    cached = stock_cache.get(cache_key)
    if cached is not None:
        return cached
    return _partial_stock_cache.get(cache_key)


def get_stock_data(ticker: str, period: str = "6mo") -> dict | None:
    """
    Fetches stock data from yfinance.
    ticker: e.g. "RELIANCE.NS"
    period: how much history to fetch e.g. "1mo", "6mo", "1y"
    """
    ticker = normalize_ticker(ticker)
    cache_key = f"{ticker}_{period}"
    cached = _get_cached_stock(cache_key)
    if cached is not None:
        return cached

    inflight_key = (ticker, period)
    with _inflight_condition:
        cached = _get_cached_stock(cache_key)
        if cached is not None:
            return cached
        holder = _inflight_tickers.get(inflight_key)
        if holder is not None:
            while not holder[0]:
                _inflight_condition.wait()
            return holder[1]
        holder = [False, None]
        _inflight_tickers[inflight_key] = holder

    result: dict | None = None
    try:
        stock = yf.Ticker(ticker)

        # History includes chart metadata, so request it before reading metadata.
        history = stock.history(period=period)

        if history.empty:
            return None

        # Use .get() rather than iterating the metadata mapping: tradingPeriods is lazy.
        metadata = stock.get_history_metadata()
        current_price = _finite_number(metadata.get("regularMarketPrice"))
        volume = _finite_number(metadata.get("regularMarketVolume"))
        previous_close = _finite_number(metadata.get("previousClose"))
        if previous_close is None and "Close" in history and len(history) >= 2:
            previous_close = _finite_number(history["Close"].iloc[-2])

        change_percent = None
        if current_price is not None and previous_close is not None and previous_close != 0:
            change_percent = _finite_number(((current_price - previous_close) / previous_close) * 100)

        result = {
            "ticker": ticker,
            "current_price": current_price,
            "previous_close": previous_close,
            "change_percent": round(change_percent, 2) if change_percent is not None else None,
            "volume": volume,
            "history": history  # this is a pandas DataFrame
        }

        if current_price is not None:
            stock_cache.set(cache_key, result)
        else:
            _partial_stock_cache.set(cache_key, result)
        return result

    except Exception:
        logger.warning("Could not retrieve stock data from the provider")
        return None
    finally:
        with _inflight_condition:
            holder[0] = True
            holder[1] = result
            _inflight_tickers.pop(inflight_key, None)
            _inflight_condition.notify_all()


def _get_watchlist_stock_data(ticker: str, period: str) -> dict | None:
    ticker = normalize_ticker(ticker)
    cache_key = f"{ticker}_{period}"
    with _watchlist_lock:
        cached = stock_cache.get(cache_key)
        if cached is not None:
            return cached
        if _watchlist_failures.get(cache_key) is True:
            return None
        if cache_key in _watchlist_inflight or len(_watchlist_inflight) >= _WATCHLIST_MAX_INFLIGHT:
            return None
        _watchlist_inflight.add(cache_key)

    try:
        # Recheck the shared cache inside get_stock_data before fetching.
        data = get_stock_data(ticker, period)
        if data is None:
            with _watchlist_lock:
                _watchlist_failures.set(cache_key, True)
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
