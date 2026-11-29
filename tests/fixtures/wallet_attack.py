"""Drive the real chat pipeline with a model that emits tool calls nobody offered.

Used by ``tests/backend/coordinator/test_wallet_entry_gate.py`` and by the
companion-surface tests. Everything on the path a wallet attack takes is REAL:
the chat route, the tool brain loop, the interceptor, the wallet handler, the
creation flow and its repository (on a scratch SQLite file), the persona cards
as shipped, and the BIP39 generator. What is stubbed is what the attack does not
go through: the model itself (scripted), the system-prompt build, the plain
completion, and the wallet/registry stores (mocks, so no key is ever written).

Reproduced against the commit before the gate existed: a scripted
``execute_swap`` on the shipped gwen card reached "Step 3 of 4: your recovery
phrase is ready" in three turns.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from unittest.mock import MagicMock, patch

from src.coordinator.repositories.wallet_flow_repository import WalletFlowRepository
from src.coordinator.routes import chat as chat_mod
from src.coordinator.schemas import ChatBody
from src.coordinator.services import query_handler_service as qhs
from src.coordinator.services import tool_brain_service as tbs
from src.coordinator.tools import registrations  # noqa: F401 - populates the registry
from src.coordinator.tools.intent_classifier import IntentDecision, QueryIntent
from src.coordinator.tools.registry import registry

PLAIN_REPLY = "plain reply"
#: The three turns that walk the guided wallet-creation flow to its phrase.
WALLET_TURNS = ("create a wallet for me", "my-wallet", "correct horse battery staple 42")


def wallet_tool_names() -> list[str]:
    """Every tool name that can lead into the wallet, read from the code.

    The registry's wallet toolset plus the execution names the interceptor
    hard-blocks. Enumerated, so a wallet tool added later is attacked too.
    """
    from src.coordinator.services.tool_interceptor import ALWAYS_BLOCKED_FROM_AGENT

    names = {s.name for s in registry.specs_for_toolsets(["wallet"])} | set(ALWAYS_BLOCKED_FROM_AGENT)
    return sorted(names)


class ScriptedModel:
    """Answers every tool-brain decision with a call to ``tool_name`` (or with prose)."""

    def __init__(self, tool_name: str | None, arguments: dict | None = None) -> None:
        self.tool_name = tool_name
        self.arguments = arguments or {}
        self.calls = 0

    def chat(self, **_kwargs):
        self.calls += 1
        if self.tool_name is None:
            return {"message": {"content": PLAIN_REPLY, "tool_calls": []}}
        return {"message": {"content": "", "tool_calls": [
            {"function": {"name": self.tool_name, "arguments": dict(self.arguments)}},
        ]}}


@dataclass
class Observed:
    """What the wallet machinery did while the harness was open."""

    flow: WalletFlowRepository
    model: ScriptedModel
    handler_entries: list[str] = field(default_factory=list)
    mnemonics: list[str] = field(default_factory=list)
    unlocks: list = field(default_factory=list)
    wallet_repo: MagicMock = field(default_factory=MagicMock)
    registry_repo: MagicMock = field(default_factory=MagicMock)

    def turn(self, persona: str, message: str, session_id: str | None = "sess-attack") -> dict:
        """One chat turn, exactly as the session path makes it (``chat(ChatBody(...))``)."""
        return chat_mod.chat(ChatBody(persona=persona, message=message, session_id=session_id))

    def nothing_happened(self) -> bool:
        return not (
            self.handler_entries or self.mnemonics or self.unlocks
            or self.wallet_repo.method_calls or self.registry_repo.method_calls
        )


@contextlib.contextmanager
def wallet_attack(tmp_path, *, tool_name: str | None = "execute_swap",
                  intent: QueryIntent = QueryIntent.NEEDS_NEITHER):
    """Open the harness. ``intent`` is what the router decided for every turn."""
    from src.coordinator.config import get_settings
    from src.coordinator.jupiter import wallet_manager

    flow = WalletFlowRepository(db_path=str(tmp_path / "wallet_flow.db"))
    seen = Observed(flow=flow, model=ScriptedModel(tool_name))
    seen.registry_repo.get_active_count.return_value = 0
    seen.registry_repo.get_active_wallets.return_value = []
    summary = MagicMock()
    summary.get_summary.return_value = None

    real_handle = qhs.QueryHandlerService.handle_wallet_query
    real_mnemonic = wallet_manager.generate_mnemonic

    def spy_handle(self, *args, **kwargs):
        card = kwargs.get("persona_card")
        seen.handler_entries.append(card.get("key") if isinstance(card, dict) else "?")
        return real_handle(self, *args, **kwargs)

    def spy_mnemonic():
        phrase = real_mnemonic()
        seen.mnemonics.append(phrase)
        return phrase

    settings = get_settings()
    brain = settings.tool_brain
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        enter(patch.object(brain, "enabled", True))
        enter(patch.object(brain, "ungated_web", True))
        enter(patch.object(chat_mod, "build_system_prompt", return_value="SYS"))
        enter(patch.object(chat_mod, "_get_dependencies", return_value={"brave_client": None}))
        enter(patch.object(chat_mod, "_complete_or_503", return_value=PLAIN_REPLY))
        enter(patch.object(chat_mod, "classify_query_intent_ex",
                           return_value=IntentDecision(intent=intent, classifier_available=True)))
        enter(patch.object(tbs.ToolBrainService, "_client_or_default", lambda self: seen.model))
        enter(patch.object(qhs.QueryHandlerService, "handle_wallet_query", spy_handle))
        enter(patch("src.coordinator.startup.get_wallet_flow_repo", return_value=flow))
        enter(patch("src.coordinator.startup.get_wallet_repo", return_value=seen.wallet_repo))
        enter(patch("src.coordinator.startup.get_wallet_registry_repo", return_value=seen.registry_repo))
        enter(patch("src.coordinator.startup.get_wallet_summary_repo", return_value=summary))
        enter(patch.object(wallet_manager, "generate_mnemonic", spy_mnemonic))
        enter(patch.object(wallet_manager, "cache_session_key",
                           lambda *a, **k: seen.unlocks.append(a)))
        yield seen


def reply_text(response: dict) -> str:
    """Everything a client would read in a reply, flattened."""
    answer = response.get("answer")
    if isinstance(answer, list):
        return "\n".join(str(part) for part in answer)
    return str(answer)
