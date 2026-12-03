import re
from math import isfinite
from uuid import UUID

from app.analytics.indicators import calculate_indicators
from app.data import watchlist_store
from app.data.fetch import batch_fetch_stocks
from app.schemas.screener_schema import ScreenerStockSchema


WATCHLIST_LIMIT = 25
_TICKER = re.compile(r"\^?[A-Z0-9][A-Z0-9.^=&_-]*")


def normalize_ticker(ticker: str) -> str:
    normalized = ticker.strip().upper()
    if len(normalized) > 64 or _TICKER.fullmatch(normalized) is None:
        raise ValueError("Invalid ticker symbol.")
    return normalized


def add_to_watchlist(ticker: str, user_id: UUID) -> bool:
    return watchlist_store.add_ticker(user_id, ticker, WATCHLIST_LIMIT)


def remove_from_watchlist(ticker: str, user_id: UUID) -> None:
    watchlist_store.remove_ticker(user_id, ticker)


def _finite(value: float | int | None) -> float | int | None:
    return value if value is not None and isfinite(value) else None


def get_watchlist(user_id: UUID) -> list[ScreenerStockSchema]:
    tickers = watchlist_store.list_tickers(user_id)
    raw_data = batch_fetch_stocks(tickers[:WATCHLIST_LIMIT], watchlist=True)
    results = []
    for ticker in tickers:
        data = raw_data.get(ticker, {})
        indicators = calculate_indicators(data["history"]) if data else {}
        results.append(ScreenerStockSchema(
            ticker=ticker,
            current_price=_finite(data.get("current_price")),
            change_percent=_finite(data.get("change_percent")),
            volume=_finite(data.get("volume")),
            rsi=_finite(indicators.get("rsi")),
            ema20=_finite(indicators.get("ema20")),
            ema50=_finite(indicators.get("ema50")),
            macd=_finite(indicators.get("macd")),
            macd_signal=_finite(indicators.get("macd_signal")),
        ))
    return results
