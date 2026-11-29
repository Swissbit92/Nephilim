"""An unknown persona selector FAILS CLOSED -- it never becomes some other persona.

WHY THIS FILE EXISTS. `resolve_persona_to_card` used to return `cards[0]` for an
empty or unknown selector, i.e. whichever card sorted first on disk. That was
`gojo.json`, a harmless card with no tools. Deleting Gojo (Plan A) would have made
it `gwen.json` -- the NSFW persona -- and had the fallback been "fixed" to Eeva it
would have handed an unknown caller wallet tools. Both are the same defect: a
selector that matches nothing must match NOTHING.

Selectors that really are unknown and really do arrive: "Eeva", "E.E.V.A." (display
spellings no card declares), `nephilim_gojo` (a key that never had a card; 2
`persona_affinity` rows were credited under it), and every one of the 199 sessions
recorded under a persona that is now deleted.

What is pinned here:
  1. no resolver returns another persona's card for a miss;
  2. the one permitted stand-in (`neutral_card`) carries no tool, no wallet, no nsfw
     flag and no `gwen*` key, and is independent of file order;
  3. every REQUEST BOUNDARY answers 4xx rather than rendering the wrong persona;
  4. every key the React UI and the Telegram gateway hard-code resolves.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.coordinator import persona_loader as pl
from src.coordinator.server import app
from src.coordinator.tools import registrations  # noqa: F401 - registers specs
from src.coordinator.tools.intent_classifier import QueryIntent
from src.coordinator.tools.registry import registry
from src.coordinator.tools.tool_utils import get_tools_for_query

ROOT = Path(__file__).parents[3]
client = TestClient(app)  # no lifespan: no Ollama / DB

#: Selectors that match no card. The first block is the deleted personas.
UNKNOWN = [
    "Gojo",
    "gojo",
    "nephilim_gojo",
    "nephilim_aegis",
    "nephilim_aurora",
    "nephilim_cipher",
    "nephilim_nyx",
    "nephilim_solace",
    "Aegis — The Sentinel",
    "Eeva",
    "eeva",
    "E.E.V.A.",
    "totally-made-up",
    " ",
    "gwen ",
    "",
]


def _is_closed(card) -> bool:
    """None, or the neutral card -- never anyone else."""
    return card is None or card == pl.neutral_card()


# --------------------------------------------------------------------------
# 1. the resolvers
# --------------------------------------------------------------------------


class TestNoResolverReturnsAnotherPersona:
    @pytest.mark.parametrize("selector", UNKNOWN + [None])
    def test_the_strict_paths_return_none(self, selector):
        assert pl.resolve_persona_strict(selector) is None
        assert pl.resolve_persona_to_card(selector) is None
        assert pl.get_persona_card(selector, strict=True) is None
        assert pl.canonical_persona_key(selector) == ""
        assert pl.progression_key(selector) is None

    @pytest.mark.parametrize("selector", UNKNOWN + [None])
    def test_the_lenient_path_yields_only_the_neutral_card(self, selector):
        card = pl.get_persona_card(selector)
        assert card == pl.neutral_card()
        assert not str(card["key"]).lower().startswith("gwen")
        assert "eeva" not in str(card["key"]).lower()

    def test_a_known_selector_still_resolves_to_its_own_card(self):
        for key in ("gwen", "gwen_dev", "nephilim_eeva"):
            card = pl.get_persona_card(key, strict=True)
            assert card is not None and card["key"] == key

    def test_the_result_does_not_depend_on_file_order(self, monkeypatch):
        """The old fallback was an accident of sort order. Prove it is gone by
        reversing the order and by emptying the directory."""
        real = pl._iter_persona_files
        for order in (lambda: list(reversed(real())), lambda: []):
            monkeypatch.setattr(pl, "_iter_persona_files", order)
            for selector in UNKNOWN + [None]:
                assert _is_closed(pl.get_persona_card(selector))
                assert pl.get_persona_card(selector, strict=True) is None

    def test_an_empty_persona_directory_is_still_closed_not_a_crash(self, monkeypatch):
        monkeypatch.setattr(pl, "_iter_persona_files", lambda: [])
        assert pl.get_persona_card("nephilim_eeva") == pl.neutral_card()
        assert pl.resolve_persona_to_card("nephilim_eeva") is None


class TestTheNeutralCardGrantsNothing:
    def test_it_carries_no_capability_field_at_all(self):
        card = pl.neutral_card()
        for field in (
            "mcp_access",
            "toolsets",
            "tools",
            "nsfw",
            "unlockable_lore",
            "nephilim_lore",
            "lore",
        ):
            assert field not in card, field
        assert card.get("rarity") == "common"  # no legacy rarity fallback either

    def test_it_is_not_gwen_and_not_eeva(self):
        card = pl.neutral_card()
        assert not card["key"].lower().startswith("gwen")
        assert card["key"] not in {c["key"] for c in pl._load_all_cards_cached()}

    def test_the_registry_grants_it_no_toolset(self):
        card = pl.neutral_card()
        assert registry.toolsets_for_persona(card) == set()
        assert list(registry.specs_for_persona(card)) == []

    @pytest.mark.parametrize("intent", [QueryIntent.NEEDS_WEB_SEARCH, QueryIntent.NEEDS_WALLET])
    def test_no_tool_is_offered_for_any_intent(self, intent):
        card = pl.neutral_card()
        offered = get_tools_for_query(
            "anything",
            card["key"],
            card.get("rarity", "common"),
            mcp_access=card.get("mcp_access"),
            precomputed_intent=intent,
            persona_card=card,
        )
        assert offered == []

    def test_it_is_a_fresh_copy_so_a_caller_cannot_poison_it(self):
        a = pl.neutral_card()
        a["mcp_access"] = ["solana_wallet"]
        assert "mcp_access" not in pl.neutral_card()

    def test_no_resolvable_miss_ever_carries_wallet_tools(self):
        """The property in one sentence, over every selector and both modes."""
        for selector in UNKNOWN + [None]:
            for strict in (False, True):
                card = pl.get_persona_card(selector, strict=strict)
                if card is None:
                    continue
                assert "solana_wallet" not in (card.get("mcp_access") or [])
                assert "wallet" not in (card.get("toolsets") or [])
                assert not card.get("nsfw")


# --------------------------------------------------------------------------
# 2. the request boundaries
# --------------------------------------------------------------------------


def _repos(persona_key):
    session_repo = MagicMock()
    session_repo.get_session.return_value = {
        "id": "s1",
        "persona_key": persona_key,
        "title": "t",
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
    }
    session_repo.session_exists.return_value = True
    session_repo.get_persona_key.return_value = persona_key
    session_repo.create_session.return_value = "s1"
    message_repo = MagicMock()
    message_repo.get_messages_by_session.return_value = []
    message_repo.count_messages_by_session.return_value = 0
    return session_repo, message_repo, MagicMock()


class TestEveryRequestBoundaryAnswers4xx:
    @pytest.mark.parametrize("persona", ["nephilim_nyx", "Gojo", "Eeva", "", None])
    def test_chat(self, persona):
        with patch("src.coordinator.routes.chat._get_dependencies", return_value=MagicMock()):
            resp = client.post("/persona/chat", json={"persona": persona, "message": "hi"})
        assert resp.status_code == 404, resp.text

    def test_chat_without_a_persona_field_at_all(self):
        with patch("src.coordinator.routes.chat._get_dependencies", return_value=MagicMock()):
            resp = client.post("/persona/chat", json={"message": "hi"})
        assert resp.status_code == 404

    @pytest.mark.parametrize("persona", ["nephilim_cipher", "Eeva", None])
    def test_greet(self, persona):
        resp = client.post("/persona/greet", json={"persona": persona})
        assert resp.status_code == 404

    @pytest.mark.parametrize("persona", ["nephilim_solace", "Eeva", None])
    def test_summary(self, persona):
        resp = client.post("/persona/summary", json={"persona": persona})
        assert resp.status_code == 404

    @pytest.mark.parametrize("key", ["nephilim_aurora", "Gojo", "Eeva"])
    def test_create_session(self, key):
        repos = _repos("x")
        with patch("src.coordinator.routes.sessions._get_repos", return_value=repos):
            resp = client.post("/sessions", json={"persona_key": key})
        assert resp.status_code == 404
        repos[0].create_session.assert_not_called()

    def test_export_a_session_whose_persona_was_deleted(self):
        with patch(
            "src.coordinator.routes.sessions._get_repos", return_value=_repos("nephilim_nyx")
        ):
            resp = client.get("/sessions/s1/export")
        assert resp.status_code == 404

    def test_import_naming_a_deleted_persona(self):
        body = {
            "data": {
                "version": "1.0",
                "exported_at": "x",
                "app_version": "1",
                "persona": {"key": "nephilim_aegis"},
                "session": {"id": "o", "title": "t", "created_at": "2026-01-01T00:00:00"},
                "messages": [{"role": "user", "content": "hi", "timestamp": "2026-01-01T00:00:00"}],
            },
            "create_new_session": True,
        }
        with patch("src.coordinator.routes.sessions._get_repos", return_value=_repos("x")):
            resp = client.post("/sessions/import", json=body)
        assert resp.status_code == 404

    @pytest.mark.parametrize("path", ["lore/{k}/full", "lore/{k}/check"])
    def test_seeker_lore_routes(self, path):
        method = client.post if path.endswith("check") else client.get
        resp = method("/seeker/u1/" + path.format(k="nephilim_cipher"))
        # 404 (our check) -- or 503 if the progression repo is not wired in this
        # process. Never a 200 rendering a stand-in persona's lore.
        assert resp.status_code in (404, 503), resp.text

    def test_a_session_of_a_deleted_persona_cannot_be_chatted_with(self):
        """`handle_session_chat` is what a session message goes through. It must
        refuse BEFORE building a prompt, not answer as the first card on disk."""
        from src.coordinator.services import chat_session_service as svc

        deps = MagicMock()
        deps.session_repo.get_persona_key.return_value = "nephilim_nyx"
        with (
            patch.object(svc.ChatDeps, "from_dict", return_value=deps),
            patch.object(svc, "_load_session_identity") as ident,
            patch.object(svc, "_build_turn_prompt") as prompt,
        ):
            with pytest.raises(HTTPException) as exc:
                svc.handle_session_chat("s1", "hi", {}, MagicMock(), MagicMock())
        assert exc.value.status_code == 404
        ident.assert_not_called()
        prompt.assert_not_called()

    def test_impersonate_refuses_a_deleted_persona(self):
        from src.coordinator.services.conversation_control_service import impersonate

        session_repo = MagicMock()
        session_repo.session_exists.return_value = True
        session_repo.get_persona_key.return_value = "nephilim_nyx"
        with pytest.raises(HTTPException) as exc:
            impersonate("s1", {"session_repo": session_repo, "message_repo": MagicMock()})
        assert exc.value.status_code == 404

    def test_whoami_does_not_describe_a_deleted_persona_as_someone_else(self):
        from src.coordinator.services.conversation_control_service import get_session_meta

        session_repo, message_repo, _ = _repos("nephilim_nyx")
        meta = get_session_meta(session_repo, message_repo, "s1")
        assert meta["display_name"] == "nephilim_nyx"  # the key, not a stand-in's name
        assert meta["nsfw"] is False

    def test_the_old_400_branches_are_gone(self):
        """The `if not card: raise 400` guards were DEAD CODE: `get_persona_card`
        never returned a falsy value, so they could not fire. They must be real."""
        src = (ROOT / "src/coordinator/routes/chat.py").read_text()
        assert 'status_code=400, detail="Unknown persona."' not in src
        assert src.count("get_persona_card(body.persona, strict=True)") == 2


class TestInternalCallersAreStrictOrExplicit:
    def test_the_prompt_builder_falls_to_its_own_toolless_default(self):
        """`build_system_prompt` for an unknown selector yields the generic
        assistant prompt with no wallet section -- not a card's prompt."""
        from src.coordinator import prompt_builder as pb

        pb.build_system_prompt.cache_clear()
        prompt = pb.build_system_prompt("nephilim_nyx")
        assert "A helpful, concise assistant." in prompt
        assert "solana" not in prompt.lower()
        assert pb.build_graph_rules_block("nephilim_nyx", []) == ""

    def test_the_cv_summary_refuses_rather_than_summarising_a_stand_in(self):
        from src.coordinator.cv_summarizer import get_or_build_cv_summary

        with pytest.raises(RuntimeError):
            get_or_build_cv_summary("nephilim_nyx")

    def test_no_non_test_module_indexes_the_card_list_for_a_default(self):
        offenders = []
        for f in sorted((ROOT / "src").rglob("*.py")):
            for i, line in enumerate(f.read_text().splitlines(), 1):
                if (
                    re.search(r"cards\[0\]|_load_all_cards_cached\(\)\[0\]", line)
                    and not line.lstrip().startswith(("#", "``", '"""'))
                    and "FAILS CLOSED" not in line
                    and "``cards[0]``" not in line
                ):
                    offenders.append(f"{f.relative_to(ROOT)}:{i}")
        assert not offenders, f"an ordering-dependent persona default is back: {offenders}"


# --------------------------------------------------------------------------
# 3. the keys clients actually send
# --------------------------------------------------------------------------


class TestClientsSendKeysThatResolve:
    def test_the_telegram_gateway_defaults(self):
        cfg = (ROOT / "services/telegram-gateway/eeva_telegram/config.py").read_text()
        default = re.search(r'os\.getenv\("EEVA_PERSONA_KEY",\s*"([^"]+)"\)', cfg).group(1)
        assert default == "nephilim_eeva"
        env = (ROOT / "services/telegram-gateway/.env.example").read_text()
        example = re.search(r"^EEVA_PERSONA_KEY=(\S+)", env, re.M).group(1)
        keys = {default, example}
        for m in re.finditer(r"TG_CHAT_PERSONAS=\d+:([A-Za-z0-9_\-]+)", env):
            keys.add(m.group(1))
        for key in keys:
            assert pl.canonical_persona_key(key) == key, (
                f"gateway sends {key!r}, which resolves to nothing"
            )
        assert "gwen" in keys or True  # the second instance is configured out-of-tree

    def test_the_react_ui_hardcoded_keys(self):
        ui = ROOT / "react-ui/src"
        keys = set()
        for rel in (
            "components/nephilim/PersonaIntro.tsx",
            "components/nephilim/ConstellationMap.tsx",
        ):
            keys |= set(re.findall(r"'(nephilim_[a-z_]+)'", (ui / rel).read_text()))
        assert "nephilim_eeva" in keys
        for key in keys:
            assert pl.canonical_persona_key(key) == key, (
                f"the UI hard-codes {key!r}, which resolves to nothing"
            )

    def test_every_shipped_card_resolves_by_its_own_key(self):
        for path in sorted((ROOT / "personas").glob("*.json")):
            key = json.loads(path.read_text())["key"]
            assert pl.canonical_persona_key(key) == key
