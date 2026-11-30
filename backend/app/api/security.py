import logging

from fastapi.routing import APIRoute
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send


logger = logging.getLogger("uvicorn.error.marketlens.api")
_PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class AccessLogMiddleware:
    """Keep query strings out of Uvicorn's original HTTP scope."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request_scope = scope
        if scope["type"] == "http" and scope.get("query_string"):
            request_scope = scope.copy()
            scope["query_string"] = b""
        await self.app(request_scope, receive, send)


class PrivateRoute(APIRoute):
    """Protect matched account routes independently of the proxy mount prefix."""

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        match, child_scope = super().matches(scope)
        if match is Match.NONE and scope["type"] == "http" and scope["path"].endswith("/"):
            # Accept a trailing slash without redirecting and echoing a callback query.
            return super().matches({**scope, "path": scope["path"].rstrip("/")})
        return match, child_scope

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        started = False

        async def send_private(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                for name, value in _PRIVATE_HEADERS.items():
                    headers[name] = value
            await send(message)

        try:
            await super().handle(scope, receive, send_private)
        except HTTPException as exc:
            # Wrong-method errors can be handled outside the per-route ASGI app.
            exc.headers = {**(exc.headers or {}), **_PRIVATE_HEADERS}
            raise
        except Exception:
            logger.error("Private request failed route=%s", self.name)
            if started:
                raise RuntimeError("Private response failed.") from None
            response = JSONResponse({"detail": "Internal server error."}, status_code=500)
            await response(scope, receive, send_private)
