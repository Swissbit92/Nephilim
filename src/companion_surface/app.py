"""The companion surface ASGI app: authenticate, check the allowlist, forward.

Order of checks, and why it is this order:

1. **The peer must be loopback.** The only legitimate caller is Tailscale Serve
   on this machine. If the process is ever started on ``0.0.0.0`` by mistake, a
   LAN client is refused here rather than served.
2. **A valid device token**, before the path is looked at. An unauthenticated
   caller gets the same 401 for every path, so the surface cannot be used to
   map which routes exist.
3. **The allowlist**, on the raw path. A refused path is a 404 and the
   coordinator is never contacted.
4. Forward with a fixed, small set of headers. The device token is not passed
   on: the coordinator never sees it, so it cannot end up in the coordinator's
   logs.

Nothing here logs a header. The one log line per request carries the device id,
the method, the path and the status.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import AsyncIterator

import httpx
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import __version__
from .allowlist import is_allowed
from .config import SurfaceConfig, is_loopback
from .tokens import Device, DeviceStore

logger = logging.getLogger(__name__)

WHOAMI_PATH = "/companion/whoami"

_METHODS = ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"]
_BEARER_RE = re.compile(r"[Bb][Ee][Aa][Rr][Ee][Rr] ([\x21-\x7e]+)")
#: Printable ASCII, no space, no '#'. Anything else in a query string is refused
#: rather than re-encoded, so what was checked is what is sent.
_QUERY_RE = re.compile(rb"[\x21\x22\x24-\x7e]*")

#: Request headers passed to the coordinator. An allowlist, not a denylist:
#: Authorization, Cookie, Origin, Host and every X-Forwarded-*/Tailscale-*
#: header stay here.
_FORWARD_REQUEST_HEADERS = ("content-type", "accept", "accept-language")
#: Response headers passed back. Set-Cookie and the coordinator's own CORS
#: headers are dropped; CORS for this surface is decided here.
_FORWARD_RESPONSE_HEADERS = ("content-type", "content-disposition")

_SECURITY_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _json(status: int, detail: str, extra_headers: dict[str, str] | None = None) -> JSONResponse:
    headers = dict(_SECURITY_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def _unauthorized() -> JSONResponse:
    # One message for missing, malformed, unknown and revoked: the caller learns nothing.
    return _json(401, "A valid device token is required.", {"WWW-Authenticate": "Bearer"})


def _not_found() -> JSONResponse:
    return _json(404, "Not found.")


class _Surface:
    def __init__(
        self,
        config: SurfaceConfig,
        store: DeviceStore,
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        self.config = config
        self.store = store
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(self.config.upstream_timeout, connect=5.0),
                follow_redirects=False,
                # Never route the loopback hop through HTTP(S)_PROXY from the environment.
                trust_env=False,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _authenticate(self, request: Request) -> Device | None:
        values = request.headers.getlist("authorization")
        if len(values) != 1:
            return None
        match = _BEARER_RE.fullmatch(values[0])
        if not match:
            return None
        return self.store.verify(match.group(1))

    async def _read_body(self, request: Request) -> bytes | None:
        """The request body, or None when it exceeds the cap."""
        limit = self.config.max_body_bytes
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    return None
            except ValueError:
                return None
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    async def handle(self, request: Request) -> Response:
        peer = request.client.host if request.client else ""
        if not is_loopback(peer):
            logger.warning("[Surface] refused a non-loopback peer")
            return _json(403, "Forbidden.")

        device = self._authenticate(request)
        if device is None:
            logger.warning("[Surface] 401 %s (no valid device token)", request.method)
            return _unauthorized()

        raw_path = request.scope.get("raw_path")
        try:
            path = raw_path.decode("ascii") if isinstance(raw_path, bytes) else None
        except UnicodeDecodeError:
            path = None
        method = request.method

        if path == WHOAMI_PATH and method == "GET":
            return JSONResponse(
                {"device": {"id": device.id, "name": device.name}, "surface": __version__},
                headers=_SECURITY_HEADERS,
            )

        if path is None or not is_allowed(method, path):
            logger.warning("[Surface] device=%s 404 %s (not on the allowlist)", device.id, method)
            return _not_found()

        query = request.scope.get("query_string", b"") or b""
        if not _QUERY_RE.fullmatch(query):
            return _json(400, "Malformed query string.")

        try:
            body = await self._read_body(request)
        except ClientDisconnect:
            return _json(400, "Client disconnected.")
        if body is None:
            return _json(413, "Request body too large.")

        target = path.encode("ascii") + (b"?" + query if query else b"")
        url = httpx.URL(self.config.upstream).copy_with(raw_path=target)
        headers = {
            name: request.headers[name]
            for name in _FORWARD_REQUEST_HEADERS
            if name in request.headers
        }
        try:
            upstream = await self.client().request(method, url, content=body, headers=headers)
        except httpx.TimeoutException:
            logger.error("[Surface] device=%s %s %s -> upstream timeout", device.id, method, path)
            return _json(504, "The companion backend did not answer in time.")
        except httpx.HTTPError as exc:
            logger.error(
                "[Surface] device=%s %s %s -> upstream error (%s)",
                device.id, method, path, type(exc).__name__,
            )
            return _json(502, "The companion backend is unavailable.")

        if 300 <= upstream.status_code < 400:
            # A redirect would hand the client an internal address. No allowlisted
            # route redirects, so this is a fault, not something to relay.
            logger.error(
                "[Surface] device=%s %s %s -> upstream redirect %s refused",
                device.id, method, path, upstream.status_code,
            )
            return _json(502, "The companion backend is unavailable.")

        out_headers = dict(_SECURITY_HEADERS)
        for name in _FORWARD_RESPONSE_HEADERS:
            if name in upstream.headers:
                out_headers[name] = upstream.headers[name]
        logger.info(
            "[Surface] device=%s %s %s -> %s", device.id, method, path, upstream.status_code
        )
        return Response(
            content=upstream.content, status_code=upstream.status_code, headers=out_headers
        )


def create_app(
    config: SurfaceConfig | None = None,
    *,
    store: DeviceStore | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Starlette:
    """Build the surface. ``transport`` lets tests stand in for the coordinator."""
    config = config or SurfaceConfig.from_env()
    surface = _Surface(config, store or DeviceStore(config.token_file), transport)

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await surface.aclose()

    app = Starlette(
        routes=[Route("/{rest:path}", surface.handle, methods=_METHODS)],
        lifespan=lifespan,
    )
    # A path is matched exactly or refused; never "helpfully" redirected.
    app.router.redirect_slashes = False
    app.state.surface = surface

    if config.cors_origins:
        # Outermost, so a 401/404 from the checks above still carries CORS
        # headers and a browser client can read why it was refused. No
        # credentials mode: the token travels in a header the client sets
        # itself, there is no cookie to send.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.cors_origins),
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
            max_age=600,
        )
    return app
