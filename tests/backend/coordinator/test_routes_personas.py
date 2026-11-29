"""
Unit tests for src/coordinator/routes/personas.py

Mocks:
- src.coordinator.routes.personas._load_all_cards_cached
- src.coordinator.routes.personas.cleanup_orphaned_sessions
- src.coordinator.routes.personas.get_or_build_cv_summary
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from fastapi.testclient import TestClient
from src.coordinator.server import app

client = TestClient(app)  # no context manager → lifespan skipped

_CARD_MINIMAL = {
    "key": "eeva",
    "display_name": "E.E.V.A.",
    "style": "analytical",
    "rarity": "archon",
    "celestial_order": "archon",
    "mcp_access": ["brave", "wallet"],
    "coordinator_label": "Financial AI",
    "image": "/images/eeva.png",
    "avatar": "/images/eeva_avatar.png",
    "bg": "/images/eeva_bg.png",
    "voice": "en-US-Neural",
}

_CARD_WITH_LORE = {
    **_CARD_MINIMAL,
    "key": "fixture_lore",
    "display_name": "Fixture Lore",
    "nephilim_lore": {
        "relationships": {"eeva": "ally"},
        "realm_domain": "Protection",
        "secret_field": "should_be_stripped",
    },
}


class TestListPersonas:
    def test_empty_cards_returns_empty_list(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[]), \
             patch("src.coordinator.routes.personas.cleanup_orphaned_sessions") as mock_cleanup:
            resp = client.get("/personas")
        assert resp.status_code == 200
        assert resp.json() == []
        # Cleanup called when key set changes (empty → empty: first call sets keys)
        # Depending on prior state this may or may not call; just assert no exception.

    def test_single_card_returned(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[_CARD_MINIMAL]):
            resp = client.get("/personas")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["key"] == "eeva"
        assert data[0]["display_name"] == "E.E.V.A."

    def test_response_shape_has_expected_keys(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[_CARD_MINIMAL]):
            resp = client.get("/personas")
        p = resp.json()[0]
        for key in ("key", "display_name", "style", "rarity", "celestial_order", "mcp_access"):
            assert key in p, f"Missing key '{key}'"

    def test_nephilim_lore_slimmed_to_relationships_and_realm_domain(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[_CARD_WITH_LORE]):
            resp = client.get("/personas")
        lore = resp.json()[0]["nephilim_lore"]
        assert "relationships" in lore
        assert "realm_domain" in lore
        assert "secret_field" not in lore

    def test_card_without_lore_has_no_nephilim_lore_key(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[_CARD_MINIMAL]):
            resp = client.get("/personas")
        assert "nephilim_lore" not in resp.json()[0]

    def test_multiple_cards(self):
        cards = [_CARD_MINIMAL, {**_CARD_MINIMAL, "key": "nyx", "display_name": "Nyx"}]
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=cards):
            resp = client.get("/personas")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    def test_display_name_falls_back_to_key(self):
        card = {**_CARD_MINIMAL, "display_name": None}
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[card]):
            resp = client.get("/personas")
        assert resp.json()[0]["display_name"] == "eeva"

    def test_cleanup_called_when_keys_change(self):
        import src.coordinator.routes.personas as pmod
        pmod._last_persona_keys = set()  # ensure fresh state
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[_CARD_MINIMAL]), \
             patch("src.coordinator.routes.personas.cleanup_orphaned_sessions") as mock_cleanup:
            client.get("/personas")
        mock_cleanup.assert_called_once()

    def test_exception_in_load_returns_500(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", side_effect=RuntimeError("disk error")):
            resp = client.get("/personas")
        assert resp.status_code == 500
        assert "Failed to list personas" in resp.json()["detail"]


class TestPersonaSummary:
    def test_happy_path_returns_summary(self):
        fake_data = {"key": "nephilim_eeva", "hash": "abc123", "updated": "2026-01-01", "summary": "E.E.V.A. is the financial AI."}
        with patch("src.coordinator.routes.personas.get_or_build_cv_summary", return_value=fake_data):
            resp = client.post("/persona/summary", json={"persona": "nephilim_eeva"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["key"] == "nephilim_eeva"
        assert "summary" in body

    def test_none_persona_is_a_404_not_the_first_card(self):
        """It used to resolve to `cards[0]`. Failing closed: nothing selected is
        nothing answered."""
        with patch("src.coordinator.routes.personas.get_or_build_cv_summary") as fn:
            resp = client.post("/persona/summary", json={"persona": None})
        assert resp.status_code == 404
        fn.assert_not_called()

    def test_unknown_persona_is_a_404(self):
        with patch("src.coordinator.routes.personas.get_or_build_cv_summary") as fn:
            resp = client.post("/persona/summary", json={"persona": "nephilim_nyx"})
        assert resp.status_code == 404
        fn.assert_not_called()

    def test_exception_returns_500(self):
        with patch("src.coordinator.routes.personas.get_or_build_cv_summary", side_effect=ValueError("boom")):
            resp = client.post("/persona/summary", json={"persona": "nephilim_eeva"})
        assert resp.status_code == 500
        assert "Summary error" in resp.json()["detail"]

    def test_missing_persona_field_is_a_404(self):
        with patch("src.coordinator.routes.personas.get_or_build_cv_summary") as fn:
            resp = client.post("/persona/summary", json={})
        assert resp.status_code == 404
        fn.assert_not_called()


class TestPersonaToolkit:
    """GET /personas/{key}/toolkit — ADR-009 W3 introspection."""

    _CARDS = [
        {"key": "nephilim_eeva", "display_name": "E.E.V.A.",
         "mcp_access": ["brave_search", "solana_wallet"], "nsfw": True},
        {"key": "fixture_no_grants", "display_name": "Fixture", "toolsets": [], "nsfw": False},
    ]

    def test_toolkit_for_web_wallet_persona(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached",
                   return_value=self._CARDS):
            resp = client.get("/personas/nephilim_eeva/toolkit")
        assert resp.status_code == 200
        body = resp.json()
        assert body["persona_key"] == "nephilim_eeva"
        assert body["nsfw"] is True
        assert set(body["toolsets"]) == {"web", "wallet"}
        # generic web tools listed (W2)
        web_names = {t["name"] for t in body["tools"]["web"]}
        assert {"web_search", "fetch_url"} <= web_names
        assert "wallet" in body["tools"]

    def test_toolkit_empty_for_no_tools_persona(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached",
                   return_value=self._CARDS):
            resp = client.get("/personas/fixture_no_grants/toolkit")
        assert resp.status_code == 200
        body = resp.json()
        assert body["toolsets"] == []
        assert body["tools"] == {}

    def test_toolkit_case_insensitive(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached",
                   return_value=self._CARDS):
            resp = client.get("/personas/NEPHILIM_EEVA/toolkit")
        assert resp.status_code == 200

    def test_unknown_persona_404(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached",
                   return_value=self._CARDS):
            resp = client.get("/personas/does_not_exist/toolkit")
        assert resp.status_code == 404


class TestActiveFilter:
    """Roster hide: `active: false` personas are excluded from /personas but
    NOT from the loader (so they stay resolvable + not orphan-cleaned)."""

    _ACTIVE = {"key": "nephilim_eeva", "display_name": "E.E.V.A.", "active": True}
    _NO_FLAG = {"key": "gwen", "display_name": "Gwen"}  # missing = active
    _HIDDEN = {"key": "nephilim_nyx", "display_name": "Nyx", "active": False}

    def test_hidden_persona_excluded_from_roster(self):
        cards = [self._ACTIVE, self._NO_FLAG, self._HIDDEN]
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=cards), \
             patch("src.coordinator.routes.personas.cleanup_orphaned_sessions"):
            resp = client.get("/personas")
        keys = {p["key"] for p in resp.json()}
        assert keys == {"nephilim_eeva", "gwen"}  # active + missing-flag
        assert "nephilim_nyx" not in keys

    def test_missing_active_flag_defaults_visible(self):
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=[self._NO_FLAG]), \
             patch("src.coordinator.routes.personas.cleanup_orphaned_sessions"):
            resp = client.get("/personas")
        assert [p["key"] for p in resp.json()] == ["gwen"]

    def test_orphan_cleanup_sees_unfiltered_keys(self):
        # The change-detection set must be computed from ALL cards (incl.
        # hidden), so hiding never marks a persona orphaned. Assert cleanup,
        # if triggered, was not fed a shrunk set: we verify by confirming the
        # module global _last_persona_keys includes the hidden key.
        import src.coordinator.routes.personas as pr
        pr._last_persona_keys = set()  # force a change so cleanup path runs
        cards = [self._ACTIVE, self._HIDDEN]
        with patch("src.coordinator.routes.personas._load_all_cards_cached", return_value=cards), \
             patch("src.coordinator.routes.personas.cleanup_orphaned_sessions") as mock_cleanup:
            client.get("/personas")
        # current_keys (from unfiltered cards) drives change-detection:
        assert "nephilim_nyx" in pr._last_persona_keys
        mock_cleanup.assert_called_once()


class TestHiddenStillLoadableByKey:
    """Hiding must NOT break by-key resolution (evals, direct chat, toolkit)."""

    def test_real_hidden_persona_resolvable(self):
        # gwen_dev is `active: false`: hidden from the roster, still loadable by key.
        from src.coordinator.persona_loader import get_persona_card
        card = get_persona_card("gwen_dev", strict=True)
        assert card is not None and card.get("key") == "gwen_dev"
        assert card.get("active") is False

    def test_real_active_personas_visible_in_roster(self):
        # EEVA + Gwen (real JSONs) appear; the hidden one does not.
        resp = client.get("/personas")
        keys = {p["key"] for p in resp.json()}
        assert "nephilim_eeva" in keys and "gwen" in keys
        assert "gwen_dev" not in keys

    def test_the_deleted_personas_no_longer_resolve(self):
        """Deleted 2026-11 (Plan A). A resolvable key here would mean a card file
        came back; the purge script and the fallback tests both assume it did not."""
        from src.coordinator.persona_loader import get_persona_card
        for key in ("nephilim_nyx", "nephilim_aegis", "Gojo", "nephilim_cipher",
                    "nephilim_aurora", "nephilim_solace"):
            assert get_persona_card(key, strict=True) is None, key

