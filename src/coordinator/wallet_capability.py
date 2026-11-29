# src/coordinator/wallet_capability.py
"""One answer to "can this persona do anything with the wallet?".

Two questions were being asked with two different readings of the card, and
they could disagree:

* the chat route opens the wallet flow, injects wallet state and routes wallet
  intent on ``"solana_wallet" in mcp_access``;
* the tool registry grants the wallet TOOLSET from ``toolsets`` when the card
  declares it, and only otherwise from ``mcp_access``.

A card with ``solana_wallet`` in ``mcp_access`` and a ``toolsets`` list that
omits ``wallet`` therefore held "no wallet tools" by the registry and still ran
the guided wallet-creation flow in chat, which returns a recovery phrase. The
companion surface asked the registry, so it let that persona through.

``mcp_grants_wallet`` is the chat route's own test, moved here so the route, the
intent classifier and the prompt builder call it instead of repeating it.
``persona_is_wallet_capable`` is the union of every source: it is what anything
deciding whether a persona is SAFE must ask. It calls ``mcp_grants_wallet``, so
the two cannot drift on that source.

A leaf module with no coordinator imports at module level, on purpose:
``prompt_builder`` imports it and must not pull in the tools package.

``tests/backend/coordinator/test_wallet_capability.py`` fails when any other
code in ``src/coordinator`` compares something to a wallet string without being
listed there with its reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

#: The persona-card ``mcp_access`` string that turns wallet behaviour on in chat.
MCP_WALLET = "solana_wallet"
#: The registry's name for the toolset whose tools move money.
WALLET_TOOLSET = "wallet"

_WALLET_NAMES = frozenset({MCP_WALLET, WALLET_TOOLSET})


def mcp_grants_wallet(mcp_access: Iterable[str] | None) -> bool:
    """The chat route's gate: wallet flow, wallet state and wallet intent.

    Byte-for-byte the test those call sites used to spell out inline.
    """
    return MCP_WALLET in (mcp_access or [])


def wallet_sources(card: Mapping[str, Any] | None) -> list[str]:
    """Every source on ``card`` that enables some wallet behaviour, by name.

    Empty means none does. A source that cannot be read counts as granting:
    this answers a safety question, and "could not tell" is not "no".
    """
    if not isinstance(card, Mapping):
        return ["unreadable card"]
    sources: list[str] = []

    mcp_access = card.get("mcp_access")
    try:
        if mcp_grants_wallet(mcp_access):
            sources.append("mcp_access")
    except TypeError:
        sources.append("mcp_access (unreadable)")

    # The raw field, whatever the registry would make of it.
    toolsets = card.get("toolsets")
    if toolsets is not None:
        try:
            if _WALLET_NAMES & set(toolsets):
                sources.append("toolsets")
        except TypeError:
            sources.append("toolsets (unreadable)")

    # And the registry's own resolution, which is what decides the tools a
    # persona is offered (explicit toolsets, the mcp_access aliases, the rarity
    # fallback). Asked separately so a future grant path inside the registry is
    # seen here without this module learning about it.
    try:
        from .tools import registrations  # noqa: F401 - populates the registry
        from .tools.registry import registry

        if WALLET_TOOLSET in registry.toolsets_for_persona(dict(card)):
            sources.append("registry")
    except Exception:  # noqa: BLE001 - an unanswerable registry is not a "no"
        sources.append("registry (unreadable)")

    return sources


def persona_is_wallet_capable(card: Mapping[str, Any] | None) -> bool:
    """True when ANY source enables wallet behaviour for this persona."""
    return bool(wallet_sources(card))
