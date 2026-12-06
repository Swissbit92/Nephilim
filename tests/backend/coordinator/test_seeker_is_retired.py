""""Seeker" is retired (owner decision, 2026-12-06): no persona is told to call him that.

It reached Eeva's live prompt from places the card edit never touched: the hardcoded
<world> block ("address the user as 'Seeker'"), the wallet block, LEAN_MEMORY, the
per-turn rank block and her cached CV summary. So this asserts on RENDERED output,
not on one source file -- a grep over the card passed while she heard it eight times.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.coordinator import prompt_builder as pb
from src.coordinator.services import chat_session_service as css

REPO = Path(pb.__file__).resolve().parents[2]
SHIPPED = sorted(p.stem for p in (REPO / "personas").glob("*.json"))


@pytest.mark.parametrize("persona", SHIPPED)
def test_no_shipped_system_prompt_says_seeker(persona):
    if hasattr(pb.build_system_prompt, "cache_clear"):
        pb.build_system_prompt.cache_clear()
    prompt = pb.build_system_prompt(persona)
    assert prompt, f"{persona} rendered an empty prompt, so this check would be vacuous"
    assert "seeker" not in prompt.lower()


def test_eeva_prompt_still_carries_world_and_wallet_blocks():
    """Not vacuous: the blocks that used to carry the word still render for her."""
    prompt = pb.build_system_prompt("nephilim_eeva")
    assert "The Realm is real to you" in prompt
    assert "USER WALLET STATE" in prompt


def test_rank_block_does_not_say_seeker():
    block = css._build_seeker_rank_context("Adept")
    assert "Adept" in block
    assert "seeker" not in block.lower()


def test_eeva_cached_summary_does_not_say_seeker():
    data = json.loads((REPO / "personas/_summaries/Nephilim_eeva.json").read_text())
    assert data["summary"]
    assert "seeker" not in data["summary"].lower()


def test_lore_wiki_does_not_say_seeker():
    """The wiki is embedded into the per-turn lore store at startup."""
    hits = [p.relative_to(REPO) for p in (REPO / "docs/lore/wiki").rglob("*.md")
            if "seeker" in p.read_text().lower()]
    assert hits == []
