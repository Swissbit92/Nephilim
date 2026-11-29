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
* a module in ``src/companion_surface/`` imports from the coordinator;
* a persona a device is paired for by default is wallet-capable by ANY source
  on its card (``toolsets`` or ``mcp_access``), or leaves its tools to the
  rarity fallback instead of declaring them;
* any card's ``toolsets`` and ``mcp_access`` disagree about the wallet. The tool
  registry reads the first and the chat route's wallet flow reads the second, so
  a card where they differ is one field edit from a persona that holds "no
  wallet tools" and still runs the wallet flow;
* the chat route, the intent classifier or the prompt builder spells the wallet
  gate out inline instead of calling ``wallet_capability.mcp_grants_wallet``, or
  the surface stops reading the coordinator's ``wallet_capable`` answer;
* a rule forwards a body field the coordinator keeps for its own calls.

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
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WALLET_ROUTES = ROOT / "src" / "coordinator" / "routes" / "wallet.py"
PACKAGE = ROOT / "src" / "companion_surface"
TOKENS = PACKAGE / "tokens.py"
PERSONA_DIR = ROOT / "personas"
HTTP_METHODS = ("get", "post", "put", "delete", "patch")
#: Fields of the coordinator's request models that only its own code may set.
INTERNAL_FIELDS = {
    "extra_system_context", "session_id", "source_type", "latency_ms",
    "multi_message_id", "multi_message_index",
}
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


def default_personas() -> list[str]:
    """``DEFAULT_PERSONAS`` read from tokens.py (it needs Python 3.11 to import)."""
    tree = ast.parse(TOKENS.read_text(encoding="utf-8"))
    for node in tree.body:
        target = getattr(node, "target", None) or (getattr(node, "targets", None) or [None])[0]
        if getattr(target, "id", "") == "DEFAULT_PERSONAS" and isinstance(node.value, ast.Tuple):
            return [e.value for e in node.value.elts if isinstance(e, ast.Constant)]
    return []


_WALLET_NAMES = {"wallet", "solana_wallet"}


def load_cards(persona_dir: pathlib.Path) -> dict:
    cards = {}
    for path in sorted(persona_dir.glob("*.json")):
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(card, dict) and isinstance(card.get("key"), str):
            cards[card["key"]] = card
    return cards


def _names(value: object) -> set:
    return set(value) if isinstance(value, (list, tuple)) else set()


def wallet_problems(keys: list, persona_dir: pathlib.Path = PERSONA_DIR) -> list:
    """Why a default persona must not be reachable, read from the cards themselves.

    The UNION of the fields, not the registry's precedence: an earlier version
    read ``toolsets`` when present and ignored ``mcp_access``, which is the exact
    reading that let a persona with ``solana_wallet`` in ``mcp_access`` pass. At
    run time the surface asks the coordinator's own predicate; this is the
    static half, so a card edit is caught in review.
    """
    cards = load_cards(persona_dir)
    problems = []
    for key in keys:
        card = cards.get(key)
        if card is None:
            problems.append(f"default persona {key!r} has no card in personas/")
            continue
        toolsets, mcp = card.get("toolsets"), card.get("mcp_access")
        if toolsets is None and mcp is None:
            problems.append(f"default persona {key!r} declares no tools; the rarity fallback decides")
        for field, value in (("toolsets", toolsets), ("mcp_access", mcp)):
            if value is not None and not isinstance(value, (list, tuple)):
                problems.append(f"default persona {key!r}: {field} is not a list")
            if _WALLET_NAMES & _names(value):
                problems.append(f"default persona {key!r} is wallet-capable through {field}")
    return problems


def card_disagreements(persona_dir: pathlib.Path = PERSONA_DIR) -> list:
    """Cards whose two grant fields give different answers about the wallet."""
    problems = []
    for key, card in load_cards(persona_dir).items():
        toolsets, mcp = card.get("toolsets"), card.get("mcp_access")
        if toolsets is None or mcp is None:
            continue  # one field only: nothing to disagree with
        in_toolsets = bool(_WALLET_NAMES & _names(toolsets))
        in_mcp = bool(_WALLET_NAMES & _names(mcp))
        if in_toolsets != in_mcp:
            where = "mcp_access but not toolsets" if in_mcp else "toolsets but not mcp_access"
            problems.append(f"persona {key!r} grants the wallet in {where}")
    return problems


def gate_problems() -> list:
    """The chat pipeline must decide through the shared gate, and the surface must read it."""
    problems = []
    coordinator = ROOT / "src" / "coordinator"
    for rel, expected in (
        ("routes/chat.py", 2), ("tools/intent_classifier.py", 1), ("prompt_builder.py", 1),
    ):
        tree = ast.parse((coordinator / rel).read_text(encoding="utf-8"))
        calls = sum(
            1 for n in ast.walk(tree)
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "mcp_grants_wallet"
        )
        inline = sum(
            1 for n in ast.walk(tree)
            if isinstance(n, ast.Compare)
            and any(isinstance(x, ast.Constant) and x.value == "solana_wallet"
                    for x in [n.left, *n.comparators])
        )
        if inline:
            problems.append(f"{rel} spells the wallet gate out inline ({inline}x)")
        if calls < expected:
            problems.append(f"{rel} calls mcp_grants_wallet {calls}x, expected at least {expected}")
    app = ast.parse((PACKAGE / "app.py").read_text(encoding="utf-8"))
    if not any(isinstance(n, ast.Constant) and n.value == "wallet_capable" for n in ast.walk(app)):
        problems.append("the surface no longer reads the coordinator's `wallet_capable` answer")
    return problems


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
    allowlist.RULES = (
        *original,
        *(allowlist.Rule(m, re.compile(r"/.*"), allowlist.SCOPE_SESSION) for m in methods),
    )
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

    defaults = default_personas()
    if not defaults:
        print("UNDETERMINED: DEFAULT_PERSONAS was not found in tokens.py")
        return 2
    failures += wallet_problems(defaults)
    failures += card_disagreements()
    failures += gate_problems()

    for rule in allowlist.RULES:
        leaked = INTERNAL_FIELDS & set(rule.fields)
        if leaked:
            failures.append(
                f"{rule.method} {rule.pattern.pattern} forwards internal field(s) {sorted(leaked)}"
            )

    if failures:
        print("FAIL: the companion surface is wider than it may be")
        for line in failures:
            print(f"  - {line}")
        return 1
    print(
        f"OK: {len(routes)} wallet routes and 3 API-description routes are refused "
        f"for {len(methods)} methods each, bind address is 127.0.0.1, "
        f"default personas {defaults} are not wallet-capable by any card field, "
        f"no card's fields disagree about the wallet"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
