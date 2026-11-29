"""One definition of a wallet-capable persona, and a guard that it stays one.

The defect this file exists for: the chat route opened the wallet flow on
``mcp_access`` while the tool registry — which the companion surface asked —
let an explicit ``toolsets`` list override ``mcp_access``. A card could hold "no
wallet tools" and still hand a recovery phrase to a remote device.

TestClient WITHOUT the context manager, so lifespan never runs (house convention).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.coordinator import wallet_capability
from src.coordinator.wallet_capability import (
    MCP_WALLET,
    WALLET_TOOLSET,
    mcp_grants_wallet,
    persona_is_wallet_capable,
    wallet_sources,
)

SRC = Path(__file__).resolve().parents[3] / "src" / "coordinator"

# ---- every source, alone ---------------------------------------------------------

#: One card per way a persona can end up with wallet behaviour. Each sets
#: exactly ONE source and leaves the others saying "no wallet".
WALLET_BY_ONE_SOURCE = {
    "mcp_access only, no toolsets field": {
        "key": "scratch_a", "rarity": "common", "mcp_access": ["brave_search", "solana_wallet"],
    },
    "mcp_access only, toolsets declared WITHOUT wallet (the reviewed bypass)": {
        "key": "scratch_b", "rarity": "common", "mcp_access": ["brave_search", "solana_wallet"],
        "toolsets": ["web", "image"],
    },
    "toolsets only (registry name), mcp_access without it": {
        "key": "scratch_c", "rarity": "common", "mcp_access": ["brave_search"],
        "toolsets": ["web", "wallet"],
    },
    "toolsets only (legacy alias spelling), mcp_access without it": {
        "key": "scratch_d", "rarity": "common", "mcp_access": ["brave_search"],
        "toolsets": ["web", "solana_wallet"],
    },
    "toolsets only, no mcp_access field at all": {
        "key": "scratch_e", "rarity": "common", "toolsets": ["wallet"],
    },
    "toolsets only, mcp_access explicitly empty": {
        "key": "scratch_f", "rarity": "common", "mcp_access": [], "toolsets": ["wallet"],
    },
}

NO_WALLET = {
    "web and image, both fields": {
        "key": "scratch_n1", "rarity": "common", "mcp_access": ["brave_search"],
        "toolsets": ["web", "image"],
    },
    "nothing granted": {"key": "scratch_n2", "rarity": "common", "mcp_access": [], "toolsets": []},
    "no fields, common": {"key": "scratch_n3", "rarity": "common"},
    # The rarity fallback grants web only. If it ever grants the wallet, this
    # row fails and the registry source in wallet_sources() is what catches it.
    "no fields, legendary (rarity fallback)": {"key": "scratch_n4", "rarity": "legendary"},
    "a tools allowlist naming wallet tools is a restriction, not a grant": {
        "key": "scratch_n5", "rarity": "common", "mcp_access": ["brave_search"],
        "toolsets": ["web"], "tools": ["solana_get_balance", "solana_execute_swap"],
    },
}


@pytest.mark.parametrize("card", WALLET_BY_ONE_SOURCE.values(), ids=WALLET_BY_ONE_SOURCE.keys())
def test_each_source_alone_makes_a_persona_wallet_capable(card):
    assert persona_is_wallet_capable(card) is True
    assert wallet_sources(card)


@pytest.mark.parametrize("card", NO_WALLET.values(), ids=NO_WALLET.keys())
def test_a_persona_with_no_wallet_source_is_not_wallet_capable(card):
    assert wallet_sources(card) == []
    assert persona_is_wallet_capable(card) is False


@pytest.mark.parametrize(
    "card",
    [None, "gwen", [], {"mcp_access": 5}, {"toolsets": 7}, {"mcp_access": ["brave_search"], "toolsets": object()}],
)
def test_a_card_that_cannot_be_read_counts_as_wallet_capable(card):
    """This answers a safety question. "Could not tell" is not "no"."""
    assert persona_is_wallet_capable(card) is True


def test_an_unanswerable_registry_counts_as_wallet_capable(monkeypatch):
    from src.coordinator.tools.registry import registry

    def boom(card):
        raise RuntimeError("registry unavailable")

    monkeypatch.setattr(registry, "toolsets_for_persona", boom)
    assert persona_is_wallet_capable({"key": "x", "mcp_access": [], "toolsets": []}) is True


def test_the_reviewed_bypass_card_fools_the_registry_and_not_the_predicate():
    """The registry alone says "no wallet" for this card. That was the hole."""
    from src.coordinator.tools import registrations  # noqa: F401
    from src.coordinator.tools.registry import registry

    card = WALLET_BY_ONE_SOURCE["mcp_access only, toolsets declared WITHOUT wallet (the reviewed bypass)"]
    assert WALLET_TOOLSET not in registry.toolsets_for_persona(card)
    assert mcp_grants_wallet(card["mcp_access"]) is True  # ...and chat would open the flow
    assert persona_is_wallet_capable(card) is True
    assert wallet_sources(card) == ["mcp_access"]


def test_the_shipped_cards():
    from src.coordinator.routes.personas import _load_all_cards_cached

    verdicts = {c.get("key"): persona_is_wallet_capable(c) for c in _load_all_cards_cached()}
    assert len(verdicts) >= 8
    assert verdicts["gwen"] is False
    assert verdicts["nephilim_eeva"] is True
    assert [k for k, v in verdicts.items() if v] == ["nephilim_eeva"]


# ---- the chat route's gate is the same function ---------------------------------------


@pytest.mark.parametrize(
    "mcp_access",
    [None, [], ["brave_search"], ["solana_wallet"], ["brave_search", "solana_wallet"], (), ("solana_wallet",)],
)
def test_mcp_grants_wallet_is_the_expression_the_call_sites_used_to_spell_out(mcp_access):
    assert mcp_grants_wallet(mcp_access) is ("solana_wallet" in (mcp_access or []))


def _calls(path: Path, name: str) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == name
    )


def test_the_chat_pipeline_decides_through_the_shared_gate():
    """The chat route asks ``may_enter_wallet_flow`` (the gate, applied to the card and
    failing closed) at every wallet decision; the classifier and the prompt builder call the
    gate itself. That each wallet-handler call site is BEHIND one of those is asserted, by
    call, in test_wallet_entry_gate.py."""
    assert _calls(SRC / "routes" / "chat.py", "may_enter_wallet_flow") >= 6
    assert _calls(SRC / "routes" / "chat.py", "mcp_grants_wallet") == 0
    assert _calls(SRC / "tools" / "intent_classifier.py", "mcp_grants_wallet") == 1
    assert _calls(SRC / "prompt_builder.py", "mcp_grants_wallet") == 1


def test_entering_the_flow_is_the_chat_gate_and_fails_closed():
    from src.coordinator.wallet_capability import may_enter_wallet_flow

    assert may_enter_wallet_flow({"mcp_access": ["solana_wallet"]}) is True
    for card in (None, "x", [], {}, {"mcp_access": None}, {"mcp_access": 5},
                 {"mcp_access": ["brave_search"]}, {"toolsets": ["wallet"]}):
        assert may_enter_wallet_flow(card) is False, card


def test_the_predicate_consults_the_gate_the_chat_route_uses():
    """Not a copy of it. If the gate changes, the predicate changes with it."""
    tree = ast.parse(Path(wallet_capability.__file__).read_text(encoding="utf-8"))
    sources_fn = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "wallet_sources"
    )
    called = {getattr(n.func, "id", getattr(n.func, "attr", "")) for n in ast.walk(sources_fn)
              if isinstance(n, ast.Call)}
    assert "mcp_grants_wallet" in called
    assert "toolsets_for_persona" in called


def test_a_changed_gate_changes_the_predicate(monkeypatch):
    """Widen the chat gate to a new field; the predicate must follow without an edit."""
    card = {"key": "x", "rarity": "common", "mcp_access": ["brave_search", "trading"], "toolsets": ["web"]}
    assert persona_is_wallet_capable(card) is False
    monkeypatch.setattr(
        wallet_capability, "mcp_grants_wallet",
        lambda mcp_access: bool({"solana_wallet", "trading"} & set(mcp_access or [])),
    )
    assert persona_is_wallet_capable(card) is True


# ---- the guard: no other wallet decision may exist ---------------------------------------

_WALLET_WORDS = {MCP_WALLET, WALLET_TOOLSET}

#: Every place in src/coordinator that compares something to a wallet string,
#: outside wallet_capability.py. (file, enclosing function, expression) -> why it
#: is not a second definition of "wallet-capable persona".
#:
#: A new entry here is a decision, not a formality. If the new comparison reads a
#: persona CARD to decide wallet behaviour, do not list it: call
#: ``mcp_grants_wallet`` / ``persona_is_wallet_capable`` instead, or add the new
#: source to ``wallet_sources`` — otherwise the companion surface will let that
#: persona through while chat runs the wallet flow for it.
KNOWN_COMPARISONS = {
    ("tools/tool_utils.py", "get_tools_for_persona", "'wallet' in granted"):
        "reads the registry's resolution, which wallet_sources() consults",
    ("tools/tool_utils.py", "get_tools_for_query", "'wallet' in registry.toolsets_for_persona(card)"):
        "reads the registry's resolution, which wallet_sources() consults",
    ("tools/intent_classifier.py", "_classify_semantic_primary", "semantic_intent == 'wallet'"):
        "a router label for the QUERY; reachable only when can_use_wallet came from mcp_grants_wallet",
    ("tools/semantic_router.py", "route_by_embedding", "'wallet' in source"):
        "a router label for the QUERY; gated on the can_use_wallet argument",
    ("services/tool_brain_service.py", "run", "toolset == 'wallet'"):
        "classifies a tool the model already asked for, to hand it back to the wallet handler",
}

#: Files allowed to hold the access string as a literal at all.
KNOWN_LITERALS = {
    "wallet_capability.py": "the definition",
    "tools/registry.py": "the toolset <-> mcp_access alias table the registry resolves through",
    "services/tool_interceptor.py": "the deny-gate's name for the grant a wallet tool call must hold",
}


def _docstring_ids(tree: ast.AST) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                out.add(id(body[0].value))
    return out


def _scan():
    comparisons, literals = set(), set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = _docstring_ids(tree)
        parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == MCP_WALLET and id(node) not in docs:
                literals.add(rel)
            if isinstance(node, ast.Compare):
                sides = [node.left, *node.comparators]
                if any(isinstance(s, ast.Constant) and s.value in _WALLET_WORDS for s in sides):
                    fn = node
                    while fn in parents and not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        fn = parents[fn]
                    comparisons.add((rel, getattr(fn, "name", "<module>"), ast.unparse(node)))
    return comparisons, literals


def test_no_new_wallet_decision_exists_outside_the_predicate():
    """Fails when code starts deciding something by comparing to a wallet string.

    What it cannot see, stated: a trigger that never mentions either string — a
    gate on the persona's key, its rarity, or a brand-new card field with its own
    vocabulary. For those the each-source tests above are the only cover, and a
    new source has to be added to them by hand.
    """
    comparisons, _ = _scan()
    outside = {c for c in comparisons if c[0] != "wallet_capability.py"}
    new = outside - set(KNOWN_COMPARISONS)
    assert not new, (
        "a new comparison against a wallet string. If it decides wallet behaviour from a "
        "persona card, route it through wallet_capability; otherwise list it in "
        f"KNOWN_COMPARISONS with its reason: {sorted(new)}"
    )
    stale = set(KNOWN_COMPARISONS) - outside
    assert not stale, f"listed but no longer in the code — remove from KNOWN_COMPARISONS: {sorted(stale)}"


def test_the_access_string_is_spelled_out_only_where_listed():
    _, literals = _scan()
    assert literals == set(KNOWN_LITERALS), (
        f"'{MCP_WALLET}' as a literal outside the listed files: "
        f"{sorted(literals - set(KNOWN_LITERALS))} (or a listed file no longer holds it: "
        f"{sorted(set(KNOWN_LITERALS) - literals)})"
    )


def test_the_guard_sees_what_it_claims_to_see(tmp_path, monkeypatch):
    """Plant the old inline gate in a scratch tree and watch both scans report it."""
    planted = tmp_path / "routes"
    planted.mkdir()
    (planted / "chat.py").write_text(
        'def _chat_inner(card):\n'
        '    """mentions "solana_wallet" in a docstring, which must not count."""\n'
        '    mcp_access = card.get("mcp_access")\n'
        '    if "solana_wallet" in (mcp_access or []):\n'
        '        return "wallet flow"\n'
    )
    monkeypatch.setattr("test_wallet_capability.SRC", tmp_path)
    comparisons, literals = _scan()
    assert comparisons == {("routes/chat.py", "_chat_inner", "'solana_wallet' in (mcp_access or [])")}
    assert literals == {"routes/chat.py"}


# ---- what the surface is told ----------------------------------------------------------------


@pytest.fixture
def scratch_cards(monkeypatch):
    cards = [*WALLET_BY_ONE_SOURCE.values(), *NO_WALLET.values()]
    # The toolkit route resolves through the same resolver chat uses.
    monkeypatch.setattr("src.coordinator.persona_loader._load_all_cards_cached", lambda: cards)
    return cards


def test_the_toolkit_route_reports_wallet_capability_from_every_source(scratch_cards):
    from src.coordinator.server import app

    client = TestClient(app)  # no context manager → lifespan skipped
    for card in WALLET_BY_ONE_SOURCE.values():
        body = client.get(f"/personas/{card['key']}/toolkit").json()
        assert body["wallet_capable"] is True, card["key"]
        assert body["wallet_sources"], card["key"]
    for card in NO_WALLET.values():
        body = client.get(f"/personas/{card['key']}/toolkit").json()
        assert body["wallet_capable"] is False, card["key"]
        assert body["wallet_sources"] == []


def test_toolsets_alone_would_have_passed_the_reviewed_bypass(scratch_cards):
    """The field the surface USED to read says nothing is wrong with this card."""
    from src.coordinator.server import app

    body = TestClient(app).get("/personas/scratch_b/toolkit").json()
    assert "wallet" not in body["toolsets"] and "wallet" not in body["tools"]
    assert body["wallet_capable"] is True
