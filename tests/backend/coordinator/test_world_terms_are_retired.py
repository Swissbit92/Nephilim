"""World and family terms are retired (owner decisions, 2026-12-06 and 2026-12-07).

The deleted personas (aegis, aurora, cipher, nyx, solace, gojo), the "six distinct
Nephilim" count, and the invented-setting words Confluence, Realm and Void must not
reach a model. They came from four places: the hardcoded <world> block, Eeva's card,
her cached CV summary, and the lore wiki, which is embedded into the per-turn
<dynamic_lore> store at startup and matched by alias (Kenoma's alias "The Void"
fired on any message containing those words). So this asserts on RENDERED output and
on the retrieval corpus, not on one source file.

Word boundaries are deliberate: "avoid" contains "void".
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.coordinator import prompt_builder as pb

REPO = Path(pb.__file__).resolve().parents[2]
SHIPPED = sorted(p.stem for p in (REPO / "personas").glob("*.json"))
RETIRED = re.compile(
    r"\b(aegis|aurora|cipher|nyx|solace|gojo|confluence|realms?|voids?|six distinct"
    # Second pass (owner, 2026-12-07): the rest of the invented setting.
    # "the fall" is matched as the phrase only: "fall" alone is ordinary English.
    # "the Fall" is case-SENSITIVE: "the fall in price" is ordinary market English.
    r"|material plane|(?-i:the Fall)|celestial lattice|lattice|choirs?|shattering|kenoma"
    r"|sybil|nexus|luminants?|lumina|ironclad"
    # House names in prose ("House of the Crown") and as wiki ids ("house-crown").
    r"|house[ -](?:of )?(?:the )?(?:lumina|ironclad|sanctuary|prism|archive|horizon"
    r"|crown|bastion|key|veil|ember))\b",
    re.IGNORECASE,
)


def _hits(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in RETIRED.finditer(text)})


def test_pattern_respects_word_boundaries():
    """Not vacuous, and no false positive on the words that contain a term."""
    assert _hits("the Realm, the Void, Solace") == ["realm", "solace", "void"]
    assert _hits("avoid devoid voided realmless") == []
    assert _hits("Before the Fall, the Sybil Choir and House of the Crown") == [
        "choir", "house of the crown", "sybil", "the fall"]
    # Ordinary English stays legal: "fall", "a house", "the crown of her head".
    assert _hits("prices fall; we house it; the crown of her head") == []
    assert _hits("the fall in price since the fall of 2024") == []
    assert _hits("patron of house-crown; House Lumina; Ironclad") == [
        "house lumina", "house-crown", "ironclad"]


@pytest.mark.parametrize("persona", SHIPPED)
def test_no_shipped_system_prompt_carries_a_retired_term(persona):
    if hasattr(pb.build_system_prompt, "cache_clear"):
        pb.build_system_prompt.cache_clear()
    prompt = pb.build_system_prompt(persona)
    assert prompt, f"{persona} rendered an empty prompt, so this check would be vacuous"
    assert _hits(prompt) == []


def test_eeva_world_block_is_the_neutral_line():
    prompt = pb.build_system_prompt("nephilim_eeva")
    assert "You are a Nephilim who chose to walk beside humanity." in prompt


@pytest.mark.parametrize("persona", SHIPPED)
def test_no_card_field_carries_a_retired_term(persona):
    """Every string on the card, including fields that do not render today
    (lore[], unlockable_lore, example_phrases): a flag flip must not bring one back."""
    card = json.loads((REPO / "personas" / f"{persona}.json").read_text())
    found = []

    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
        elif isinstance(o, str) and _hits(o):
            found.append((path, _hits(o)))

    walk(card)
    assert found == []


def test_no_cached_summary_carries_a_retired_term():
    found = {p.name: _hits(json.loads(p.read_text()).get("summary", ""))
             for p in (REPO / "personas/_summaries").glob("*.json")}
    assert {k: v for k, v in found.items() if v} == {}


def test_lore_wiki_carries_no_retired_term():
    """The wiki is the per-turn retrieval corpus, body AND aliases."""
    hits = {str(p.relative_to(REPO)): _hits(p.read_text())
            for p in (REPO / "docs/lore/wiki").rglob("*.md")}
    assert {k: v for k, v in hits.items() if v} == {}


def test_dynamic_lore_header_is_not_world_framed():
    import ast
    src = (REPO / "src/coordinator/services/chat_session_service.py").read_text()
    literals = [n.value for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert any("Relevant fragments of your story" in s for s in literals)
    assert not any("fragments of the realm" in s.lower() for s in literals)


def test_rank_ceremonies_carry_no_retired_term():
    """Shown in the rank-up overlay; Eeva is the speaker, so they are her words."""
    from src.coordinator.services import chat_session_service as css
    assert css.RANK_CEREMONIES, "no ceremonies, so this check would be vacuous"
    found = {k: _hits(v["monologue"] + " " + v["title"]) for k, v in css.RANK_CEREMONIES.items()}
    assert {k: v for k, v in found.items() if v} == {}
