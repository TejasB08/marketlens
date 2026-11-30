from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.data.db import get_session_factory
from app.data.models import User, WatchlistItem


def _lock_membership(session: Session, user_id: UUID) -> None:
    # Serialize membership changes for one owner across database connections.
    session.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()


def add_ticker(user_id: UUID, ticker: str, limit: int) -> bool:
    with get_session_factory().begin() as session:
        _lock_membership(session, user_id)
        if session.get(WatchlistItem, (user_id, ticker)) is not None:
            return True

        # Finding the last allowed row is sufficient, even for a legacy oversized list.
        existing = select(WatchlistItem.ticker).where(WatchlistItem.user_id == user_id)
        if session.scalar(existing.offset(limit - 1).limit(1)) is not None:
            return False

        statement = insert(WatchlistItem).values(user_id=user_id, ticker=ticker)
        session.execute(statement.on_conflict_do_nothing(
            index_elements=[WatchlistItem.user_id, WatchlistItem.ticker],
        ))
    return True


def remove_ticker(user_id: UUID, ticker: str) -> None:
    with get_session_factory().begin() as session:
        _lock_membership(session, user_id)
        session.execute(delete(WatchlistItem).where(
            WatchlistItem.user_id == user_id, WatchlistItem.ticker == ticker,
        ))


def list_tickers(user_id: UUID) -> list[str]:
    with get_session_factory()() as session:
        statement = select(WatchlistItem.ticker).where(
            WatchlistItem.user_id == user_id,
        ).order_by(WatchlistItem.ticker)
        return list(session.scalars(statement))
