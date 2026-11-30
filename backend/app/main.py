import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from uvicorn.logging import TRACE_LOG_LEVEL

from app.api.routes.auth import router as auth_router
from app.api.routes.quote import router as quote_router
from app.api.routes.screener import router as screener_router
from app.api.routes.news import router as news_router
from app.api.routes.watchlist import router as watchlist_router
from app.api.security import AccessLogMiddleware
from app.config import api_root_path, is_production, load_auth_settings, load_database_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if logging.getLogger("uvicorn.asgi").isEnabledFor(TRACE_LOG_LEVEL):
        raise ValueError("Disable Uvicorn ASGI trace logging to protect authentication requests.")
    if is_production():
        load_auth_settings()
        load_database_settings()
    yield


app = FastAPI(
    title="MarketLens API",
    description="Stock research platform for Indian retail traders",
    version="1.0.0",
    root_path=api_root_path(),
    lifespan=lifespan,
)

app.add_middleware(AccessLogMiddleware)

# Register routers
app.include_router(quote_router, prefix="/api/v1")
app.include_router(screener_router, prefix="/api/v1")
app.include_router(news_router, prefix="/api/v1")
app.include_router(watchlist_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")


@app.get("/")
def root():
    return {"message": "MarketLens API is running"}
