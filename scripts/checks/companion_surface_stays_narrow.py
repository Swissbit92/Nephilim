#!/usr/bin/env python3
"""The companion surface forwards no wallet route and listens on loopback only.

Exits 1 when any of these holds:

* a route declared in ``src/coordinator/routes/wallet.py`` is allowed by the
  surface's allowlist, for any method;
* ``/docs``, ``/redoc`` or ``/openapi.json`` is allowed;
* the deny list no longer holds against a catch-all rule (it is meant to
  survive a careless edit to the rules, so it is tested with one);
* the surface's bind address is anything but ``127.0.0.1``, or uvicorn is not
  started with ``proxy_headers=False`` (with it on, the peer address the
  loopback check reads comes from ``X-Forwarded-For``);
* a module in ``src/companion_surface/`` imports from the coordinator.

Exits 2 when it cannot find the wallet routes it is supposed to test: "found
nothing to check" must not read as a pass.

Reads the wallet router with ``ast`` rather than importing the app, because
``invariants_run.py`` runs under the system interpreter, which has no FastAPI.
The allowlist itself IS imported — it depends on ``re`` alone, so the function
that runs in production is the one being asked.

The blind spot of that AST read, stated: it sees ``@router.<method>("...")``
decorators and the ``APIRouter(prefix=...)`` in that one file. A wallet route
registered some other way, or in another file, is invisible to it. The pytest
suite covers that case from the other side by enumerating the live router
(``tests/backend/companion_surface/test_surface_allowlist.py``).
"""

from __future__ import annotations

import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WALLET_ROUTES = ROOT / "src" / "coordinator" / "routes" / "wallet.py"
PACKAGE = ROOT / "src" / "companion_surface"
HTTP_METHODS = ("get", "post", "put", "delete", "patch")
#: The wallet router declares 12 routes today. Fewer than this many found means
#: the read is broken, not that the router shrank to nothing.
MIN_WALLET_ROUTES = 8

sys.path.insert(0, str(ROOT))


def wallet_routes() -> list[tuple[str, str]]:
    """(METHOD, path) for every decorator route in the wallet router file."""
    tree = ast.parse(WALLET_ROUTES.read_text(encoding="utf-8"))
    prefix = ""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "APIRouter":
            for kw in node.keywords:
                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                    prefix = str(kw.value.value)
    found: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            if dec.func.attr not in HTTP_METHODS or not dec.args:
                continue
            first = dec.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                found.append((dec.func.attr.upper(), prefix + first.value))
    return found


def coordinator_imports() -> list[str]:
    offenders = []
    for path in sorted(PACKAGE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            offenders += [f"{path.name}: {n}" for n in names if "coordinator" in n]
    return offenders


def bind_host() -> str | None:
    tree = ast.parse((PACKAGE / "__main__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            if any(getattr(t, "id", "") == "BIND_HOST" for t in node.targets):
                return str(node.value.value)
    return None


def proxy_headers_off() -> bool:
    """True when the uvicorn.run(...) call passes the literal proxy_headers=False."""
    tree = ast.parse((PACKAGE / "__main__.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "run":
            for kw in node.keywords:
                if kw.arg == "proxy_headers":
                    return isinstance(kw.value, ast.Constant) and kw.value.value is False
    return False


def main() -> int:
    try:
        from src.companion_surface import allowlist
    except Exception as exc:  # noqa: BLE001
        print(f"UNDETERMINED: cannot import the allowlist ({type(exc).__name__}: {exc})")
        return 2

    routes = wallet_routes()
    if len(routes) < MIN_WALLET_ROUTES:
        print(
            f"UNDETERMINED: found {len(routes)} wallet routes in {WALLET_ROUTES.name}, "
            f"expected at least {MIN_WALLET_ROUTES} — the read is broken, nothing was checked"
        )
        return 2

    failures: list[str] = []
    methods = [m.upper() for m in HTTP_METHODS]

    for _declared, path in routes:
        concrete = re.sub(r"\{[^}]+\}", "x1", path)
        for method in methods:
            if allowlist.is_allowed(method, concrete) or allowlist.is_allowed(method, path):
                failures.append(f"wallet route reachable: {method} {path}")

    for path in ("/docs", "/redoc", "/openapi.json"):
        for method in methods:
            if allowlist.is_allowed(method, path):
                failures.append(f"API description reachable: {method} {path}")

    # The deny list must hold even if someone adds the widest possible rule.
    original = allowlist.RULES
    allowlist.RULES = (*original, (frozenset(methods), re.compile(r"/.*")))
    try:
        if not allowlist.is_allowed("GET", "/anything"):
            print("UNDETERMINED: the catch-all probe rule did not take effect")
            return 2
        for _declared, path in routes:
            concrete = re.sub(r"\{[^}]+\}", "x1", path)
            for method in methods:
                if allowlist.is_allowed(method, concrete):
                    failures.append(f"deny list does not cover: {method} {path}")
        for path in ("/docs", "/redoc", "/openapi.json"):
            if allowlist.is_allowed("GET", path):
                failures.append(f"deny list does not cover: GET {path}")
    finally:
        allowlist.RULES = original

    host = bind_host()
    if host != "127.0.0.1":
        failures.append(f"bind address is {host!r}, not '127.0.0.1'")
    if not proxy_headers_off():
        failures.append("uvicorn is not started with proxy_headers=False")

    failures += [f"surface imports the coordinator: {o}" for o in coordinator_imports()]

    if failures:
        print("FAIL: the companion surface is wider than it may be")
        for line in failures:
            print(f"  - {line}")
        return 1
    print(
        f"OK: {len(routes)} wallet routes and 3 API-description routes are refused "
        f"for {len(methods)} methods each, bind address is 127.0.0.1"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
