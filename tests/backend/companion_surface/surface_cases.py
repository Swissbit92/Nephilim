"""Route cases shared by the allowlist tests and the end-to-end surface tests."""

from __future__ import annotations

SID = "0b9d3c1e-5a1f-4a7e-9b1c-2f4e6a8c0d12"
#: A session and an image job that belong to the wallet-capable persona.
EEVA_SID = "e0e0e0e0-1111-4222-8333-444455556666"
EEVA_JOB = "e" * 32
#: Sent with every body-carrying request in the route-level tests. Each rule
#: forwards only the fields it names, so one superset serves all of them.
BODY = {
    "persona": "gwen", "persona_key": "gwen", "message": "hi", "role": "user",
    "content": "c", "title": "t", "text": "x", "note": "n", "hint": "h",
}
JOB = "a" * 32
MEDIA = "0123456789abcdef0123456789abcdef"

ALLOWED = [
    ("GET", "/personas"),
    ("GET", "/personas/gwen/toolkit"),
    ("POST", "/persona/summary"),
    ("POST", "/persona/chat"),
    ("POST", "/persona/greet"),
    ("GET", "/sessions"),
    ("POST", "/sessions"),
    ("GET", f"/sessions/{SID}"),
    ("PUT", f"/sessions/{SID}"),
    ("DELETE", f"/sessions/{SID}"),
    ("POST", f"/sessions/{SID}/messages"),
    ("DELETE", f"/sessions/{SID}/messages"),
    ("POST", f"/sessions/{SID}/chat"),
    ("POST", f"/sessions/{SID}/greet"),
    ("POST", f"/sessions/{SID}/regenerate"),
    ("POST", f"/sessions/{SID}/continue"),
    ("POST", f"/sessions/{SID}/undo"),
    ("POST", f"/sessions/{SID}/narrate"),
    ("POST", f"/sessions/{SID}/impersonate"),
    ("GET", f"/sessions/{SID}/meta"),
    ("GET", f"/sessions/{SID}/note"),
    ("PUT", f"/sessions/{SID}/note"),
    ("DELETE", f"/sessions/{SID}/note"),
    ("GET", f"/sessions/{SID}/emotional-state"),
    ("GET", f"/sessions/{SID}/media/{MEDIA}"),
    ("POST", "/notifications/claim"),
    ("POST", f"/notifications/{JOB}/nack"),
    ("GET", f"/notifications/jobs/{JOB}"),
]

DENIED = [
    # trade execution and strategy
    ("POST", "/wallet/confirm/abc"),
    ("POST", "/wallet/cancel/abc"),
    ("POST", "/wallet/strategy/approve"),
    ("POST", "/wallet/strategy/reject/abc"),
    ("POST", "/wallet/strategy/abc/pause"),
    ("GET", "/wallet/strategies"),
    ("GET", "/wallet/balance/default_user"),
    ("POST", "/wallet/create"),
    ("DELETE", "/wallet/delete/default_user"),
    ("GET", "/wallet"),
    ("POST", "/strategy/approve"),
    # API description
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
    # auth, progression, health, admin/debug
    ("POST", "/auth/google"),
    ("POST", "/auth/refresh"),
    ("GET", "/auth/me"),
    ("POST", "/nephilim/seeker/u1/resonance"),
    ("GET", "/nephilim/ranks"),
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/admin"),
    ("GET", "/debug/vars"),
    # development and bulk-data session routes
    ("POST", "/sessions/import"),
    ("GET", "/sessions/import"),
    ("GET", f"/sessions/{SID}/export"),
    ("POST", f"/sessions/{SID}/media/fixture"),
    ("POST", f"/sessions/{SID}/image/generate"),
    # unknown
    ("GET", "/"),
    ("GET", ""),
    ("GET", "/unknown"),
    ("GET", "/sessions/"),
    ("GET", f"/sessions/{SID}/"),
    ("GET", f"/sessions/{SID}/unknown"),
    ("GET", f"/sessions/{SID}/media/not-a-media-id"),
    # right path, wrong method
    ("DELETE", "/personas"),
    ("GET", "/persona/chat"),
    ("PATCH", f"/sessions/{SID}"),
    ("GET", "/notifications/claim"),
    ("POST", f"/sessions/{SID}/emotional-state"),
]

#: Shapes a proxy that normalises before matching would let through.
BYPASS_ATTEMPTS = [
    f"/sessions/{SID}/../../wallet/confirm/abc",
    "/sessions/..%2fwallet%2fconfirm%2fabc",
    "/sessions/%2e%2e/wallet/confirm/abc",
    "/%77allet/confirm/abc",
    "/WALLET/confirm/abc",
    "/Wallet/strategy/approve",
    "//wallet/confirm/abc",
    "/sessions//wallet/confirm/abc",
    "/sessions/../docs",
    "/DOCS",
    "/OpenAPI.json",
    "/docs/",
    "/openapi.json/",
    "/sessions/x;/wallet/confirm/abc",
    "/sessions/x/chat/../../../wallet/confirm/abc",
    "/sessions\\..\\wallet",
    "/sessions/x/chat\n",
    "/sessions/x/chat%00",
    "/sessions/x/chat?",
    "/wallet%2fconfirm%2fabc",
    "/personas/..",
    "/personas/./",
    "sessions",
]
