# src/coordinator/routes/personas.py
"""Persona-related API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from ..schemas import SummaryBody
from ..persona_memory import (
    get_or_build_cv_summary,
    _load_all_cards_cached
)
from ..persona_loader import resolve_persona_strict
from ..startup import cleanup_orphaned_sessions
from ..wallet_capability import wallet_sources

router = APIRouter(tags=["personas"])


def _find_card(persona_key: str):
    """The card ``persona_key`` resolves to, or None.

    The SAME resolver chat uses (``persona_loader``), strict form: same key
    normalisation, same display-name and label handling, same refusal of an
    ambiguous name. The only difference from chat is a miss, which is None here
    (a 404) where chat falls back to the default card.

    It used to match on ``key`` alone and take the first hit. Chat took the last
    card to claim a name, by key OR display name, so the two could describe
    different cards for one name — and this route is what a remote surface asks
    whether a persona is safe.
    """
    return resolve_persona_strict((persona_key or "").strip())


@router.get("/personas/{persona_key}/toolkit")
def persona_toolkit(persona_key: str):
    """Registry-driven toolkit summary for a persona (ADR-009 W3).

    Lists the toolsets and tools this persona is granted, with one-line
    descriptions + the nsfw flag. Backs the Telegram `/tools` command and any
    UI toolkit view. Generic — works for any persona, not just E.E.V.A.
    """
    card = _find_card(persona_key)
    if card is None:
        raise HTTPException(status_code=404, detail=f"Unknown persona '{persona_key}'")
    # Lazy import: ensure registry is populated (registrations side-effect).
    from ..tools.registry import registry
    from ..tools import registrations  # noqa: F401

    desc = registry.describe_for_persona(card)
    desc["display_name"] = card.get("display_name") or card.get("key")
    # Not the same question as `toolsets` above. The registry lets an explicit
    # `toolsets` list override `mcp_access`, while the chat route opens the
    # wallet flow on `mcp_access` alone — so a card can hold "no wallet tools"
    # and still run the wallet flow. This is the union, and it is what a caller
    # deciding whether the persona is SAFE to expose must read.
    sources = wallet_sources(card)
    desc["wallet_capable"] = bool(sources)
    desc["wallet_sources"] = sources
    return JSONResponse(content=desc)

_last_persona_keys: set = set()


@router.get("/personas")
def list_personas():
    """Return list of available personas with metadata."""
    try:
        cards = _load_all_cards_cached()
        global _last_persona_keys
        current_keys = {c.get("key") for c in cards if c.get("key")}
        if current_keys != _last_persona_keys:
            _last_persona_keys = current_keys
            cleanup_orphaned_sessions()
        personas = []
        for card in cards:
            # Roster filter (2026-07-05): personas with `active: false` are HIDDEN
            # from the UI/summoning roster but intentionally still loaded by
            # _load_all_cards_cached() — so they remain resolvable by key (direct
            # chat, the full-persona eval gate) and, critically, are NOT treated
            # as orphaned by cleanup_orphaned_sessions (which keys off all cards).
            if card.get("active", True) is False:
                continue
            persona = {
                "key": card.get("key"),
                "display_name": card.get("display_name") or card.get("key"),
                "style": card.get("style", ""),
                "rarity": card.get("rarity", "common"),
                "celestial_order": card.get("celestial_order", card.get("rarity", "common")),
                "mcp_access": card.get("mcp_access", []),
                "coordinator_label": card.get("coordinator_label"),
                "image": card.get("image"),
                "avatar": card.get("avatar"),
                "bg": card.get("bg"),
                "voice": card.get("voice"),
            }
            # Include slim nephilim_lore (relationships + realm_domain only)
            nephilim_lore = card.get("nephilim_lore")
            if nephilim_lore:
                persona["nephilim_lore"] = {
                    "relationships": nephilim_lore.get("relationships", {}),
                    "realm_domain": nephilim_lore.get("realm_domain"),
                }
            personas.append(persona)
        return JSONResponse(content=personas)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list personas: {e}")


@router.post("/persona/summary")
def summary(body: SummaryBody):
    """
    Returns the cached or freshly built CV-style summary for a persona.
    { key, hash, updated, summary }
    """
    try:
        data = get_or_build_cv_summary(body.persona)
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Summary error: {e}")
