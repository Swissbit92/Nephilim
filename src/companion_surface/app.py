"""The companion surface ASGI app: authenticate, check the allowlist, scope, forward.

Order of checks, and why it is this order:

1. **The peer must be loopback.** The only legitimate caller is Tailscale Serve
   on this machine. If the process is ever started on ``0.0.0.0`` by mistake, a
   LAN client is refused here rather than served.
2. **A valid device token**, before the method or path is looked at. Every
   unauthenticated request from this machine gets the same 401, so the surface
   cannot be used to map which routes exist.
3. **The device's request rate.**
4. **The allowlist**, on the raw path. A refused path is a 404 and the
   coordinator is never contacted.
5. **The persona.** Every forwarded request touches a persona, named in the
   path, in the body, or through the session or image job it addresses. The
   persona must be one the device is paired for AND one the coordinator says is
   not wallet-capable. The coordinator answers that from the same predicate its
   chat route uses to open the wallet flow, plus every other source that grants
   wallet tools, so the answer cannot be granted in the device file and cannot
   disagree with what chat will do. A session or job that belongs to another
   persona answers 404, the same as one that does not exist.
6. **The body.** It is rebuilt from the fields the rule names; nothing else is
   forwarded.
7. Forward with a fixed, small set of headers. The device token is not passed
   on: the coordinator never sees it, so it cannot end up in the coordinator's
   logs.

Nothing here logs a header or a body. The one log line per request carries the
device id, the method, the path and the status.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from http.cookiejar import DefaultCookiePolicy
from typing import Any

import httpx
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__, allowlist
from .config import SurfaceConfig, is_loopback
from .limits import DeviceLimits
from .tokens import Device, DeviceStore

logger = logging.getLogger(__name__)

WHOAMI_PATH = "/companion/whoami"

#: The toolset whose tools move money. A persona that holds it is never reachable.
WALLET_TOOLSET = "wallet"
#: How a reply says an image job was queued (``metadata.tools_used``).
IMAGE_TOOL = "generate_image"

_BEARER_RE = re.compile(r"[Bb][Ee][Aa][Rr][Ee][Rr] ([\x21-\x7e]+)")
_PERSONA_KEY_RE = re.compile(r"[A-Za-z0-9_]{1,64}")

#: Request headers passed to the coordinator. An allowlist, not a denylist:
#: Authorization, Cookie, Origin, Host and every X-Forwarded-*/Tailscale-*
#: header stay here. Content-Type is set by the surface, which builds the body.
_FORWARD_REQUEST_HEADERS = ("accept", "accept-language")
#: Response headers passed back. Set-Cookie and the coordinator's own CORS
#: headers are dropped; CORS for this surface is decided here.
_FORWARD_RESPONSE_HEADERS = ("content-type", "content-disposition")

_SECURITY_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_HISTORY_ROLES = ("user", "assistant")


class _Refuse(Exception):
    """Stop handling and answer with this response."""

    def __init__(self, response: Response) -> None:
        self.response = response


class _UpstreamFault(Exception):
    """The coordinator could not be asked, or answered something unusable."""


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


def _too_many(detail: str, retry_after: float) -> JSONResponse:
    return _json(429, detail, {"Retry-After": str(max(int(retry_after + 0.999), 1))})


def toolkit_is_remote_safe(key: str, toolkit: Any) -> bool:
    """True when the coordinator says ``key`` can do nothing with the wallet.

    ``toolkit`` is the body of ``GET /personas/{key}/toolkit``. The deciding
    field is ``wallet_capable``, which the coordinator computes from every
    source that enables wallet behaviour — including the one its chat route
    reads. ``toolsets`` alone is NOT that answer: the registry lets an explicit
    ``toolsets`` list override ``mcp_access``, while chat opens the wallet flow
    on ``mcp_access``, so a card can hold "no wallet tools" and still run it.
    The toolset check below stays as a second, independent refusal.

    Anything missing or oddly shaped is read as unsafe, including a coordinator
    too old to send ``wallet_capable``. The echoed key must be exactly ``key``:
    the coordinator matches keys case-insensitively, and a spelling that
    resolves to some other card must not borrow its answer.
    """
    if not isinstance(toolkit, dict) or toolkit.get("persona_key") != key:
        return False
    if toolkit.get("wallet_capable") is not False:
        return False
    toolsets = toolkit.get("toolsets")
    tools = toolkit.get("tools")
    if not isinstance(toolsets, list) or not isinstance(tools, dict):
        return False
    return WALLET_TOOLSET not in toolsets and WALLET_TOOLSET not in tools


class _Surface:
    def __init__(
        self,
        config: SurfaceConfig,
        store: DeviceStore,
        transport: httpx.AsyncBaseTransport | None,
        clock: Callable[[], float],
    ) -> None:
        self.config = config
        self.store = store
        self.clock = clock
        self.limits = DeviceLimits(
            requests_per_minute=config.requests_per_minute,
            image_jobs_per_hour=config.image_jobs_per_hour,
            max_in_flight=config.max_in_flight,
        )
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._safe_personas: dict[str, tuple[float, bool]] = {}

    # ---- upstream ----------------------------------------------------------------

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(self.config.upstream_timeout, connect=5.0),
                follow_redirects=False,
                # Never route the loopback hop through HTTP(S)_PROXY from the environment.
                trust_env=False,
            )
            # One client serves every device. A cookie the coordinator set while
            # answering one device must not ride along on the next device's
            # request, so the jar accepts nothing and returns nothing.
            self._client.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _send(
        self, method: str, target: str, body: bytes | None, accept: dict[str, str]
    ) -> tuple[int, httpx.Headers, bytes]:
        """One request to the coordinator. ``target`` is a path (+ query) built here."""
        url = httpx.URL(self.config.upstream).copy_with(raw_path=target.encode("ascii"))
        headers = dict(accept)
        if body is not None:
            headers["content-type"] = "application/json"
        request = self.client().build_request(method, url, content=body, headers=headers)
        try:
            response = await self.client().send(request, stream=True)
        except httpx.TimeoutException:
            raise _Refuse(_json(504, "The companion backend did not answer in time.")) from None
        except httpx.HTTPError as exc:
            raise _UpstreamFault(type(exc).__name__) from None
        try:
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > self.config.max_response_bytes:
                    raise _UpstreamFault("response over the size cap")
                chunks.append(chunk)
        except httpx.TimeoutException:
            raise _Refuse(_json(504, "The companion backend did not answer in time.")) from None
        except httpx.HTTPError as exc:
            raise _UpstreamFault(type(exc).__name__) from None
        finally:
            await response.aclose()
        if 300 <= response.status_code < 400:
            # A redirect would hand the client an internal address. No allowlisted
            # route redirects, so this is a fault, not something to relay.
            raise _UpstreamFault(f"redirect {response.status_code}")
        return response.status_code, response.headers, b"".join(chunks)

    async def _lookup(self, target: str) -> Any | None:
        """GET a small JSON document the surface needs for a decision. None on 404."""
        status, _headers, content = await self._send("GET", target, None, {})
        if status == 404:
            return None
        if status != 200:
            raise _UpstreamFault(f"lookup answered {status}")
        try:
            return json.loads(content)
        except ValueError:
            raise _UpstreamFault("lookup was not JSON") from None

    # ---- who may reach which persona ------------------------------------------------

    async def _remote_safe(self, key: str) -> bool:
        """The coordinator's registry says ``key`` holds no wallet tools. Cached briefly."""
        now = self.clock()
        cached = self._safe_personas.get(key)
        if cached and cached[0] > now:
            return cached[1]
        safe = toolkit_is_remote_safe(key, await self._lookup(f"/personas/{key}/toolkit"))
        self._safe_personas[key] = (now + self.config.persona_cache_seconds, safe)
        return safe

    async def _persona_ok(self, device: Device, key: Any) -> bool:
        if not isinstance(key, str) or not _PERSONA_KEY_RE.fullmatch(key):
            return False
        if key not in device.personas:
            return False
        return await self._remote_safe(key)

    async def _require_session(self, device: Device, session_id: str) -> str:
        """The session's persona, or a 404 when it is missing or not this device's to touch."""
        meta = await self._lookup(f"/sessions/{session_id}/meta")
        persona = meta.get("persona_key") if isinstance(meta, dict) else None
        if not await self._persona_ok(device, persona):
            raise _Refuse(_not_found())
        return persona

    # ---- request body -------------------------------------------------------------

    def _authenticate(self, request: Request) -> Device | None:
        values = request.headers.getlist("authorization")
        if len(values) != 1:
            return None
        found = _BEARER_RE.fullmatch(values[0])
        if not found:
            return None
        return self.store.verify(found.group(1))

    async def _read_body(self, request: Request) -> bytes:
        limit = self.config.max_body_bytes
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                over = int(declared) > limit
            except ValueError:
                over = True
            if over:
                raise _Refuse(_json(413, "Request body too large."))
        chunks: list[bytes] = []
        size = 0
        try:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise _Refuse(_json(413, "Request body too large."))
                chunks.append(chunk)
        except ClientDisconnect:
            raise _Refuse(_json(400, "Client disconnected.")) from None
        return b"".join(chunks)

    async def _body_fields(self, request: Request, rule: allowlist.Rule) -> dict[str, Any]:
        """The JSON object the client sent, cut down to the fields the rule names.

        The object as sent is kept on ``request.state.raw_body`` for the one check
        that must see a field before it is dropped (a persona named inside a
        session). It is never forwarded.
        """
        raw = await self._read_body(request)
        if not rule.fields:
            return {}
        try:
            parsed = json.loads(raw) if raw else {}
        except ValueError:
            raise _Refuse(_json(400, "The request body must be JSON.")) from None
        if not isinstance(parsed, dict):
            raise _Refuse(_json(400, "The request body must be a JSON object."))
        request.state.raw_body = parsed
        return {name: parsed[name] for name in rule.fields if name in parsed}

    @staticmethod
    def _clean_history(history: Any) -> list[dict[str, str]]:
        """Stateless chat history: user and assistant turns, text only."""
        if not isinstance(history, list):
            raise _Refuse(_json(400, "history must be a list."))
        cleaned = []
        for turn in history:
            if (
                not isinstance(turn, dict)
                or turn.get("role") not in _HISTORY_ROLES
                or not isinstance(turn.get("content"), str)
            ):
                raise _Refuse(_json(400, "history turns need a user or assistant role and text."))
            cleaned.append({"role": turn["role"], "content": turn["content"]})
        return cleaned

    # ---- the request ---------------------------------------------------------------

    async def handle(self, request: Request) -> Response:
        peer = request.client.host if request.client else ""
        if not is_loopback(peer):
            logger.warning("[Surface] refused a non-loopback peer")
            return _json(403, "Forbidden.")

        device = self._authenticate(request)
        if device is None:
            logger.warning("[Surface] 401 %s (no valid device token)", request.method)
            return _unauthorized()

        now = self.clock()
        wait = self.limits.requests.retry_after(device.id, now)
        if wait:
            logger.warning("[Surface] device=%s 429 (request rate)", device.id)
            return _too_many("Too many requests from this device.", wait)
        self.limits.requests.record(device.id, now)

        raw_path = request.scope.get("raw_path")
        try:
            path = raw_path.decode("ascii") if isinstance(raw_path, bytes) else None
        except UnicodeDecodeError:
            path = None
        method = request.method

        if path == WHOAMI_PATH and method == "GET":
            return JSONResponse(
                {
                    "device": {
                        "id": device.id,
                        "name": device.name,
                        "personas": list(device.personas),
                    },
                    "surface": __version__,
                },
                headers=_SECURITY_HEADERS,
            )

        found = allowlist.match(method, path) if path is not None else None
        if found is None:
            logger.warning("[Surface] device=%s 404 %s (not on the allowlist)", device.id, method)
            return _not_found()

        if not self.limits.enter(device.id):
            logger.warning("[Surface] device=%s 429 (in-flight limit)", device.id)
            return _too_many("Too many requests in progress from this device.", 1)
        try:
            response = await self._scoped(request, device, found, path)
        except _Refuse as refusal:
            response = refusal.response
        except _UpstreamFault as fault:
            logger.error("[Surface] device=%s %s %s -> upstream fault (%s)",
                         device.id, method, path, fault)
            response = _json(502, "The companion backend is unavailable.")
        finally:
            self.limits.leave(device.id)
        logger.info("[Surface] device=%s %s %s -> %s", device.id, method, path, response.status_code)
        return response

    async def _scoped(
        self, request: Request, device: Device, found: allowlist.Match, path: str
    ) -> Response:
        rule, params = found.rule, found.params
        fields = await self._body_fields(request, rule)
        raw_body: dict[str, Any] = getattr(request.state, "raw_body", {})
        target = path
        keep: Callable[[Any], Awaitable[bool]] | None = None

        if rule.scope == allowlist.SCOPE_PERSONAS_LIST:
            async def keep(item: Any) -> bool:
                return isinstance(item, dict) and await self._persona_ok(device, item.get("key"))

        elif rule.scope == allowlist.SCOPE_SESSIONS_LIST:
            async def keep(item: Any) -> bool:
                return isinstance(item, dict) and await self._persona_ok(
                    device, item.get("persona_key")
                )

        elif rule.scope == allowlist.SCOPE_PERSONA_PATH:
            if not await self._persona_ok(device, params["persona"]):
                raise _Refuse(_json(403, "This device is not paired for that persona."))

        elif rule.scope == allowlist.SCOPE_PERSONA_BODY:
            # Never left to the coordinator's default: an absent persona resolves
            # there to "the first card", whichever that is.
            if not await self._persona_ok(device, fields.get(rule.persona_field)):
                raise _Refuse(_json(403, "This device is not paired for that persona."))
            if "history" in fields:
                fields["history"] = self._clean_history(fields["history"])

        elif rule.scope == allowlist.SCOPE_SESSION:
            persona = await self._require_session(device, params["session"])
            named = raw_body.get("persona", raw_body.get("persona_key"))
            if named is not None and named != persona:
                raise _Refuse(_json(403, "A session's persona cannot be changed."))
            if "role" in rule.fields and fields.get("role") != "user":
                # The role column is what later says who asserted a fact.
                raise _Refuse(_json(403, "Only a user message can be added from a device."))

        elif rule.scope == allowlist.SCOPE_JOB:
            job = await self._lookup(f"/notifications/jobs/{params['job']}")
            session_id = job.get("session_id") if isinstance(job, dict) else None
            if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session_id):
                raise _Refuse(_not_found())
            await self._require_session(device, session_id)

        elif rule.scope == allowlist.SCOPE_CLAIM:
            wanted = [p for p in device.personas if await self._persona_ok(device, p)]
            asked = request.query_params.get("personas")
            if asked is not None:
                names = {p.strip() for p in asked.split(",")}
                wanted = [p for p in wanted if p in names]
            try:
                limit = int(request.query_params.get("limit", "10"))
            except ValueError:
                limit = 0
            if not 1 <= limit <= 50:
                raise _Refuse(_json(400, "limit must be between 1 and 50."))
            if not wanted:
                return JSONResponse({"notifications": []}, headers=_SECURITY_HEADERS)
            # The coordinator hands out every persona's jobs when no filter is
            # sent, so the surface always sends one.
            target = f"{path}?limit={limit}&personas={','.join(wanted)}"

        else:  # pragma: no cover - a rule with an unknown scope must not forward
            raise _Refuse(_not_found())

        body = json.dumps(fields).encode("utf-8") if rule.fields else None
        accept = {n: request.headers[n] for n in _FORWARD_REQUEST_HEADERS if n in request.headers}

        if not rule.turn:
            status, headers, content = await self._send(request.method, target, body, accept)
        else:
            # A generating turn may queue an image job, and only its reply says
            # whether it did. Counting afterwards let several turns in flight all
            # pass the check first, so a slot is RESERVED here — with no await
            # between the check and the reservation — and given back unless the
            # reply shows a job was queued.
            reserved_at = self.clock()
            wait = self.limits.image_jobs.reserve(device.id, reserved_at)
            if wait:
                logger.warning("[Surface] device=%s 429 (image budget)", device.id)
                raise _Refuse(_too_many(
                    "This device has used its image budget for the hour; chat resumes when it frees up.",
                    wait,
                ))
            queued = False
            try:
                status, headers, content = await self._send(request.method, target, body, accept)
                queued = status == 200 and self._queued_image(content)
            finally:
                if not queued:
                    self.limits.image_jobs.release(device.id, reserved_at)

        if status >= 500:
            # Some coordinator handlers put the exception text in ``detail``.
            return _json(status, "The companion backend failed.")

        if keep is not None and status == 200:
            try:
                items = json.loads(content)
            except ValueError:
                raise _UpstreamFault("list was not JSON") from None
            if not isinstance(items, list):
                raise _UpstreamFault("list was not a list")
            return JSONResponse(
                [item for item in items if await keep(item)], headers=_SECURITY_HEADERS
            )

        out_headers = dict(_SECURITY_HEADERS)
        for name in _FORWARD_RESPONSE_HEADERS:
            if name in headers:
                out_headers[name] = headers[name]
        return Response(content=content, status_code=status, headers=out_headers)

    @staticmethod
    def _queued_image(content: bytes) -> bool:
        try:
            reply = json.loads(content)
        except ValueError:
            return False
        metadata = reply.get("metadata") if isinstance(reply, dict) else None
        used = metadata.get("tools_used") if isinstance(metadata, dict) else None
        return isinstance(used, list) and IMAGE_TOOL in used


class _SurfaceApp:
    """A bare ASGI app, so no router answers 405 for a method before the token is checked."""

    def __init__(self, surface: _Surface) -> None:
        self.surface = surface

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await self.surface.aclose()
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            # No WebSocket is offered. Refuse the handshake rather than accept it.
            await send({"type": "websocket.close", "code": 1008})
            return
        request = Request(scope, receive)
        try:
            response = await self.surface.handle(request)
        except Exception as exc:  # noqa: BLE001 - never let a traceback become a response
            logger.error("[Surface] unhandled %s", type(exc).__name__, exc_info=True)
            response = _json(500, "The companion surface failed.")
        await response(scope, receive, send)


def create_app(
    config: SurfaceConfig | None = None,
    *,
    store: DeviceStore | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> ASGIApp:
    """Build the surface. ``transport`` lets tests stand in for the coordinator."""
    config = config or SurfaceConfig.from_env()
    surface = _Surface(config, store or DeviceStore(config.token_file), transport, clock)
    app: ASGIApp = _SurfaceApp(surface)

    if config.cors_origins:
        # Outermost, so a 401/404 from the checks above still carries CORS
        # headers and a browser client can read why it was refused. No
        # credentials mode: the token travels in a header the client sets
        # itself, there is no cookie to send.
        app = CORSMiddleware(
            app,
            allow_origins=list(config.cors_origins),
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
            max_age=600,
        )
    return app
