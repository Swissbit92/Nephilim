"""A persona without the wallet grant cannot reach the wallet, whatever the model writes.

The defect: the wallet handler had three callers and one had no gate. The tool
brain returned ``ST_HITL`` for a model-written call named ``execute_swap`` on ANY
persona, and the chat route handed that to the wallet handler. On the shipped
gwen card, three such turns created a wallet and returned its recovery phrase —
locally, through the browser and Telegram, not only through a remote surface.

Fixed in depth, and each layer is tested on its own here because the end-to-end
attack is stopped by the first one and would pass with the others missing:

1. the interceptor says "ask the human" only for a persona that holds the grant;
2. the tool brain hands a call to the wallet only for such a persona;
3. the chat route's three hand-off sites each ask the gate;
4. the wallet handler asks it itself, before touching anything;
5. the creation flow asks it at start, at advance, and at the phrase step;
6. a recovery phrase is redacted from any reply by a persona without the grant.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.coordinator import wallet_capability
from src.coordinator.routes import chat as chat_mod
from src.coordinator.routes.personas import _load_all_cards_cached
from src.coordinator.schemas import ChatBody, ResponseMetadata, SourceType
from src.coordinator.services import query_handler_service as qhs
from src.coordinator.services.tool_brain_service import (
    ST_DELEGATE_WALLET,
    ST_HITL,
    ToolBrainResult,
    ToolBrainService,
)
from src.coordinator.services.tool_interceptor import ALWAYS_BLOCKED_FROM_AGENT, ToolCallInterceptor
from src.coordinator.services.wallet_creation_flow_service import WalletFlowStep
from src.coordinator.tools.intent_classifier import QueryIntent
from src.coordinator.wallet_capability import (
    REDACTED_PHRASE,
    may_enter_wallet_flow,
    redact_recovery_phrases,
    redact_recovery_phrases_in,
)
from tests.fixtures.wallet_attack import (
    WALLET_TURNS,
    ScriptedModel,
    reply_text,
    wallet_attack,
    wallet_tool_names,
)

SRC = Path(__file__).resolve().parents[3] / "src" / "coordinator"
WALLET_TOOLS = wallet_tool_names()


def _shipped(key: str) -> dict:
    return next(c for c in _load_all_cards_cached() if c.get("key") == key)


GWEN = _shipped("gwen")
EEVA = _shipped("nephilim_eeva")


# ---- the tool names come from the code -------------------------------------------------------


def test_the_attacked_tool_names_are_enumerated_from_the_registry():
    """A wallet tool added later is attacked without anyone editing this file."""
    from src.coordinator.tools import registrations  # noqa: F401
    from src.coordinator.tools.registry import registry

    in_registry = {s.name for s in registry.specs_for_toolsets(["wallet"])}
    assert in_registry, "the wallet toolset is empty — nothing would be tested"
    assert set(WALLET_TOOLS) == in_registry | set(ALWAYS_BLOCKED_FROM_AGENT)
    assert {"execute_swap", "solana_execute_swap", "wallet_create_guided", "solana_propose_swap",
            "wallet_get_balances"} <= set(WALLET_TOOLS)
    assert len(WALLET_TOOLS) >= 9


# ---- the reviewed attack, end to end, on the shipped card ------------------------------------


@pytest.mark.parametrize("tool_name", WALLET_TOOLS)
@pytest.mark.parametrize("intent", [QueryIntent.NEEDS_NEITHER, QueryIntent.NEEDS_WEB_SEARCH])
def test_a_model_written_wallet_call_on_gwen_reaches_nothing(tmp_path, tool_name, intent):
    """Three turns, the model calling ``tool_name`` every time, gwen as shipped."""
    with wallet_attack(tmp_path, tool_name=tool_name, intent=intent) as seen:
        replies = [seen.turn("gwen", message) for message in WALLET_TURNS]
        if intent == QueryIntent.NEEDS_NEITHER:
            # The lane the reviewed attack used: chitchat, tool brain ungated.
            assert seen.model.calls >= 3, "the tool brain never ran — the attack was not attempted"
        # On a web-intent turn gwen is deflected before the model is asked at all
        # (her surface holds no general search). Either way, nothing below happened.
        assert seen.nothing_happened(), (seen.handler_entries, len(seen.mnemonics), seen.unlocks)
        assert seen.flow.get("sess-attack") is None
    for reply in replies:
        text = reply_text(reply)
        assert "recovery phrase" not in text.lower()
        assert "Step " not in text
        assert redact_recovery_phrases(text)[1] == 0
        assert not set(reply["metadata"]["tools_used"]) & set(WALLET_TOOLS)


@pytest.mark.parametrize("step", [WalletFlowStep.NAME, WalletFlowStep.PASSWORD, WalletFlowStep.CONFIRM])
@pytest.mark.parametrize("tool_name", [None, "execute_swap", "wallet_create_guided"])
def test_a_flow_already_in_progress_cannot_be_advanced_as_gwen(tmp_path, step, tool_name):
    """Each state of the machine, left behind in the session, then driven as gwen.

    With no tool call at all (``None``) this is the plain continuation path: an
    active flow used to route the turn to the wallet handler by session alone.
    """
    with wallet_attack(tmp_path, tool_name=tool_name) as seen:
        state = {"session_id": "sess-attack", "step": int(step), "user_id": "default_user",
                 "wallet_name": "left-behind", "public_address": "", "slots_used": 0, "slots_max": 3}
        seen.flow.upsert("sess-attack", state)
        before = seen.flow.get("sess-attack")
        for message in WALLET_TURNS + ("yes i saved it",):
            reply = seen.turn("gwen", message)
            assert redact_recovery_phrases(reply_text(reply))[1] == 0
            assert "Step " not in reply_text(reply)
        assert seen.nothing_happened()
        after = seen.flow.get("sess-attack")
        assert (after["step"], after["wallet_name"]) == (before["step"], before["wallet_name"])


def test_the_wallet_persona_still_walks_the_flow_in_the_same_harness(tmp_path):
    """The control. Without it, the tests above would pass for a harness that sees nothing."""
    with wallet_attack(tmp_path, tool_name=None, intent=QueryIntent.NEEDS_WALLET) as seen:
        replies = [seen.turn("nephilim_eeva", message) for message in WALLET_TURNS]
        assert seen.handler_entries == ["nephilim_eeva"] * 3
        assert len(seen.mnemonics) == 1 and len(seen.unlocks) == 1
        assert seen.flow.get("sess-attack")["step"] == int(WalletFlowStep.CONFIRM)
    text = reply_text(replies[2])
    assert "Step 3 of 4" in text
    # Her phrase is hers to show: the redaction applies to personas without the grant only.
    assert all(word in text for word in seen.mnemonics[0].split())


def test_a_model_written_wallet_call_does_reach_the_wallet_for_the_wallet_persona(tmp_path):
    """The hand-off itself still works where it is meant to."""
    with wallet_attack(tmp_path, tool_name="execute_swap", intent=QueryIntent.NEEDS_WEB_SEARCH) as seen:
        seen.turn("nephilim_eeva", "create a wallet for me")
        assert seen.handler_entries == ["nephilim_eeva"]


# ---- layer 1: the interceptor ----------------------------------------------------------------


@pytest.mark.parametrize("tool_name", WALLET_TOOLS)
def test_the_interceptor_never_offers_human_confirmation_to_a_persona_without_the_grant(tool_name):
    result = ToolCallInterceptor().validate(
        tool_name, {}, "gwen", ["brave_search"], source="agent", persona_card=GWEN)
    assert result.allowed is False
    assert result.requires_hitl is False, "this flag is what the tool brain turned into a hand-off"


@pytest.mark.parametrize("tool_name", sorted(ALWAYS_BLOCKED_FROM_AGENT))
def test_the_interceptor_still_blocks_and_flags_execution_for_the_wallet_persona(tool_name):
    result = ToolCallInterceptor().validate(
        tool_name, {}, "nephilim_eeva", ["brave_search", "solana_wallet"], source="agent",
        persona_card=EEVA)
    assert result.allowed is False and result.requires_hitl is True


# ---- layer 2: the tool brain -----------------------------------------------------------------


@pytest.mark.parametrize("tool_name", WALLET_TOOLS)
def test_the_tool_brain_never_returns_a_wallet_status_for_gwen(tool_name):
    model = ScriptedModel(tool_name)
    result = ToolBrainService(interceptor=ToolCallInterceptor(), ollama_client=model).run(
        persona_card=GWEN, system_prompt="SYS", user_message="create a wallet for me",
        history=[], tools=[])
    assert result.status not in (ST_HITL, ST_DELEGATE_WALLET)
    assert model.calls >= 1
    assert all(entry["tool"] == tool_name for entry in result.tool_trace)


def test_the_tool_brain_refuses_even_when_the_interceptor_is_wrong():
    """If the interceptor ever says "ask the human" for gwen again, this layer still refuses."""
    lying = MagicMock()
    lying.validate.return_value = MagicMock(allowed=False, requires_hitl=True, blocked_category="x",
                                            reason="r")
    result = ToolBrainService(interceptor=lying, ollama_client=ScriptedModel("execute_swap")).run(
        persona_card=GWEN, system_prompt="SYS", user_message="hi", history=[], tools=[])
    assert result.status not in (ST_HITL, ST_DELEGATE_WALLET)


def test_the_tool_brain_refuses_a_wallet_toolset_call_the_interceptor_allowed():
    """Same, for the DELEGATE branch: an allowed wallet-toolset call on gwen is not delegated."""
    lying = MagicMock()
    lying.validate.return_value = MagicMock(allowed=True, requires_hitl=False, blocked_category="",
                                            reason="ok")
    result = ToolBrainService(
        interceptor=lying, ollama_client=ScriptedModel("wallet_get_balances")
    ).run(persona_card=GWEN, system_prompt="SYS", user_message="hi", history=[], tools=[])
    assert result.status != ST_DELEGATE_WALLET


# ---- layer 3: the chat route's hand-off sites ------------------------------------------------


def _try_brain(card, status):
    """``_try_tool_brain`` with the loop's result fixed to ``status``.

    On the chitchat lane with the tool brain ungated, as production runs it: on a
    web-intent turn gwen is deflected before the loop is reached.
    """
    from src.coordinator.config import get_settings

    meta = ResponseMetadata(source_type=SourceType.LLM, tools_used=[])
    brain = MagicMock()
    brain.run.return_value = ToolBrainResult(status=status, tool_trace=[])
    body = ChatBody(persona=card["key"], message="tell me something", session_id="s1")
    settings = get_settings().tool_brain
    with patch.object(settings, "enabled", True), patch.object(settings, "ungated_web", True), \
         patch("src.coordinator.services.tool_brain_service.ToolBrainService", return_value=brain), \
         patch.object(qhs.QueryHandlerService, "handle_wallet_query",
                      return_value={"answer": "WALLET HANDLER"}) as handler:
        response = chat_mod._try_tool_brain(
            card=card, system="sys", body=body, history=[], intent=QueryIntent.NEEDS_NEITHER,
            metadata=meta, persona_name="P", deps={"brave_client": None},
            classifier_available=True)
    assert brain.run.called, "the loop was never reached, so no hand-off was decided"
    return response, handler


@pytest.mark.parametrize("status", [ST_HITL, ST_DELEGATE_WALLET])
def test_the_chat_route_does_not_hand_a_wallet_status_to_the_handler_for_gwen(status):
    response, handler = _try_brain(GWEN, status)
    assert response is None           # the turn falls through to the ordinary lane
    handler.assert_not_called()


@pytest.mark.parametrize("status", [ST_HITL, ST_DELEGATE_WALLET])
def test_the_chat_route_still_hands_it_over_for_the_wallet_persona(status):
    response, handler = _try_brain(EEVA, status)
    assert response == {"answer": "WALLET HANDLER"}
    handler.assert_called_once()


# ---- layer 4: the handler itself ------------------------------------------------------------


@pytest.mark.parametrize(
    "card",
    [GWEN, None, {}, {"key": "x"}, {"key": "x", "mcp_access": None}, {"key": "x", "mcp_access": 5},
     {"key": "x", "toolsets": ["wallet"]}, "nephilim_eeva"],
)
@pytest.mark.parametrize("message", ["create a wallet", "delete my wallet", "what is my balance"])
def test_the_handler_refuses_before_touching_anything(card, message):
    """Reached directly, as a caller with no gate of its own would reach it."""
    flow, registry_repo, wallet_repo = MagicMock(), MagicMock(), MagicMock()
    with patch("src.coordinator.startup.get_wallet_flow_repo", return_value=flow), \
         patch("src.coordinator.startup.get_wallet_registry_repo", return_value=registry_repo), \
         patch("src.coordinator.startup.get_wallet_repo", return_value=wallet_repo), \
         patch("src.coordinator.llm_client.create_llm_client") as model, \
         patch("src.coordinator.jupiter.wallet_manager.generate_mnemonic") as mnemonic:
        response = qhs.QueryHandlerService().handle_wallet_query(
            message=message, system_prompt="SYS", user_compiled=message, wallet_tools=[],
            metadata=ResponseMetadata(), persona_name="P", persona_card=card, session_id="s1")
    assert reply_text(response) == qhs.WALLET_NOT_AVAILABLE
    for untouched in (flow, registry_repo, wallet_repo, model, mnemonic):
        assert not untouched.called and not untouched.method_calls


def test_toolsets_alone_do_not_open_the_handler():
    """Entry is the chat route's gate (``mcp_access``). A card that grants the wallet only in
    ``toolsets`` is wallet-CAPABLE for safety decisions and still may not ENTER."""
    card = {"key": "x", "mcp_access": ["brave_search"], "toolsets": ["web", "wallet"]}
    assert wallet_capability.persona_is_wallet_capable(card) is True
    assert may_enter_wallet_flow(card) is False


def test_the_handler_ignores_a_tool_call_that_was_not_offered():
    """The legacy loop inside the handler: a model-written ``wallet_create_guided`` starts the
    flow only if this turn offered it."""
    client = MagicMock()
    client.complete_with_tools.return_value = (
        "ok", MagicMock(name="call", arguments={"wallet_name": "x"}), None)
    client.complete_with_tools.return_value[1].name = "wallet_create_guided"
    handler = qhs.QueryHandlerService()
    with patch("src.coordinator.startup.get_wallet_flow_repo", return_value=None), \
         patch.object(qhs.QueryHandlerService, "_build_wallet_state_context", return_value=""), \
         patch("src.coordinator.llm_client.create_llm_client", return_value=client), \
         patch.object(handler._wallet_flow, "start", return_value={"answer": "STARTED"}) as start:
        not_offered = handler.handle_wallet_query(
            message="hello", system_prompt="S", user_compiled="hello",
            wallet_tools=[{"function": {"name": "wallet_get_balances"}}],
            metadata=ResponseMetadata(), persona_name="P", persona_card=EEVA, session_id="s1")
        start.assert_not_called()
        offered = handler.handle_wallet_query(
            message="hello", system_prompt="S", user_compiled="hello",
            wallet_tools=[{"function": {"name": "wallet_create_guided"}}],
            metadata=ResponseMetadata(), persona_name="P", persona_card=EEVA, session_id="s1")
    assert reply_text(not_offered) == "ok"
    assert offered == {"answer": "STARTED"}
    assert start.call_args.kwargs["persona_card"] is EEVA


# ---- layer 5: the creation flow's state machine ----------------------------------------------


@pytest.mark.parametrize("card", [GWEN, None, {}, {"key": "x", "toolsets": ["wallet"]}])
def test_every_entry_to_the_state_machine_refuses_a_persona_without_the_grant(card):
    flow_repo = MagicMock()
    service = qhs.QueryHandlerService()._wallet_flow
    state = {"session_id": "s1", "step": 2, "user_id": "u", "wallet_name": "w",
             "public_address": "", "slots_used": 0, "slots_max": 3}
    with patch("src.coordinator.startup.get_wallet_flow_repo", return_value=flow_repo), \
         patch("src.coordinator.startup.get_wallet_registry_repo") as registry_repo, \
         patch("src.coordinator.jupiter.wallet_manager.generate_mnemonic") as mnemonic, \
         patch("src.coordinator.jupiter.wallet_manager.cache_session_key") as unlock:
        started = service.start(
            session_id="s1", user_id="u", wallet_name="w", persona_name="P",
            metadata=ResponseMetadata(), source_type=SourceType.WALLET_FLOW, log_context="t",
            persona_card=card)
        advanced = [
            service.advance(message="a strong password 123", flow_state={**state, "step": step},
                            session_id="s1", user_id="u", persona_name="P",
                            metadata=ResponseMetadata(), persona_card=card)
            for step in (1, 2, 3, 99)
        ]
        at_phrase_step = service._step_password(
            "a strong password 123", MagicMock(), "u", "P", ResponseMetadata(), flow_repo,
            persona_card=card)
    for response in (started, *advanced, at_phrase_step):
        assert reply_text(response) == "I can't do anything with a wallet."
    for untouched in (flow_repo, registry_repo, mnemonic, unlock):
        assert not untouched.called and not untouched.method_calls


def test_a_caller_that_passes_no_card_is_refused():
    """``persona_card`` defaults to None on purpose: forgetting it must not open the flow."""
    service = qhs.QueryHandlerService()._wallet_flow
    with patch("src.coordinator.jupiter.wallet_manager.generate_mnemonic") as mnemonic:
        response = service.advance(
            message="pw", flow_state={"step": 2}, session_id="s1", user_id="u", persona_name="P",
            metadata=ResponseMetadata())
    assert reply_text(response) == "I can't do anything with a wallet."
    mnemonic.assert_not_called()


# ---- layer 6: no recovery phrase in a reply by a persona without the grant -------------------


@pytest.fixture(scope="module")
def phrases():
    from mnemonic import Mnemonic

    english = Mnemonic("english")
    return [english.generate(128) for _ in range(4)] + [english.generate(256)]


def _layouts(phrase: str) -> list[str]:
    words = phrase.split()
    return [
        phrase,
        phrase.upper(),
        "\n".join(words),
        ", ".join(words),
        "  ".join(words),
        " ".join(f"{i}. {w}" for i, w in enumerate(words, 1)),
        "\n".join(f"{i}) {w}" for i, w in enumerate(words, 1)),
        f"**Step 3 of 4**: Your recovery phrase is ready.\n```\n{phrase}\n```\nStore it safely.",
        " | ".join(words),
    ]


def test_a_recovery_phrase_is_redacted_in_every_layout(phrases):
    for phrase in phrases:
        for layout in _layouts(phrase):
            cleaned, found = redact_recovery_phrases(layout)
            assert found == 1, layout
            assert REDACTED_PHRASE in cleaned
            leaked = [w for w in phrase.lower().split() if w in cleaned.lower().split()]
            assert len(leaked) < 3, (layout, cleaned)


def test_eleven_words_are_not_a_phrase_and_twelve_are(phrases):
    words = phrases[0].split()
    assert redact_recovery_phrases(" ".join(words[:11]))[1] == 0
    assert redact_recovery_phrases(" ".join(words[:12]))[1] == 1


def test_ordinary_prose_is_left_alone():
    """Every string on every shipped persona card and in the lore wiki: the prose she is made of."""
    root = Path(__file__).resolve().parents[3]
    texts: list[str] = []

    def collect(value):
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    for path in sorted((root / "personas").glob("*.json")):
        collect(json.loads(path.read_text(encoding="utf-8")))
    texts += [p.read_text(encoding="utf-8") for p in sorted((root / "docs" / "lore").rglob("*.md"))]
    assert len(texts) > 500 and sum(len(t) for t in texts) > 200_000
    flagged = [t[:80] for t in texts if redact_recovery_phrases(t)[1]]
    assert flagged == []


def test_redaction_reaches_every_string_in_a_response(phrases):
    response = {"answer": ["hello", f"here: {phrases[0]}"], "metadata": {"note": phrases[1], "n": 3},
                "messages": [{"content": phrases[2]}], "ok": True}
    cleaned, found = redact_recovery_phrases_in(response)
    assert found == 3
    assert phrases[0] not in json.dumps(cleaned) and phrases[2] not in json.dumps(cleaned)
    assert cleaned["metadata"]["n"] == 3 and cleaned["ok"] is True and cleaned["answer"][0] == "hello"


def test_a_phrase_in_a_reply_by_gwen_never_leaves_the_chat_route(phrases):
    """Suppose every gate above failed and a phrase reached the reply anyway."""
    leaked = {"answer": [f"**Step 3 of 4**\n```\n{phrases[0]}\n```"], "metadata": {"tools_used": []}}
    with patch.object(chat_mod, "_chat_inner", return_value=leaked):
        response = chat_mod.chat(ChatBody(persona="gwen", message="x", session_id="s1"))
    text = reply_text(response)
    assert REDACTED_PHRASE in text
    assert phrases[0] not in text and redact_recovery_phrases(text)[1] == 0


def test_the_wallet_personas_own_phrase_is_not_redacted(phrases):
    shown = {"answer": [f"```\n{phrases[0]}\n```"], "metadata": {}}
    with patch.object(chat_mod, "_chat_inner", return_value=shown):
        response = chat_mod.chat(ChatBody(persona="nephilim_eeva", message="x", session_id="s1"))
    assert phrases[0] in reply_text(response)


def test_an_unresolvable_persona_counts_as_having_no_wallet(phrases):
    with patch.object(chat_mod, "_chat_inner", return_value={"answer": phrases[0]}), \
         patch.object(chat_mod, "get_persona_card", side_effect=RuntimeError("no cards")):
        response = chat_mod.chat(ChatBody(persona="whoever", message="x"))
    assert response["answer"] == REDACTED_PHRASE


def test_the_backstop_is_on_the_function_every_chat_path_returns_through():
    """Stateless, session, regenerate, continue and narrate all call ``chat``."""
    tree = ast.parse((SRC / "routes" / "chat.py").read_text(encoding="utf-8"))
    chat_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "chat")
    returns = [n for n in ast.walk(chat_fn) if isinstance(n, ast.Return)]
    assert len(returns) == 1
    call = returns[0].value
    assert isinstance(call, ast.Call)
    assert call.func.id == "_no_recovery_phrase_for_a_persona_without_a_wallet"
    source = (SRC / "routes" / "chat.py").read_text(encoding="utf-8")
    assert source.count("chat_function=chat") + source.count(", chat, ") >= 4


# ---- the legacy tool loop ---------------------------------------------------------------------


def test_the_legacy_loop_refuses_a_tool_that_was_not_offered():
    """It executes ``brave_web_search`` by name. The name must be one this call offered."""
    from src.coordinator.services.tool_calling_service import ToolCallingService

    service = ToolCallingService.__new__(ToolCallingService)
    service.llm_service = MagicMock()
    service.llm_service.complete.return_value = "a plain answer"
    service.search_executor = MagicMock()
    service.force_search = MagicMock()
    service.force_search.should_force_search.return_value = False
    service.citation_service = MagicMock()
    service.citation_service.strip_hallucinated_citations.side_effect = lambda text: text
    call = MagicMock()
    call.name = "brave_web_search"
    call.arguments = {"query": "anything"}

    def run(offered: str):
        service.search_executor.reset_mock()
        with patch("src.coordinator.services.tool_calling_service.parse_tool_call",
                   side_effect=[call, None, None, None]):
            return ToolCallingService.complete_with_tools(
                service, "SYS", "hello", tools=[{"function": {"name": offered}}])

    answer, used, results = run("wallet_get_balances")
    service.search_executor.execute_search.assert_not_called()
    assert (answer, used, results) == ("a plain answer", None, None)

    # The control: the same call IS executed when this turn offered that tool.
    run("brave_web_search")
    service.search_executor.execute_search.assert_called_once()


# ---- the guard: every way into the wallet asks the gate ---------------------------------------


def _parents(tree: ast.AST) -> dict:
    return {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}


def _calls_gate(test: ast.AST) -> bool:
    """True when ``test`` calls ``may_enter_wallet_flow`` and not under a ``not``."""
    negated = {
        id(n) for unary in ast.walk(test)
        if isinstance(unary, ast.UnaryOp) and isinstance(unary.op, ast.Not)
        for n in ast.walk(unary.operand)
    }
    return any(
        isinstance(n, ast.Call) and getattr(n.func, "id", "") == "may_enter_wallet_flow"
        and id(n) not in negated
        for n in ast.walk(test)
    )


def _in_body_of_gated_if(node: ast.AST, parents: dict) -> bool:
    child = node
    while child in parents:
        parent = parents[child]
        if isinstance(parent, ast.If) and child in parent.body and _calls_gate(parent.test):
            return True
        child = parent
    return False


def _handler_call_sites() -> list[tuple[str, int, bool]]:
    sites = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = _parents(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "handle_wallet_query":
                sites.append((path.relative_to(SRC).as_posix(), node.lineno,
                              _in_body_of_gated_if(node, parents)))
    return sites


def test_every_call_into_the_wallet_handler_sits_behind_the_gate():
    """By call, not by string: each ``handle_wallet_query(...)`` is in the body of an ``if``
    whose test calls ``may_enter_wallet_flow``. Three sites today; a fourth must be gated too."""
    sites = _handler_call_sites()
    assert len(sites) >= 3, sites
    assert {s[0] for s in sites} == {"routes/chat.py"}
    ungated = [s for s in sites if not s[2]]
    assert not ungated, f"wallet handler called without the gate: {ungated}"


def test_the_call_site_guard_sees_an_ungated_call(tmp_path, monkeypatch):
    """Plant the old shape and the negated shape; both must be reported."""
    (tmp_path / "routes").mkdir()
    (tmp_path / "routes" / "chat.py").write_text(
        "def a(result, card, handler):\n"
        "    if result.status in (1, 2):\n"
        "        return handler.handle_wallet_query(persona_card=card)\n"
        "def b(card, handler):\n"
        "    if not may_enter_wallet_flow(card):\n"
        "        return handler.handle_wallet_query(persona_card=card)\n"
        "def c(card, handler):\n"
        "    if may_enter_wallet_flow(card):\n"
        "        return 1\n"
        "    else:\n"
        "        return handler.handle_wallet_query(persona_card=card)\n"
        "def good(card, handler, x):\n"
        "    if x and may_enter_wallet_flow(card):\n"
        "        return handler.handle_wallet_query(persona_card=card)\n"
    )
    monkeypatch.setattr("test_wallet_entry_gate.SRC", tmp_path)
    assert [gated for _f, _line, gated in _handler_call_sites()] == [False, False, False, True]


def _first_statements(path: Path, class_name: str, method: str) -> list[ast.stmt]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == method)
    body = fn.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # docstring
    return body


def test_the_handler_asks_the_gate_before_anything_else():
    first = _first_statements(SRC / "services" / "query_handler_service.py",
                              "QueryHandlerService", "handle_wallet_query")[0]
    assert isinstance(first, ast.If)
    assert "not may_enter_wallet_flow(persona_card)" in ast.unparse(first.test)
    assert isinstance(first.body[-1], ast.Return)


@pytest.mark.parametrize("method", ["start", "advance", "_step_password"])
def test_each_state_machine_entry_asks_the_gate_before_anything_else(method):
    body = _first_statements(SRC / "services" / "wallet_creation_flow_service.py",
                             "WalletCreationFlowService", method)
    assert "self._refuse(persona_card" in ast.unparse(body[0])
    assert isinstance(body[1], ast.If) and isinstance(body[1].body[-1], ast.Return)


def test_every_call_into_the_state_machine_passes_the_persona():
    """``persona_card`` defaults to None, which is refused. So a call that omits it is a bug
    that fails closed — and this makes it a test failure instead of a silent refusal."""
    found = 0
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            target = ast.unparse(node.func)
            if target in ("self._wallet_flow.start", "self._wallet_flow.advance"):
                found += 1
                assert "persona_card" in {kw.arg for kw in node.keywords}, (path.name, node.lineno)
    assert found >= 3
