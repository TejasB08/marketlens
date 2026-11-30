from uuid import UUID

from pydantic import BaseModel
from app.schemas.screener_schema import ScreenerStockSchema


class WatchlistResponseSchema(BaseModel):
    """Reuses ScreenerStockSchema since a watchlist entry needs the
    same price + indicator fields a screener row already has."""
    owner_id: UUID
    count: int
    tickers: list[ScreenerStockSchema]


class WatchlistMutationResponse(BaseModel):
    owner_id: UUID
    message: str