"""The allowlist on its own, and against the coordinator's real router."""

from __future__ import annotations

import re

import pytest
from surface_cases import ALLOWED, BYPASS_ATTEMPTS, DENIED, MEDIA

from src.companion_surface import allowlist
from src.companion_surface.allowlist import is_allowed, is_denied


@pytest.mark.parametrize(("method", "path"), ALLOWED)
def test_listed_routes_are_allowed(method, path):
    assert is_allowed(method, path)


@pytest.mark.parametrize(("method", "path"), DENIED)
def test_everything_else_is_denied(method, path):
    assert not is_allowed(method, path)


@pytest.mark.parametrize("path", BYPASS_ATTEMPTS)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_encoded_dotted_and_cased_paths_never_match(method, path):
    assert not is_allowed(method, path)


def test_non_string_path_is_denied():
    assert not is_allowed("GET", None)  # type: ignore[arg-type]
    assert not is_allowed("GET", b"/sessions")  # type: ignore[arg-type]


def test_no_rule_can_reach_a_denied_prefix():
    """The deny list is checked first, so a careless future rule cannot open it."""
    for prefix in allowlist.DENIED_PREFIXES:
        assert is_denied(prefix)
        assert is_denied(prefix + "/anything")
        assert is_denied(prefix.upper())
        for method in ("GET", "POST", "PUT", "DELETE", "PATCH"):
            assert not is_allowed(method, prefix)
            assert not is_allowed(method, prefix + "/x")


def test_deny_list_holds_even_against_a_careless_rule(monkeypatch):
    """Add the widest rule someone could write; the denied prefixes must stay shut."""
    careless = tuple(
        allowlist.Rule(method, re.compile(r"/.*"), allowlist.SCOPE_SESSION)
        for method in ("GET", "POST", "PUT", "DELETE", "PATCH")
    )
    monkeypatch.setattr(allowlist, "RULES", (*allowlist.RULES, *careless))
    assert is_allowed("GET", "/anything/at/all")  # the careless rule really is in force
    for method, path in [
        ("POST", "/wallet/confirm/abc"),
        ("POST", "/wallet/strategy/approve"),
        ("POST", "/WALLET/confirm/abc"),
        ("GET", "/docs"),
        ("GET", "/redoc"),
        ("GET", "/openapi.json"),
        ("POST", "/auth/google"),
        ("POST", "/sessions/import"),
        ("POST", "/sessions/s1/image/generate"),
        ("POST", "/sessions/s1/media/fixture"),
        ("GET", "/sessions/s1/export"),
    ]:
        assert not is_allowed(method, path), (method, path)


def test_no_rule_contains_a_wildcard_segment():
    """Every variable segment is the bounded id class; nothing matches '/' or '.'."""
    for rule in allowlist.RULES:
        assert ".*" not in rule.pattern.pattern
        assert ".+" not in rule.pattern.pattern
        assert "%" not in rule.pattern.pattern
        assert not rule.pattern.fullmatch("/sessions/a.b")
    assert not re.fullmatch(allowlist._SEG, "..")
    assert not re.fullmatch(allowlist._SEG, "a/b")
    assert not re.fullmatch(allowlist._SEG, "")


def test_every_rule_declares_a_known_scope_and_a_consistent_body():
    """A rule the surface cannot scope must not exist; it would forward unscoped."""
    scopes = {
        allowlist.SCOPE_PERSONAS_LIST, allowlist.SCOPE_SESSIONS_LIST, allowlist.SCOPE_PERSONA_PATH,
        allowlist.SCOPE_PERSONA_BODY, allowlist.SCOPE_SESSION, allowlist.SCOPE_JOB,
        allowlist.SCOPE_CLAIM,
    }
    for rule in allowlist.RULES:
        assert rule.scope in scopes, rule
        groups = set(rule.pattern.groupindex)
        if rule.scope == allowlist.SCOPE_SESSION:
            assert "session" in groups, rule
        if rule.scope == allowlist.SCOPE_JOB:
            assert "job" in groups, rule
        if rule.scope == allowlist.SCOPE_PERSONA_PATH:
            assert "persona" in groups, rule
        if rule.scope == allowlist.SCOPE_PERSONA_BODY:
            assert rule.persona_field and rule.persona_field in rule.fields, rule
        if rule.method in ("GET", "DELETE"):
            assert rule.fields == (), rule


def test_no_rule_forwards_a_field_the_coordinator_keeps_for_itself():
    """``ChatBody`` carries fields only ``handle_session_chat`` may set."""
    internal = {"extra_system_context", "session_id", "source_type", "latency_ms",
                "multi_message_id", "multi_message_index"}
    for rule in allowlist.RULES:
        assert not internal & set(rule.fields), rule


# ---- against the real coordinator router ------------------------------------


def _coordinator_routes():
    from fastapi.routing import APIRoute

    from src.coordinator.server import app

    return [r for r in app.routes if isinstance(r, APIRoute)], app


def _concrete(path_template: str) -> str:
    """Fill ``{param}`` with a value every id rule would accept."""
    return re.sub(r"\{[^}]+\}", "x1", path_template)


def test_no_wallet_route_is_reachable():
    """Enumerated from the router, not from a list someone has to remember to update."""
    routes, _ = _coordinator_routes()
    wallet = [r for r in routes if "wallet" in (r.tags or []) or r.path.startswith("/wallet")]
    assert len(wallet) >= 12, "the wallet router was not found — this test would pass vacuously"
    for route in wallet:
        for method in route.methods:
            assert not is_allowed(method, _concrete(route.path)), (method, route.path)
            assert not is_allowed(method, route.path), (method, route.path)


def test_api_description_routes_exist_and_are_denied():
    """/docs, /redoc and /openapi.json are live on the coordinator; all three are refused."""
    _, app = _coordinator_routes()
    served = {getattr(r, "path", None) for r in app.routes}
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert path in served, f"{path} is no longer served; update the deny list's reasoning"
        assert not is_allowed("GET", path)


def test_every_allow_rule_names_a_real_coordinator_route():
    """A rule with no route behind it is a hole waiting for a route to appear."""
    routes, _ = _coordinator_routes()
    real = {(m, _concrete(r.path)) for r in routes for m in r.methods}
    templated = {(m, r.path) for r in routes for m in r.methods}

    def exists(method: str, path: str) -> bool:
        if (method, path) in real:
            return True
        # Match the concrete test path against each route template.
        for m, template in templated:
            if m != method:
                continue
            regex = re.sub(r"\{[^}]+\}", "[^/]+", re.escape(template).replace(r"\{", "{").replace(r"\}", "}"))
            if re.fullmatch(regex, path):
                return True
        return False

    missing = [(m, p) for m, p in ALLOWED if not exists(m, p)]
    assert not missing, f"allowlisted but not served by the coordinator: {missing}"


def test_every_coordinator_route_is_classified():
    """A new coordinator route must be consciously allowed or refused.

    Default deny already keeps a new route off the surface. This test exists so
    that adding one forces a decision here instead of the route being silently
    unavailable to the companion client — or silently available, if it happens
    to fit an existing rule.
    """
    # APIRoute only: a Mount or a WebSocket route added to the coordinator is
    # invisible here. Harmless under default deny, but it would not be flagged.
    routes, _ = _coordinator_routes()
    allowed_paths = {p for _m, p in ALLOWED}
    known_refused = {
        "/wallet", "/auth", "/nephilim", "/health", "/ready",
        "/sessions/import",
        "/sessions/{session_id}/export",
        "/sessions/{session_id}/media/fixture",
        "/sessions/{session_id}/image/generate",
    }
    unclassified = []
    for route in routes:
        if any(route.path == k or route.path.startswith(k + "/") for k in known_refused):
            for method in route.methods:
                assert not is_allowed(method, _concrete(route.path)), (method, route.path)
            continue
        for method in route.methods:
            concrete = _concrete(route.path)
            if route.path.endswith("/media/{media_id}"):
                concrete = concrete.rsplit("/", 1)[0] + "/" + MEDIA
            if not is_allowed(method, concrete):
                unclassified.append((method, route.path))
            else:
                template_ok = any(
                    re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", route.path), p) for p in allowed_paths
                )
                assert template_ok, f"{route.path} is allowed but has no row in ALLOWED"
    assert not unclassified, (
        f"coordinator routes neither allowed nor listed as refused: {unclassified}"
    )
