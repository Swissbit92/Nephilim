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

**Two questions, opposite defaults.** "Is this persona SAFE to expose?" is
``persona_is_wallet_capable``: a card that cannot be read counts as capable,
because "could not tell" is not "no". "May this persona ENTER the wallet flow?"
is ``may_enter_wallet_flow``: a card that cannot be read may not, for the same
reason turned around. Using one function for both would make one of them fail
open.

**The gate belongs inside the thing it guards.** The wallet handler had three
callers; two were gated and the third (the tool brain handing over a call the
model made) was not, so a model reply naming ``execute_swap`` walked any persona
into the wallet-creation flow. Every entry into the handler and into the flow's
state machine now asks ``may_enter_wallet_flow`` itself, whoever called it.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import Any

logger = logging.getLogger(__name__)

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


def may_enter_wallet_flow(card: Mapping[str, Any] | None) -> bool:
    """True when this persona may reach the wallet handler or any wallet-flow state.

    The chat route's gate applied to the persona's own card, failing CLOSED: no
    card, an unreadable card or an unreadable ``mcp_access`` all mean no.
    """
    if not isinstance(card, Mapping):
        return False
    try:
        return mcp_grants_wallet(card.get("mcp_access"))
    except TypeError:
        return False


# ---- a recovery phrase must not leave through a persona that has no wallet ----

#: A recovery phrase is 12 or 24 BIP39 words. Twelve in a row is the floor.
_PHRASE_WORDS = 12
_WORD_RE = re.compile(r"[A-Za-z]+")
REDACTED_PHRASE = "[recovery phrase removed]"


@lru_cache(maxsize=1)
def _bip39_words() -> frozenset[str]:
    try:
        from mnemonic import Mnemonic

        return frozenset(Mnemonic("english").wordlist)
    except Exception:  # noqa: BLE001 - without the list nothing can be detected
        logger.error("[Wallet] BIP39 word list unavailable; recovery-phrase redaction is OFF")
        return frozenset()


def redact_recovery_phrases(text: str) -> tuple[str, int]:
    """``text`` with every run of 12 or more BIP39 words replaced, and how many runs.

    Ordinary prose does not trip it: the common words that hold a sentence
    together ("the", "and", "you", "is", "to", "of") are not in the BIP39 list,
    so a run of twelve list words in a row is, in practice, a phrase.
    """
    words = _bip39_words()
    if not words or not isinstance(text, str):
        return text, 0
    matches = list(_WORD_RE.finditer(text))
    spans: list[tuple[int, int]] = []
    start = 0
    while start < len(matches):
        end = start
        while end < len(matches) and matches[end].group(0).lower() in words:
            # Words of one phrase are separated by spaces, newlines, digits and
            # punctuation ("1. abandon 2. ability"), never by other words.
            if end > start and _WORD_RE.search(text[matches[end - 1].end():matches[end].start()]):
                break
            end += 1
        if end - start >= _PHRASE_WORDS:
            spans.append((matches[start].start(), matches[end - 1].end()))
            start = end
        else:
            start += 1
    for begin, finish in reversed(spans):
        text = text[:begin] + REDACTED_PHRASE + text[finish:]
    return text, len(spans)


def redact_recovery_phrases_in(value: Any) -> tuple[Any, int]:
    """The same, through a response: every string in nested dicts and lists."""
    if isinstance(value, str):
        return redact_recovery_phrases(value)
    if isinstance(value, dict):
        total = 0
        out = {}
        for key, item in value.items():
            out[key], count = redact_recovery_phrases_in(item)
            total += count
        return out, total
    if isinstance(value, list):
        total = 0
        items = []
        for item in value:
            cleaned, count = redact_recovery_phrases_in(item)
            items.append(cleaned)
            total += count
        return items, total
    return value, 0
