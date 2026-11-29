"""Minimal persona cards for tests that need a CAPABILITY CLASS, not a persona.

The shipped cards used to double as examples of "a persona with only Brave",
"a persona with an empty `mcp_access`" and so on. When a shipped card is
deleted, every test that leaned on it as a class silently loses the class (or
fails), so the classes live HERE, as cards that exist only to be one of them
and that no product decision can delete.

The classes (each is a card under ``tests/fixtures/personas/``):

====================================  ===============================================
``fixture_brave_epic`` / ``_rare``    ``mcp_access: [brave_search]`` and nothing else
``fixture_no_grants_common`` / ``_rare``  ``mcp_access: []`` (explicitly nothing, so no
                                      rarity fallback applies even at ``rare``)
``fixture_rarity_fallback_rare``      neither ``mcp_access`` nor ``toolsets`` -- falls
                                      to the legacy rarity rule, which grants web search
``nephilim_fixture``                  a ``nephilim_``-prefixed key (progression
                                      participant) with several accepted spellings
====================================  ===============================================

None of them is nsfw, none has a wallet, none carries lore.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "personas"
SHIPPED_DIR = Path(__file__).parents[1] / "personas"


def fixture_card(name: str) -> dict:
    """Load one fixture card by file stem."""
    return json.loads((FIXTURE_DIR / f"{name}.json").read_text())


def stage_persona_dir(
    dest: Path, *, shipped: tuple[str, ...] = (), fixtures: tuple[str, ...] = ()
) -> Path:
    """Copy chosen shipped cards and fixture cards into ``dest`` and return it.

    Point the loader at it with ``monkeypatch.setattr(persona_loader, "_iter_persona_files", ...)``
    or via the ``staged_personas`` fixture in the test module.
    """
    dest.mkdir(parents=True, exist_ok=True)
    for stem in shipped:
        shutil.copy(SHIPPED_DIR / f"{stem}.json", dest / f"{stem}.json")
    for stem in fixtures:
        shutil.copy(FIXTURE_DIR / f"{stem}.json", dest / f"{stem}.json")
    return dest


def point_loader_at(monkeypatch, directory: Path) -> None:
    """Make the persona loader read ONLY ``directory`` for this test."""
    import os

    from src.coordinator import persona_loader

    def _files() -> list[str]:
        return sorted(
            (os.path.join(directory, f) for f in os.listdir(directory) if f.endswith(".json")),
            key=lambda s: os.path.basename(s).lower(),
        )

    monkeypatch.setattr(persona_loader, "_iter_persona_files", _files)
