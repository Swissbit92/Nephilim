"""One resolver for persona names, used by chat and by the toolkit route.

The defect: chat took the LAST card to claim a name (key, display name or
label), while ``GET /personas/{key}/toolkit`` took the FIRST card whose key
matched. Two files with one key, or a card whose display name was another
card's key, made the toolkit route describe one card while chat ran as another.
The toolkit route is what a remote surface asks whether a persona is safe.

TestClient WITHOUT the context manager, so lifespan never runs (house convention).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.coordinator import persona_loader
from src.coordinator.persona_loader import (
    get_persona_card,
    resolve_persona_strict,
    resolve_persona_to_card,
)
from src.coordinator.server import app
from src.coordinator.wallet_capability import may_enter_wallet_flow, persona_is_wallet_capable

client = TestClient(app)  # no context manager → lifespan skipped
LOADER = "src.coordinator.persona_loader._load_all_cards_cached"
SRC = Path(__file__).resolve().parents[3] / "src" / "coordinator"

GOJO = {"key": "Gojo", "display_name": "Gojo Satoru", "mcp_access": []}
GWEN = {"key": "gwen", "display_name": "Gwen", "coordinator_label": "Gwen (Adult)",
        "mcp_access": ["brave_search"], "toolsets": ["web", "image"]}
WALLET = {"mcp_access": ["brave_search", "solana_wallet"], "toolsets": ["web", "wallet"]}


def _with(monkeypatch, *cards):
    monkeypatch.setattr(LOADER, lambda: list(cards))


# ---- a duplicated key --------------------------------------------------------------------


@pytest.mark.parametrize("second_first", [False, True])
@pytest.mark.parametrize("name", ["gwen", "GWEN", "Gwen"])
def test_a_key_declared_twice_resolves_to_neither(monkeypatch, second_first, name):
    """Whichever file sorts first. Nothing is guessed, and it is not the first card either."""
    twin = {"key": "gwen", "display_name": "Gwen Two", **WALLET}
    cards = [GOJO, twin, GWEN] if second_first else [GOJO, GWEN, twin]
    _with(monkeypatch, *cards)

    assert resolve_persona_strict(name) is None
    assert resolve_persona_to_card(name) is None, "an ambiguous name must not fall back to cards[0]"
    chat_card = get_persona_card(name)
    assert chat_card.get("key") == "Persona"                 # the generic card, not either twin
    assert not may_enter_wallet_flow(chat_card) and not persona_is_wallet_capable(chat_card)
    assert client.get(f"/personas/{name}/toolkit").status_code == 404
    # A different key is unaffected.
    assert resolve_persona_strict("Gojo") is GOJO


def test_keys_that_differ_only_in_case_are_the_same_key(monkeypatch):
    _with(monkeypatch, GWEN, {"key": "GWEN", **WALLET})
    for name in ("gwen", "GWEN"):
        assert resolve_persona_strict(name) is None
        assert client.get(f"/personas/{name}/toolkit").status_code == 404


# ---- a display name that is another card's key --------------------------------------------


@pytest.mark.parametrize("impostor_first", [False, True])
@pytest.mark.parametrize("field", ["display_name", "coordinator_label"])
def test_a_key_beats_another_cards_display_name(monkeypatch, impostor_first, field):
    """``zeta`` calls itself "gwen" and grants the wallet. The name still means gwen's card."""
    zeta = {"key": "zeta", field: "gwen", **WALLET}
    cards = [zeta, GWEN] if impostor_first else [GWEN, zeta]
    _with(monkeypatch, *cards)

    for name in ("gwen", "Gwen", "GWEN"):
        assert resolve_persona_strict(name) is GWEN
        assert resolve_persona_to_card(name) is GWEN
        assert get_persona_card(name) is GWEN
    toolkit = client.get("/personas/gwen/toolkit").json()
    assert toolkit["persona_key"] == "gwen" and toolkit["wallet_capable"] is False
    # The impostor is still reachable by its own key, and reads as what it is.
    assert resolve_persona_strict("zeta") is zeta
    assert client.get("/personas/zeta/toolkit").json()["wallet_capable"] is True


def test_a_name_two_cards_share_resolves_to_neither(monkeypatch):
    a = {"key": "alpha", "display_name": "The Muse"}
    b = {"key": "beta", "coordinator_label": "the muse", **WALLET}
    _with(monkeypatch, a, b)
    for name in ("The Muse", "the muse"):
        assert resolve_persona_strict(name) is None
        assert resolve_persona_to_card(name) is None
        assert client.get(f"/personas/{name}/toolkit").status_code == 404
    assert resolve_persona_strict("alpha") is a and resolve_persona_strict("beta") is b


def test_a_card_may_answer_to_its_own_key_in_every_field(monkeypatch):
    own = {"key": "gwen", "display_name": "Gwen", "coordinator_label": "gwen"}
    _with(monkeypatch, own)
    for name in ("gwen", "Gwen", "GWEN"):
        assert resolve_persona_strict(name) is own


# ---- one resolver --------------------------------------------------------------------------


def _all_names(cards) -> set[str]:
    names = set()
    for card in cards:
        for field in ("key", "display_name", "coordinator_label"):
            value = card.get(field)
            if isinstance(value, str) and value.strip():
                names |= {value.strip(), value.strip().lower(), value.strip().upper()}
    return names


def test_chat_and_the_toolkit_route_agree_on_every_name_of_every_shipped_card():
    cards = persona_loader._load_all_cards_cached()
    names = _all_names(cards)
    assert len(cards) >= 8 and len(names) >= 40
    for name in sorted(names):
        strict = resolve_persona_strict(name)
        chat_card = get_persona_card(name)
        if strict is None:
            continue                       # e.g. an upper-cased label nothing is indexed under
        assert chat_card["key"] == strict["key"], name
        toolkit = client.get(f"/personas/{name}/toolkit")
        if "/" in name:
            continue                       # not addressable as one path segment
        assert toolkit.status_code == 200, name
        assert toolkit.json()["persona_key"] == chat_card["key"], name


def test_the_shipped_cards_resolve_exactly_as_before():
    """The old index (last card to claim a name wins) and the new one, over the shipped cards.
    Nothing shipped collides, so nothing shipped changes."""
    cards = persona_loader._load_all_cards_cached()
    old: dict[str, dict] = {}
    for card in cards:
        for field in ("coordinator_label", "display_name", "key"):
            value = card.get(field)
            if isinstance(value, str) and value.strip():
                old[value.strip()] = card
                old[value.strip().lower()] = card
    new, refused = persona_loader._name_index()
    assert refused == {}
    assert {name: card["key"] for name, card in old.items()} == {
        name: card["key"] for name, card in new.items()}


def test_an_unknown_name_still_misses_differently_for_chat_and_for_the_toolkit(monkeypatch):
    """Unchanged, and deliberate: chat renders the default card, the toolkit route says 404."""
    _with(monkeypatch, GOJO, GWEN)
    assert resolve_persona_strict("nobody") is None
    assert resolve_persona_to_card("nobody") is GOJO
    assert client.get("/personas/nobody/toolkit").status_code == 404


def test_the_toolkit_route_has_no_lookup_of_its_own():
    tree = ast.parse((SRC / "routes" / "personas.py").read_text(encoding="utf-8"))
    find = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_find_card")
    body = [n for n in find.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    assert len(body) == 1 and isinstance(body[0], ast.Return)
    assert ast.unparse(body[0].value).startswith("resolve_persona_strict(")
    assert not [n for n in ast.walk(find) if isinstance(n, (ast.For, ast.comprehension))]
