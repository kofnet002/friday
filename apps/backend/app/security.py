"""Keep other websites out of the local backend.

The backend listens on 127.0.0.1, but any page open in a browser can still
reach that address. CORS stops such a page reading HTTP responses; it does
nothing for WebSockets, which would let a page start paid model calls. So a
request that names a browser origin must come from Friday's own UI, and the
Host must be a local name (a DNS-rebinding page carries its own hostname).
Native callers (Electron's main process, curl, tests) send no Origin."""

from __future__ import annotations

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.logging import log

ALLOWED_ORIGINS = ("http://localhost:3333", "http://127.0.0.1:3333")
# "testserver" is Starlette's TestClient; it doesn't resolve publicly.
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "testserver"})


def _hostname(host: str) -> str:
    return host.rsplit(":", 1)[0].lower() if ":" in host else host.lower()


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        host_ok = _hostname(headers.get("host", "")) in ALLOWED_HOSTS
        if host_ok and (origin is None or origin in ALLOWED_ORIGINS):
            await self.app(scope, receive, send)
            return
        log.warning(
            "security.request_blocked",
            path=scope.get("path"),
            origin=origin,
            host=headers.get("host"),
        )
        if scope["type"] == "websocket":
            # Closing before accept makes the server answer the handshake 403.
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        await JSONResponse({"detail": "origin not allowed"}, status_code=403)(scope, receive, send)
