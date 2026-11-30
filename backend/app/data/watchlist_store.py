from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.data.db import get_session_factory
from app.data.models import WatchlistItem


def add_ticker(user_id: UUID, ticker: str) -> None:
    statement = insert(WatchlistItem).values(user_id=user_id, ticker=ticker)
    with get_session_factory().begin() as session:
        session.execute(statement.on_conflict_do_nothing(
            index_elements=[WatchlistItem.user_id, WatchlistItem.ticker],
        ))


def remove_ticker(user_id: UUID, ticker: str) -> None:
    with get_session_factory().begin() as session:
        session.execute(delete(WatchlistItem).where(
            WatchlistItem.user_id == user_id, WatchlistItem.ticker == ticker,
        ))


def list_tickers(user_id: UUID) -> list[str]:
    with get_session_factory()() as session:
        statement = select(WatchlistItem.ticker).where(
            WatchlistItem.user_id == user_id,
        ).order_by(WatchlistItem.ticker)
        return list(session.scalars(statement))
