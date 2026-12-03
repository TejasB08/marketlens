from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies.auth import (
    AuthenticatedSession, require_csrf_session, require_session, verify_csrf_token,
)
from app.api.security import PrivateRoute
from app.config import DatabaseConfigError
from app.schemas.watchlist_schema import WatchlistMutationResponse, WatchlistResponseSchema
from app.services.watchlist_service import (
    WATCHLIST_LIMIT, add_to_watchlist, get_watchlist, normalize_ticker, remove_from_watchlist,
)


router = APIRouter(route_class=PrivateRoute)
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
def view_watchlist(request: Request, session: Session) -> WatchlistResponseSchema:
    # Browser reads can bind to the session shown in the tab. Other clients can omit the header.
    supplied = request.headers.get("X-CSRF-Token")
    if supplied is not None:
        verify_csrf_token(supplied, session)
    try:
        tickers = get_watchlist(session.user.id)
    except (DatabaseConfigError, SQLAlchemyError):
        raise _database_unavailable() from None
    return WatchlistResponseSchema(owner_id=session.user.id, count=len(tickers), tickers=tickers)


@router.post("/watchlist/{ticker}", responses={409: {"description": "Watchlist limit reached."}})
def add_ticker(ticker: str, session: MutationSession) -> WatchlistMutationResponse:
    ticker = _validated_ticker(ticker)
    try:
        added = add_to_watchlist(ticker, session.user.id)
    except (DatabaseConfigError, SQLAlchemyError):
        raise _database_unavailable() from None
    if not added:
        raise HTTPException(status_code=409, detail={
            "code": "watchlist_limit_reached",
            "limit": WATCHLIST_LIMIT,
            "message": f"Your watchlist is full ({WATCHLIST_LIMIT} stocks). Remove a stock before adding another.",
        })
    return WatchlistMutationResponse(owner_id=session.user.id, message=f"{ticker} added to watchlist")


@router.delete("/watchlist/{ticker}")
def remove_ticker(ticker: str, session: MutationSession) -> WatchlistMutationResponse:
    ticker = _validated_ticker(ticker)
    try:
        remove_from_watchlist(ticker, session.user.id)
    except (DatabaseConfigError, SQLAlchemyError):
        raise _database_unavailable() from None
    return WatchlistMutationResponse(owner_id=session.user.id, message=f"{ticker} removed from watchlist")
