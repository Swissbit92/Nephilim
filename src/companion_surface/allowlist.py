"""Which coordinator routes a remote companion client may reach.

Default deny. A request is forwarded only when its method and its RAW path
match one rule below exactly; everything else is refused before the
coordinator is contacted.

**The match runs on the raw, undecoded path, and the same bytes are what gets
forwarded.** A proxy that matches a decoded path and forwards the raw one (or
the reverse) is checked against one string and routed on another, which is how
``/sessions/..%2fwallet/confirm/x`` style bypasses work. Here no rule contains
``%``, ``.`` or an empty segment, and every rule is a ``fullmatch``, so an
encoded or dotted path cannot match anything — there is nothing to normalise
and therefore nothing to disagree about.

``DENIED_PREFIXES`` is not what keeps those routes out — default deny already
does. It exists so the refusal of the routes that matter survives a careless
future edit to ``RULES``: it is checked first and a test asserts no rule can
match under it.
"""

from __future__ import annotations

import re

#: One path segment naming a session, persona or job. Session ids are uuid4
#: strings, job ids uuid4 hex, persona keys ``[A-Za-z0-9_]``. No dot, so a
#: segment can never be ``.`` or ``..``.
_SEG = r"[A-Za-z0-9_-]{1,64}"

#: A stored image id is uuid4().hex — the same shape ``media_storage`` enforces.
_MEDIA_ID = r"[0-9a-f]{32}"

#: (methods, path pattern). Verified against ``src/coordinator/routes/`` and
#: re-checked against the live router by ``test_allowlist_matches_coordinator``.
_RULE_SPECS: tuple[tuple[tuple[str, ...], str], ...] = (
    # personas
    (("GET",), r"/personas"),
    (("GET",), rf"/personas/{_SEG}/toolkit"),
    (("POST",), r"/persona/summary"),
    # chat + greet
    (("POST",), r"/persona/chat"),
    (("POST",), r"/persona/greet"),
    # sessions
    (("GET", "POST"), r"/sessions"),
    (("GET", "PUT", "DELETE"), rf"/sessions/{_SEG}"),
    (("POST", "DELETE"), rf"/sessions/{_SEG}/messages"),
    (("POST",), rf"/sessions/{_SEG}/(?:chat|greet|regenerate|continue|undo|narrate|impersonate)"),
    (("GET",), rf"/sessions/{_SEG}/meta"),
    (("GET", "PUT", "DELETE"), rf"/sessions/{_SEG}/note"),
    # emotional state
    (("GET",), rf"/sessions/{_SEG}/emotional-state"),
    # media (read one stored image)
    (("GET",), rf"/sessions/{_SEG}/media/{_MEDIA_ID}"),
    # notifications
    (("POST",), r"/notifications/claim"),
    (("POST",), rf"/notifications/{_SEG}/nack"),
    (("GET",), rf"/notifications/jobs/{_SEG}"),
)

RULES: tuple[tuple[frozenset[str], re.Pattern[str]], ...] = tuple(
    (frozenset(methods), re.compile(pattern)) for methods, pattern in _RULE_SPECS
)

#: Never forwarded, whatever ``RULES`` says. Matched case-insensitively on the
#: first path segment(s).
DENIED_PREFIXES: tuple[str, ...] = (
    "/wallet",        # trade execution, strategy approval, wallet create/delete
    "/strategy",      # no such top-level route today; reserved so one cannot appear
    "/docs",
    "/redoc",
    "/openapi.json",
    "/auth",          # Google OAuth / JWT — the surface authenticates by device token
    "/nephilim",      # progression writes (award resonance, set faction)
    "/health",        # leaks the model name and DB errors
    "/ready",
    "/api",
    "/admin",
    "/debug",
)

#: Session-scoped routes that are development or bulk-data surfaces.
#: ``/sessions/import`` accepts a client-supplied session id (a recorded
#: path-traversal vector into the media root).
_DENIED_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"/sessions/import",
        rf"/sessions/{_SEG}/export",
        rf"/sessions/{_SEG}/media/fixture",
        rf"/sessions/{_SEG}/image/generate",
    )
)


def is_denied(path: str) -> bool:
    """True when ``path`` is on the explicit deny list."""
    lowered = path.lower()
    for prefix in DENIED_PREFIXES:
        if lowered == prefix or lowered.startswith(prefix + "/"):
            return True
    return any(p.fullmatch(path) for p in _DENIED_PATTERNS)


def is_allowed(method: str, path: str) -> bool:
    """True when ``method path`` may be forwarded to the coordinator.

    ``path`` must be the raw request path, without the query string.
    """
    if not isinstance(path, str) or not path.startswith("/"):
        return False
    if is_denied(path):
        return False
    for methods, pattern in RULES:
        if method in methods and pattern.fullmatch(path):
            return True
    return False
