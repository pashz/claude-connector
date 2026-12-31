"""One shared key for the whole server, sent as 'Authorization: Bearer <key>'."""

from __future__ import annotations

import hmac

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

OPEN_PATHS = frozenset({"/", "/health"})  # for uptime checks


class APIKeyMiddleware:
    """Answers 401 before any tool runs. Plain ASGI, so streamed answers pass through untouched."""

    def __init__(self, app: ASGIApp, api_key: str) -> None:
        if not api_key:
            raise ValueError("api_key must not be empty")
        self.app = app
        self._key = api_key.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] not in OPEN_PATHS:
            scheme, _, token = Headers(scope=scope).get("authorization", "").partition(" ")
            # Compared as bytes: compare_digest refuses text that is not ASCII.
            if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), self._key):
                body = {"error": "unauthorized", "message": "Send the server's key: Authorization: Bearer <key>"}
                await JSONResponse(body, 401, {"WWW-Authenticate": "Bearer"})(scope, receive, send)
                return
        await self.app(scope, receive, send)
