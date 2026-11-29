"""The static invariant check, tested on cards it must refuse.

The check runs under the system interpreter on every invariant run. Its first
version read ``toolsets`` when a card declared it and ignored ``mcp_access`` —
the same precedence that let a wallet persona through the surface — and
reported "hold no wallet tools" for exactly that card.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "checks" / "companion_surface_stays_narrow.py"
)


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("companion_surface_stays_narrow", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cards(tmp_path: Path, *cards: dict) -> Path:
    for card in cards:
        (tmp_path / f"{card['key']}.json").write_text(json.dumps(card))
    return tmp_path


@pytest.mark.parametrize(
    ("grants", "field"),
    [
        ({"mcp_access": ["brave_search", "solana_wallet"], "toolsets": ["web", "image"]}, "mcp_access"),
        ({"mcp_access": ["brave_search", "solana_wallet"]}, "mcp_access"),
        ({"mcp_access": ["brave_search"], "toolsets": ["web", "wallet"]}, "toolsets"),
        ({"mcp_access": ["brave_search"], "toolsets": ["solana_wallet"]}, "toolsets"),
        ({"toolsets": ["wallet"]}, "toolsets"),
    ],
)
def test_a_default_persona_wallet_capable_by_any_field_is_reported(check, tmp_path, grants, field):
    persona_dir = _cards(tmp_path, {"key": "gwen", **grants})
    problems = check.wallet_problems(["gwen"], persona_dir)
    assert any(f"wallet-capable through {field}" in p for p in problems), problems


def test_a_clean_default_persona_is_not_reported(check, tmp_path):
    persona_dir = _cards(
        tmp_path, {"key": "gwen", "mcp_access": ["brave_search"], "toolsets": ["web", "image"]}
    )
    assert check.wallet_problems(["gwen"], persona_dir) == []


def test_missing_cards_fallback_grants_and_malformed_fields_are_reported(check, tmp_path):
    persona_dir = _cards(
        tmp_path, {"key": "bare", "rarity": "legendary"}, {"key": "odd", "mcp_access": "solana_wallet"}
    )
    assert "no card" in check.wallet_problems(["absent"], persona_dir)[0]
    assert "rarity fallback" in check.wallet_problems(["bare"], persona_dir)[0]
    assert "not a list" in check.wallet_problems(["odd"], persona_dir)[0]


def test_cards_whose_fields_disagree_about_the_wallet_are_reported(check, tmp_path):
    persona_dir = _cards(
        tmp_path,
        {"key": "bypass", "mcp_access": ["solana_wallet"], "toolsets": ["web"]},
        {"key": "other_way", "mcp_access": ["brave_search"], "toolsets": ["wallet"]},
        {"key": "agree_yes", "mcp_access": ["solana_wallet"], "toolsets": ["wallet"]},
        {"key": "agree_no", "mcp_access": ["brave_search"], "toolsets": ["web"]},
        {"key": "one_field", "mcp_access": ["solana_wallet"]},
    )
    problems = check.card_disagreements(persona_dir)
    assert len(problems) == 2
    assert any("'bypass'" in p and "mcp_access but not toolsets" in p for p in problems)
    assert any("'other_way'" in p and "toolsets but not mcp_access" in p for p in problems)


def test_duplicate_keys_and_colliding_names_are_reported(check, tmp_path):
    persona_dir = _cards(
        tmp_path,
        {"key": "gwen", "display_name": "Gwen"},
        {"key": "zeta", "display_name": "gwen"},                    # a name that is another key
        {"key": "Nova", "display_name": "The Muse"},
        {"key": "orbit", "coordinator_label": "the muse"},          # two cards, one name
    )
    (tmp_path / "gwen_copy.json").write_text(json.dumps({"key": "GWEN"}))   # the key again
    problems = check.name_collisions(persona_dir)
    assert any("key 'gwen' is declared by both" in p for p in problems), problems
    assert any("display_name 'gwen' of zeta.json is the key of" in p for p in problems), problems
    assert any("'the muse' is used by both" in p for p in problems), problems
    assert len(problems) == 3


def test_a_card_answering_to_its_own_key_is_not_a_collision(check, tmp_path):
    persona_dir = _cards(tmp_path, {"key": "gwen", "display_name": "Gwen", "coordinator_label": "gwen"})
    assert check.name_collisions(persona_dir) == []


def test_the_shipped_tree_passes_every_clause(check):
    assert check.wallet_problems(check.default_personas()) == []
    assert check.card_disagreements() == []
    assert check.gate_problems() == []
    assert check.name_collisions() == []
    assert check.main() == 0
