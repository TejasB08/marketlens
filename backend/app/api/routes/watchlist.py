from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies.auth import AuthenticatedSession, require_csrf_session, require_session
from app.config import DatabaseConfigError
from app.schemas.watchlist_schema import WatchlistResponseSchema
from app.services.watchlist_service import (
    add_to_watchlist, get_watchlist, normalize_ticker, remove_from_watchlist,
)


router = APIRouter()
Session = Annotated[AuthenticatedSession, Depends(require_session)]
MutationSession = Annotated[AuthenticatedSession, Depends(require_csrf_session)]


def _database_unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Watchlist temporarily unavailable.")


def _validated_ticker(ticker: str) -> str:
    try:
        return normalize_ticker(ticker)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/watchlist", response_model=WatchlistResponseSchema)
def view_watchlist(session: Session) -> WatchlistResponseSchema:
    try:
        tickers = get_watchlist(session.user.id)
    except (DatabaseConfigError, SQLAlchemyError):
        raise _database_unavailable() from None
    return WatchlistResponseSchema(count=len(tickers), tickers=tickers)


@router.post("/watchlist/{ticker}")
def add_ticker(ticker: str, session: MutationSession) -> dict[str, str]:
    ticker = _validated_ticker(ticker)
    try:
        add_to_watchlist(ticker, session.user.id)
    except (DatabaseConfigError, SQLAlchemyError):
        raise _database_unavailable() from None
    return {"message": f"{ticker} added to watchlist"}


@router.delete("/watchlist/{ticker}")
def remove_ticker(ticker: str, session: MutationSession) -> dict[str, str]:
    ticker = _validated_ticker(ticker)
    try:
        remove_from_watchlist(ticker, session.user.id)
    except (DatabaseConfigError, SQLAlchemyError):
        raise _database_unavailable() from None
    return {"message": f"{ticker} removed from watchlist"}
