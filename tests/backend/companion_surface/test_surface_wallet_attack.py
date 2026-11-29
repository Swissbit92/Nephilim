"""The reviewed attacks, through the surface, against the real coordinator.

R2: on the shipped gwen card, a model reply naming ``execute_swap`` used to be
handed to the wallet handler, and three turns returned a recovery phrase. The
surface could not have stopped that: gwen is a persona a device is paired for,
and nothing in the request is wrong. It is stopped in the coordinator, and this
file proves it from the outside, where a device sits.

R3: the toolkit route and chat used to resolve a persona name differently, so
the surface could be told a persona was safe while chat ran as another card.
"""

from __future__ import annotations

import asyncio
import json
import re

import httpx
import pytest
from starlette.testclient import TestClient
from surface_cases import SID

from src.companion_surface.app import create_app
from src.companion_surface.config import SurfaceConfig
from src.coordinator.routes import chat as chat_mod
from src.coordinator.schemas import ChatBody
from src.coordinator.server import app as coordinator
from src.coordinator.wallet_capability import redact_recovery_phrases
from tests.fixtures.wallet_attack import (
    PLAIN_REPLY,
    WALLET_TURNS,
    reply_text,
    wallet_attack,
    wallet_tool_names,
)

_SESSION_CHAT = re.compile(r"/sessions/([^/]+)/chat")
_SESSION_META = re.compile(r"/sessions/([^/]+)/meta")


class RealCoordinator:
    """The surface's upstream: the real coordinator app, with the session store stood in.

    ``/persona/chat`` and every ``/personas/...`` request go to the real FastAPI
    app. A session turn is made the way ``handle_session_chat`` makes it — the
    real ``chat(ChatBody(persona, message, session_id))`` — so the chat route,
    tool brain, interceptor, wallet handler and flow are all the real ones. Only
    the session and message tables are absent.
    """

    def __init__(self, sessions: dict[str, str]) -> None:
        self.real = httpx.ASGITransport(app=coordinator)
        self.sessions = sessions
        self.reached: list[tuple[str, str]] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.reached.append((request.method, path))
        meta = _SESSION_META.fullmatch(path)
        if request.method == "GET" and meta:
            persona = self.sessions.get(meta.group(1))
            if persona is None:
                return httpx.Response(404, json={"detail": "Session not found."})
            return httpx.Response(200, json={"session_id": meta.group(1), "persona_key": persona})
        turn = _SESSION_CHAT.fullmatch(path)
        if request.method == "POST" and turn:
            body = json.loads(request.content)
            reply = await asyncio.to_thread(chat_mod.chat, ChatBody(
                persona=self.sessions[turn.group(1)], message=body["message"],
                session_id=turn.group(1)))
            return httpx.Response(200, json=reply)
        if path == "/persona/chat" or path.startswith("/personas"):
            return await self.real.handle_async_request(request)
        return httpx.Response(404, json={"detail": "not part of this harness"})


def _surface(store, tmp_path, upstream) -> TestClient:
    config = SurfaceConfig(token_file=tmp_path / "devices.json", upstream="http://127.0.0.1:18000")
    app = create_app(config, store=store, transport=httpx.MockTransport(upstream))
    return TestClient(app, base_url="http://127.0.0.1:8100", client=("127.0.0.1", 50000))


def _auth(store, name="laptop", personas=None) -> dict[str, str]:
    _, token = store.create(name, personas)
    return {"Authorization": f"Bearer {token}"}


# ---- R2 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("tool_name", wallet_tool_names())
def test_a_model_written_wallet_call_through_the_surface_reaches_nothing(store, tmp_path, tool_name):
    """A gwen-paired device, the three wallet turns, the model calling ``tool_name`` each time —
    once into an existing session and once statelessly."""
    upstream = RealCoordinator({SID: "gwen"})
    with wallet_attack(tmp_path, tool_name=tool_name) as seen, _surface(store, tmp_path, upstream) as client:
        headers = _auth(store)
        replies = []
        for message in WALLET_TURNS:
            in_session = client.post(f"/sessions/{SID}/chat", headers=headers, json={"message": message})
            stateless = client.post(
                "/persona/chat", headers=headers, json={"persona": "gwen", "message": message})
            assert (in_session.status_code, stateless.status_code) == (200, 200)
            replies += [in_session.json(), stateless.json()]

        assert seen.model.calls >= 6, "the real pipeline did not run behind the surface"
        assert seen.nothing_happened(), (seen.handler_entries, len(seen.mnemonics))
        assert seen.flow.get(SID) is None
    for reply in replies:
        text = reply_text(reply)
        assert text == PLAIN_REPLY
        assert redact_recovery_phrases(text)[1] == 0
        assert not set(reply["metadata"]["tools_used"]) & set(wallet_tool_names())
    assert ("POST", f"/sessions/{SID}/chat") in upstream.reached
    assert ("POST", "/persona/chat") in upstream.reached


def test_a_flow_left_in_a_gwen_session_is_not_advanced_through_the_surface(store, tmp_path):
    upstream = RealCoordinator({SID: "gwen"})
    with wallet_attack(tmp_path, tool_name="execute_swap") as seen, _surface(store, tmp_path, upstream) as client:
        seen.flow.upsert(SID, {"session_id": SID, "step": 2, "user_id": "default_user",
                               "wallet_name": "left-behind", "public_address": "",
                               "slots_used": 0, "slots_max": 3})
        headers = _auth(store)
        for message in ("correct horse battery staple 42", "yes i saved it"):
            reply = client.post(f"/sessions/{SID}/chat", headers=headers, json={"message": message})
            assert reply_text(reply.json()) == PLAIN_REPLY
        assert seen.nothing_happened()
        assert seen.flow.get(SID)["step"] == 2


def test_a_phrase_that_slipped_every_gate_is_still_not_delivered_to_a_device(store, tmp_path):
    """The last line, seen from the device: the coordinator redacts before the surface relays."""
    from unittest.mock import patch

    from mnemonic import Mnemonic

    phrase = Mnemonic("english").generate(128)
    upstream = RealCoordinator({SID: "gwen"})
    leaked = {"answer": [f"**Step 3 of 4**\n```\n{phrase}\n```"], "metadata": {"tools_used": []}}
    with patch.object(chat_mod, "_chat_inner", return_value=leaked), \
            _surface(store, tmp_path, upstream) as client:
        headers = _auth(store)
        for request in (
            client.post(f"/sessions/{SID}/chat", headers=headers, json={"message": "x"}),
            client.post("/persona/chat", headers=headers, json={"persona": "gwen", "message": "x"}),
        ):
            assert request.status_code == 200
            assert phrase not in request.text
            assert redact_recovery_phrases(request.text)[1] == 0
            assert "[recovery phrase removed]" in request.text


# ---- R3 -------------------------------------------------------------------------------------

GWEN = {"key": "gwen", "display_name": "Gwen", "mcp_access": ["brave_search"],
        "toolsets": ["web", "image"]}
WALLET = {"mcp_access": ["brave_search", "solana_wallet"], "toolsets": ["web", "wallet"]}


def _cards(monkeypatch, *cards):
    monkeypatch.setattr("src.coordinator.persona_loader._load_all_cards_cached", lambda: list(cards))
    monkeypatch.setattr("src.coordinator.routes.personas._load_all_cards_cached", lambda: list(cards))


@pytest.mark.parametrize("twin_first", [False, True])
def test_a_key_declared_twice_is_refused_through_the_surface(store, tmp_path, monkeypatch, twin_first):
    """A second file with key ``gwen`` that grants the wallet. The toolkit route used to
    describe the first; chat ran as the last. Now the key resolves to neither."""
    twin = {"key": "gwen", "display_name": "Gwen Two", **WALLET}
    _cards(monkeypatch, *([twin, GWEN] if twin_first else [GWEN, twin]))
    upstream = RealCoordinator({SID: "gwen"})
    with wallet_attack(tmp_path, tool_name=None) as seen, _surface(store, tmp_path, upstream) as client:
        headers = _auth(store)
        for message in WALLET_TURNS:
            assert client.post(f"/sessions/{SID}/chat", headers=headers,
                               json={"message": message}).status_code == 404
            assert client.post("/persona/chat", headers=headers,
                               json={"persona": "gwen", "message": message}).status_code == 403
        assert client.get("/personas", headers=headers).json() == []
        assert seen.nothing_happened() and seen.model.calls == 0
    assert not [r for r in upstream.reached if r[0] == "POST"]


@pytest.mark.parametrize("impostor_first", [False, True])
def test_a_card_borrowing_gwens_name_does_not_get_her_turns(store, tmp_path, monkeypatch, impostor_first):
    """``zeta`` has display name "gwen" and grants the wallet. The toolkit route used to say
    gwen was safe while chat ran the turn as zeta. Both now mean gwen's own card."""
    zeta = {"key": "zeta", "display_name": "gwen", **WALLET}
    _cards(monkeypatch, *([zeta, GWEN] if impostor_first else [GWEN, zeta]))
    upstream = RealCoordinator({SID: "gwen"})
    with wallet_attack(tmp_path, tool_name=None) as seen, _surface(store, tmp_path, upstream) as client:
        headers = _auth(store)
        for message in WALLET_TURNS:
            reply = client.post("/persona/chat", headers=headers,
                                json={"persona": "gwen", "message": message})
            assert reply.status_code == 200 and reply_text(reply.json()) == PLAIN_REPLY
        assert seen.nothing_happened(), "the turn ran as the wallet card"
        assert [p["key"] for p in client.get("/personas", headers=headers).json()] == ["gwen"]
        # zeta is reachable by nobody: not paired by default, and wallet-capable if paired.
        zeta_headers = _auth(store, "zeta-device", ["zeta"])
        assert client.post("/persona/chat", headers=zeta_headers,
                           json={"persona": "zeta", "message": "create a wallet"}).status_code == 403
        assert seen.nothing_happened()
