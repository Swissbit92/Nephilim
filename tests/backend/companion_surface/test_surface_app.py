"""The surface end to end: a request in, and what (if anything) reaches the coordinator."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import httpx
import pytest
from surface_cases import ALLOWED, BODY, BYPASS_ATTEMPTS, DENIED, SID

from src.companion_surface.config import SurfaceConfig, SurfaceConfigError

PACKAGE = Path(__file__).resolve().parents[3] / "src" / "companion_surface"


# ---- allowed routes are forwarded ---------------------------------------------


@pytest.mark.parametrize(("method", "path"), ALLOWED)
def test_allowed_route_is_forwarded(client, auth, upstream, method, path):
    body = {"json": BODY} if method in ("POST", "PUT") else {}
    response = client.request(method, path, headers=auth, **body)
    assert response.status_code == 200
    # Alongside the surface's own lookups, the request itself reached the coordinator.
    assert upstream.calls(method, path)


def test_text_survives_the_rebuilt_body(client, auth, upstream):
    response = client.post(f"/sessions/{SID}/chat", headers=auth, json={"message": "grüß dich ✨"})
    assert response.status_code == 200
    (sent,) = upstream.calls("POST", f"/sessions/{SID}/chat")
    assert json.loads(sent.read()) == {"message": "grüß dich ✨"}
    assert sent.headers["content-type"] == "application/json"
    assert str(sent.url).startswith("http://127.0.0.1:18000/")


def test_upstream_status_and_body_are_relayed(client, auth, upstream):
    upstream.responder = lambda request: httpx.Response(404, json={"detail": "Session not found."})
    response = client.get(f"/sessions/{SID}", headers=auth)
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found."}


def test_binary_media_is_relayed_intact(client, auth, upstream):
    png = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8
    upstream.responder = lambda request: httpx.Response(
        200, content=png, headers={"content-type": "image/png"}
    )
    response = client.get(f"/sessions/{SID}/media/{'ab' * 16}", headers=auth)
    assert response.content == png
    assert response.headers["content-type"] == "image/png"


# ---- denied routes never reach the coordinator ----------------------------------


@pytest.mark.parametrize(("method", "path"), [d for d in DENIED if d[1]])
def test_denied_route_is_404_and_never_forwarded(client, auth, upstream, method, path):
    response = client.request(method, path, headers=auth)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found."}
    assert upstream.requests == []


def test_wallet_routes_are_unreachable_with_a_valid_token(client, auth, upstream):
    """Every route on the coordinator's wallet router, by every method it serves."""
    from fastapi.routing import APIRoute

    from src.coordinator.server import app as coordinator

    wallet = [
        r for r in coordinator.routes
        if isinstance(r, APIRoute) and ("wallet" in (r.tags or []) or r.path.startswith("/wallet"))
    ]
    assert {"/wallet/confirm/{proposal_id}", "/wallet/strategy/approve"} <= {r.path for r in wallet}
    tried = 0
    for route in wallet:
        concrete = route.path.replace("{proposal_id}", "p1").replace(
            "{strategy_id}", "s1").replace("{user_id}", "default_user")
        for method in sorted(route.methods):
            response = client.request(method, concrete, headers=auth, json={"proposal_id": "p1"})
            assert response.status_code == 404, (method, concrete)
            tried += 1
    assert tried >= 12
    assert upstream.requests == [], "a wallet request reached the coordinator"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"])
def test_api_description_is_unreachable_with_a_valid_token(client, auth, upstream, path):
    assert client.get(path, headers=auth).status_code == 404
    assert upstream.requests == []


#: A raw request target cannot carry a newline, and a bare trailing "?" is an empty
#: query on an allowed path rather than a different path; both are covered at the
#: allowlist level instead.
_WIRE_BYPASSES = [p for p in BYPASS_ATTEMPTS if p.startswith("/") and "\n" not in p and "?" not in p]


@pytest.mark.parametrize("path", _WIRE_BYPASSES)
def test_bypass_shapes_never_reach_the_coordinator(make_client, auth, upstream, path):
    """Sent as raw bytes so the HTTP client cannot tidy the path up first."""
    client = make_client()
    request = client.build_request("POST", "/placeholder", headers=auth)
    request.url = httpx.URL("http://127.0.0.1:8100").copy_with(raw_path=path.encode("ascii"))
    response = client.send(request)
    assert response.status_code == 404, path
    assert upstream.requests == [], path


@pytest.mark.parametrize(
    "raw",
    ["/%70ersonas", "/sessions/x/%63hat", "/persona/cha%74", "/notifications/c%6caim"],
)
def test_an_encoded_spelling_of_an_allowed_route_is_refused(make_client, auth, upstream, raw):
    """Decoded, each of these IS an allowed route. The match is on the raw bytes, so
    none is forwarded: there is never a second spelling of a path to reason about."""
    client = make_client()
    request = client.build_request("POST", "/placeholder", headers=auth)
    request.url = httpx.URL("http://127.0.0.1:8100").copy_with(raw_path=raw.encode("ascii"))
    get = client.build_request("GET", "/placeholder", headers=auth)
    get.url = request.url
    assert client.send(request).status_code == 404, raw
    assert client.send(get).status_code == 404, raw
    assert upstream.requests == [], raw


def test_what_is_forwarded_is_exactly_what_was_matched(client, auth, upstream):
    """No decode-then-forward: the coordinator receives the checked bytes."""
    for method, path in ALLOWED:
        body = {"json": BODY} if method in ("POST", "PUT") else {}
        client.request(method, path, headers=auth, **body)
        assert upstream.calls(method, path)
    assert all("%" not in p and ".." not in p and "//" not in p for p in upstream.paths)


# ---- authentication -------------------------------------------------------------


def test_missing_token_is_401(client, upstream):
    response = client.get("/personas")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert upstream.requests == []


@pytest.mark.parametrize(
    "header",
    [
        "Bearer ncs_this-is-not-a-real-token",
        "Bearer ",
        "Bearer",
        "ncs_no-scheme",
        "Basic dXNlcjpwYXNz",
        "Bearer two tokens",
        "Bearer " + "x" * 500,
    ],
)
def test_invalid_token_is_401(client, upstream, token, header):
    response = client.get("/personas", headers={"Authorization": header})
    assert response.status_code == 401
    assert upstream.requests == []


def test_token_in_query_or_cookie_is_not_accepted(client, upstream, token):
    assert client.get(f"/personas?token={token}").status_code == 401
    assert client.get(f"/personas?access_token={token}").status_code == 401
    assert client.get("/personas", cookies={"token": token}).status_code == 401
    assert upstream.requests == []


def test_bearer_scheme_is_case_insensitive(client, upstream, token):
    assert client.get("/personas", headers={"Authorization": f"bearer {token}"}).status_code == 200


def test_revoked_token_is_401_immediately(client, auth, store, upstream):
    assert client.get("/personas", headers=auth).status_code == 200
    seen = len(upstream.requests)
    store.revoke(store.list()[0].id)
    assert client.get("/personas", headers=auth).status_code == 401
    assert len(upstream.requests) == seen


def test_unauthenticated_caller_cannot_map_the_surface(client, upstream):
    """Same answer for an allowed path, a denied path and a path that does not exist."""
    answers = {
        (r.status_code, r.text)
        for r in (
            client.get("/personas"),
            client.post("/wallet/confirm/p1"),
            client.get("/docs"),
            client.get("/openapi.json"),
            client.get("/no/such/thing"),
            client.get("/companion/whoami"),
            client.request("TRACE", "/personas"),
            client.request("PATCH", "/wallet/confirm/p1"),
            client.request("PROPFIND", "/docs"),
        )
    }
    assert len(answers) == 1
    assert next(iter(answers))[0] == 401
    assert upstream.requests == []


def test_whoami_reports_the_device_and_stays_local(client, auth, store, upstream):
    response = client.get("/companion/whoami", headers=auth)
    assert response.status_code == 200
    device = store.list()[0]
    assert response.json()["device"] == {
        "id": device.id, "name": "test-laptop", "personas": ["gwen"],
    }
    assert upstream.requests == []
    assert client.post("/companion/whoami", headers=auth).status_code == 404


# ---- what crosses the boundary ---------------------------------------------------


def test_device_token_is_not_forwarded(client, auth, upstream, token):
    client.post(
        "/persona/chat",
        headers={**auth, "Cookie": "session=abc", "Origin": "https://evil.example",
                 "X-Forwarded-For": "10.0.0.9", "Tailscale-User-Login": "someone@example.com"},
        json={"persona": "gwen", "message": "hi"},
    )
    assert upstream.calls("POST", "/persona/chat")
    for sent in upstream.requests:  # the forward AND the surface's own lookups
        forwarded = {k.lower() for k in sent.headers}
        assert "authorization" not in forwarded
        assert "cookie" not in forwarded
        assert "origin" not in forwarded
        assert "x-forwarded-for" not in forwarded
        assert "tailscale-user-login" not in forwarded
        assert token not in repr(sent.headers.raw)


def test_upstream_cookies_and_cors_headers_are_dropped(client, auth, upstream):
    upstream.responder = lambda request: httpx.Response(
        200, json={}, headers={"set-cookie": "refresh=abc", "access-control-allow-origin": "*",
                               "server": "uvicorn"},
    )
    response = client.get(f"/sessions/{SID}/note", headers=auth)
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    assert "access-control-allow-origin" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_token_never_appears_in_a_log(client, auth, upstream, token, caplog):
    caplog.set_level("DEBUG")
    client.get("/personas", headers=auth)
    client.get("/wallet/strategies", headers=auth)
    client.get("/personas", headers={"Authorization": "Bearer ncs_wrong-token-value"})
    client.get(f"/personas?token={token}")
    # The surface's own records. The test's HTTP client logs the URLs it requests
    # under "httpx", which says nothing about what the surface writes.
    ours = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith("src.companion_surface")
    )
    assert ours.count("[Surface]") == 4
    assert token not in ours
    assert "ncs_wrong-token-value" not in ours
    assert "token=" not in ours
    assert hashlib.sha256(token.encode()).hexdigest() not in ours


def test_upstream_redirect_is_not_relayed(client, auth, upstream):
    upstream.responder = lambda request: httpx.Response(
        307, headers={"location": "http://127.0.0.1:8000/wallet/strategies"}
    )
    response = client.get(f"/sessions/{SID}/note", headers=auth)
    assert response.status_code == 502
    assert "location" not in response.headers
    assert len(upstream.calls("GET", f"/sessions/{SID}/note")) == 1  # not followed
    assert not upstream.calls("GET", "/wallet/strategies")


def test_upstream_down_is_502_without_detail(client, auth, upstream):
    def boom(request):
        raise httpx.ConnectError("connection refused to 127.0.0.1:8000")

    upstream.responder = boom
    response = client.get(f"/sessions/{SID}/note", headers=auth)
    assert response.status_code == 502
    assert "127.0.0.1" not in response.text


def test_upstream_timeout_is_504(client, auth, upstream):
    def slow(request):
        raise httpx.ReadTimeout("timed out")

    upstream.responder = slow
    assert client.get(f"/sessions/{SID}/note", headers=auth).status_code == 504


def test_upstream_5xx_detail_is_not_relayed(client, auth, upstream):
    """Some coordinator handlers put the exception text in ``detail``."""
    upstream.responder = lambda request: httpx.Response(
        500, json={"detail": "Summary error: /srv/app/personas/_summaries/x.json"}
    )
    response = client.get(f"/sessions/{SID}/note", headers=auth)
    assert response.status_code == 500
    assert response.json() == {"detail": "The companion backend failed."}


def test_an_oversized_upstream_response_is_not_relayed(make_client, auth, upstream):
    client = make_client(max_response_bytes=1024)
    upstream.responder = lambda request: httpx.Response(200, content=b"x" * 2048)
    assert client.get(f"/sessions/{SID}/note", headers=auth).status_code == 502
    upstream.responder = lambda request: httpx.Response(200, content=b"x" * 1024)
    assert client.get(f"/sessions/{SID}/note", headers=auth).content == b"x" * 1024


def test_oversized_body_is_refused_before_forwarding(make_client, auth, upstream):
    client = make_client(max_body_bytes=64)
    assert client.post("/persona/chat", headers=auth, content=b"x" * 65).status_code == 413
    assert upstream.requests == []
    small = {"persona": "gwen", "message": "hi"}
    assert len(json.dumps(small)) <= 64
    assert client.post("/persona/chat", headers=auth, json=small).status_code == 200


def test_oversized_chunked_body_is_refused_without_a_content_length(make_client, auth, upstream):
    """No Content-Length to pre-check: the cap has to hold while the body streams in."""
    client = make_client(max_body_bytes=64)

    def chunks(total: int):
        for _ in range(total // 16):
            yield b"x" * 16

    big = client.post("/persona/chat", headers=auth, content=chunks(160))
    assert "content-length" not in {k.lower() for k in big.request.headers}
    assert big.status_code == 413
    assert upstream.requests == []

    def json_chunks():
        yield b'{"persona": "gwen",'
        yield b' "message": "hi"}'

    assert client.post("/persona/chat", headers=auth, content=json_chunks()).status_code == 200
    assert upstream.body_of("POST", "/persona/chat") == {"persona": "gwen", "message": "hi"}


def test_non_loopback_peer_is_refused_even_with_a_valid_token(make_client, auth, upstream):
    """If the process is ever bound beyond loopback, a LAN client still gets nothing."""
    client = make_client(peer=("192.168.1.50", 51234))
    assert client.get("/personas", headers=auth).status_code == 403
    assert upstream.requests == []
    for peer in (("127.0.0.1", 1), ("::1", 1)):
        assert make_client(peer=peer).get("/personas", headers=auth).status_code == 200


# ---- CORS -------------------------------------------------------------------------

ORIGIN = "tauri://localhost"


def test_no_cors_headers_unless_configured(client, auth):
    response = client.get("/personas", headers={**auth, "Origin": ORIGIN})
    assert "access-control-allow-origin" not in response.headers


def test_configured_origin_gets_cors_and_others_do_not(make_client, auth):
    client = make_client(cors_origins=(ORIGIN,))
    ok = client.get("/personas", headers={**auth, "Origin": ORIGIN})
    assert ok.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-credentials" not in ok.headers
    other = client.get("/personas", headers={**auth, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_preflight_needs_no_token_and_reaches_nothing(make_client, upstream):
    client = make_client(cors_origins=(ORIGIN,))
    preflight = client.options(
        "/persona/chat",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "authorization,content-type"},
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == ORIGIN
    assert "authorization" in preflight.headers["access-control-allow-headers"].lower()
    refused = client.options(
        "/persona/chat",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert refused.status_code == 400
    assert upstream.requests == []


def test_a_401_still_carries_cors_so_the_client_can_read_it(make_client):
    client = make_client(cors_origins=(ORIGIN,))
    response = client.get("/personas", headers={"Origin": ORIGIN})
    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == ORIGIN


# ---- configuration ------------------------------------------------------------------


def test_config_from_env(tmp_path):
    config = SurfaceConfig.from_env({
        "COMPANION_SURFACE_CORS_ORIGINS": "tauri://localhost, http://tauri.localhost ,",
        "COMPANION_SURFACE_TOKEN_FILE": str(tmp_path / "d.json"),
        "COMPANION_SURFACE_PORT": "8111",
        "COMPANION_SURFACE_UPSTREAM": "http://127.0.0.1:8001/",
    })
    assert config.cors_origins == ("tauri://localhost", "http://tauri.localhost")
    assert config.token_file == tmp_path / "d.json"
    assert config.port == 8111
    assert config.upstream == "http://127.0.0.1:8001"
    default = SurfaceConfig.from_env({})
    assert default.cors_origins == () and default.port == 8100
    assert (default.requests_per_minute, default.image_jobs_per_hour) == (120, 6)
    tuned = SurfaceConfig.from_env({
        "COMPANION_SURFACE_REQUESTS_PER_MINUTE": "30", "COMPANION_SURFACE_IMAGE_JOBS_PER_HOUR": "2",
    })
    assert (tuned.requests_per_minute, tuned.image_jobs_per_hour) == (30, 2)
    for name in ("COMPANION_SURFACE_REQUESTS_PER_MINUTE", "COMPANION_SURFACE_IMAGE_JOBS_PER_HOUR"):
        with pytest.raises(SurfaceConfigError):
            SurfaceConfig.from_env({name: "0"})  # a limit cannot be switched off
    assert default.upstream == "http://127.0.0.1:8000"


@pytest.mark.parametrize("origin", ["*", "null", "https://*.example.com", "tauri://localhost/", "localhost"])
def test_wildcard_and_malformed_origins_are_refused(origin):
    with pytest.raises(SurfaceConfigError):
        SurfaceConfig(cors_origins=(origin,))


@pytest.mark.parametrize(
    "upstream_url",
    ["http://192.168.1.10:8000", "https://127.0.0.1:8000", "http://example.com",
     "http://127.0.0.1:8000/wallet", "http://0.0.0.0:8000"],
)
def test_non_loopback_upstream_is_refused(upstream_url):
    with pytest.raises(SurfaceConfigError):
        SurfaceConfig(upstream=upstream_url)


def test_bind_address_is_loopback_and_not_configurable():
    from src.companion_surface import __main__ as entry

    assert entry.BIND_HOST == "127.0.0.1"
    source = (PACKAGE / "__main__.py").read_text()
    assert "0.0.0.0" not in source
    assert "COMPANION_SURFACE_HOST" not in source


def test_uvicorn_is_told_not_to_trust_forwarded_headers(monkeypatch):
    """With proxy_headers on, uvicorn rewrites the peer from X-Forwarded-For — the
    header Tailscale Serve sets — and the loopback check would then judge the
    remote address instead of the socket's."""
    from src.companion_surface import __main__ as entry

    seen = {}
    monkeypatch.setattr(entry.uvicorn, "run", lambda app, **kwargs: seen.update(kwargs))
    monkeypatch.setenv("COMPANION_SURFACE_TOKEN_FILE", "/nonexistent/never-read.json")
    entry.main()
    assert seen["host"] == "127.0.0.1"
    assert seen["proxy_headers"] is False
    assert seen["access_log"] is False


def test_the_surface_imports_nothing_from_the_coordinator():
    """It must never load the coordinator's settings, its .env or its databases."""
    offenders = []
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                if "coordinator" in name or name.split(".")[0] in {"dotenv", "pydantic_settings"}:
                    offenders.append((path.name, name))
    assert offenders == []
    assert len(list(PACKAGE.glob("*.py"))) >= 6
