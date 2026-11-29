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

**A rule also says what the request may carry.** ``fields`` is the list of
top-level JSON body fields that are forwarded; every other field is dropped,
and a rule with no ``fields`` forwards no body at all. The coordinator's
request models hold fields meant for its own internal calls
(``extra_system_context``, ``session_id`` on a stateless chat, a message
``role``), and a path check alone would hand those to a remote caller.

``scope`` says which persona the request touches and where to find it, so the
surface can refuse a persona the device is not paired for.

``DENIED_PREFIXES`` is not what keeps those routes out — default deny already
does. It exists so the refusal of the routes that matter survives a careless
future edit to ``RULES``: it is checked first and a test asserts no rule can
match under it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: One path segment naming a session, persona or job. Session ids are uuid4
#: strings, job ids uuid4 hex, persona keys ``[A-Za-z0-9_]``. No dot, so a
#: segment can never be ``.`` or ``..``.
_SEG = r"[A-Za-z0-9_-]{1,64}"

#: A stored image id is uuid4().hex — the same shape ``media_storage`` enforces.
_MEDIA_ID = r"[0-9a-f]{32}"

_SESSION = rf"/sessions/(?P<session>{_SEG})"

# Where the persona a request touches is found.
SCOPE_PERSONAS_LIST = "personas_list"    # response is a list of personas: filter it
SCOPE_SESSIONS_LIST = "sessions_list"    # response is a list of sessions: filter it
SCOPE_PERSONA_PATH = "persona_path"      # the path names the persona
SCOPE_PERSONA_BODY = "persona_body"      # the body names it, in ``persona_field``
SCOPE_SESSION = "session"                # the path names a session; its persona decides
SCOPE_JOB = "job"                        # the path names an image job; its session decides
SCOPE_CLAIM = "claim"                    # the query is rewritten to the device's personas


@dataclass(frozen=True)
class Rule:
    """One forwardable route."""

    method: str
    pattern: re.Pattern[str]
    scope: str
    #: Top-level JSON body fields forwarded. Empty: no body is forwarded.
    fields: tuple[str, ...] = ()
    #: For ``SCOPE_PERSONA_BODY``: the body field holding the persona key.
    persona_field: str = ""
    #: Runs a generation through the coordinator's chat pipeline, which is also
    #: what can queue an image job. Counted against the device's image budget.
    turn: bool = False


@dataclass(frozen=True)
class Match:
    rule: Rule
    params: dict[str, str]


def _rule(method: str, pattern: str, scope: str, **kwargs) -> Rule:
    return Rule(method, re.compile(pattern), scope, **kwargs)


#: Verified against ``src/coordinator/routes/`` and re-checked against the live
#: router by the tests in ``test_surface_allowlist.py``.
RULES: tuple[Rule, ...] = (
    # personas
    _rule("GET", r"/personas", SCOPE_PERSONAS_LIST),
    _rule("GET", rf"/personas/(?P<persona>{_SEG})/toolkit", SCOPE_PERSONA_PATH),
    _rule("POST", r"/persona/summary", SCOPE_PERSONA_BODY,
          fields=("persona",), persona_field="persona"),
    # chat + greet (stateless)
    _rule("POST", r"/persona/chat", SCOPE_PERSONA_BODY,
          fields=("persona", "message", "history"), persona_field="persona", turn=True),
    _rule("POST", r"/persona/greet", SCOPE_PERSONA_BODY,
          fields=("persona",), persona_field="persona"),
    # sessions
    _rule("GET", r"/sessions", SCOPE_SESSIONS_LIST),
    _rule("POST", r"/sessions", SCOPE_PERSONA_BODY,
          fields=("persona_key", "title"), persona_field="persona_key"),
    _rule("GET", _SESSION, SCOPE_SESSION),
    _rule("PUT", _SESSION, SCOPE_SESSION, fields=("title",)),
    _rule("DELETE", _SESSION, SCOPE_SESSION),
    # No `ts`: the coordinator stamps the message. A device that could set it
    # could back-date a turn, and the fact-extraction window reads that column.
    _rule("POST", rf"{_SESSION}/messages", SCOPE_SESSION, fields=("role", "content")),
    _rule("DELETE", rf"{_SESSION}/messages", SCOPE_SESSION),
    _rule("POST", rf"{_SESSION}/chat", SCOPE_SESSION, fields=("message",), turn=True),
    _rule("POST", rf"{_SESSION}/(?:regenerate|continue)", SCOPE_SESSION, turn=True),
    _rule("POST", rf"{_SESSION}/narrate", SCOPE_SESSION, fields=("text",), turn=True),
    _rule("POST", rf"{_SESSION}/impersonate", SCOPE_SESSION, fields=("hint",)),
    _rule("POST", rf"{_SESSION}/(?:greet|undo)", SCOPE_SESSION),
    _rule("GET", rf"{_SESSION}/meta", SCOPE_SESSION),
    _rule("GET", rf"{_SESSION}/note", SCOPE_SESSION),
    _rule("PUT", rf"{_SESSION}/note", SCOPE_SESSION, fields=("note",)),
    _rule("DELETE", rf"{_SESSION}/note", SCOPE_SESSION),
    # emotional state
    _rule("GET", rf"{_SESSION}/emotional-state", SCOPE_SESSION),
    # media (read one stored image)
    _rule("GET", rf"{_SESSION}/media/{_MEDIA_ID}", SCOPE_SESSION),
    # notifications
    _rule("POST", r"/notifications/claim", SCOPE_CLAIM),
    _rule("POST", rf"/notifications/(?P<job>{_SEG})/nack", SCOPE_JOB),
    _rule("GET", rf"/notifications/jobs/(?P<job>{_SEG})", SCOPE_JOB),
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


def match(method: str, path: str) -> Match | None:
    """The rule ``method path`` falls under, or None when it may not be forwarded.

    ``path`` must be the raw request path, without the query string.
    """
    if not isinstance(path, str) or not path.startswith("/"):
        return None
    if is_denied(path):
        return None
    for rule in RULES:
        if rule.method != method:
            continue
        found = rule.pattern.fullmatch(path)
        if found:
            return Match(rule, found.groupdict())
    return None


def is_allowed(method: str, path: str) -> bool:
    """True when ``method path`` may be forwarded to the coordinator."""
    return match(method, path) is not None
