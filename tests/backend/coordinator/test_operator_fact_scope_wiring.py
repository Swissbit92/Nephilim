"""Persona-scoped operator facts: the parts that need no graph.

The graph half (visibility, fail-closed NULL scope, cross-persona dedup) is in
`test_operator_fact_scope.py` and runs via `scripts/checks/graph_tests.sh`.

🔴 THE DEFECT. `_operator_facts` read every current fact for every persona, and
fell back to the persona-blind SQLite list on an empty read or an outage, so
facts curated for gwen reached every other persona. With the flag ON the SQLite
list must NEVER be served: these tests make `get_recall_facts` explode if it is.

The old behaviour (empty graph -> SQLite; outage -> SQLite) had no unit test of
its own; it was pinned only by comments. The tests below invert that contract.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from coordinator.repositories import operator_fact_repository as ofr
from coordinator.services import chat_session_service as css


class _Profile:
    def __init__(self):
        self.calls = 0

    def get_recall_facts(self):
        self.calls += 1
        return ["PERSONA-BLIND SQLITE FACT"]


def _state(persona="gwen", user_id="op"):
    return SimpleNamespace(persona_key=persona, user_id=user_id,
                           user_profile=_Profile())


def _mem(flag=True):
    return SimpleNamespace(facts_from_graph=flag)


@pytest.fixture()
def graph(monkeypatch):
    """A fake graph. `rows`/`raises`/`driver` are mutable per test."""
    from coordinator import config, startup

    box = SimpleNamespace(rows=[], raises=None, driver=object(), asked=[],
                          enabled=True)

    class _Repo:
        def __init__(self, driver, database="neo4j"):
            pass

        def facts_visible_to(self, operator_id, persona_key, limit=256):
            box.asked.append((operator_id, persona_key))
            if box.raises:
                raise box.raises
            return list(box.rows)

    monkeypatch.setattr(ofr, "OperatorFactRepository", _Repo)
    monkeypatch.setattr(startup, "get_neo4j_driver", lambda: box.driver)
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(
        graph=SimpleNamespace(enabled=box.enabled, database="neo4j")))
    return box


class TestOperatorFactsFlagOn:
    def test_a_scoped_read_returns_the_texts(self, graph):
        graph.rows = [{"text": "a"}, {"text": "  "}, {"text": "b"}]
        st = _state()
        assert css._operator_facts(st, _mem()) == ["a", "b"]
        assert st.user_profile.calls == 0

    def test_an_empty_scoped_read_is_an_answer_not_a_fallback(self, graph, caplog):
        st = _state()
        with caplog.at_level(logging.INFO):
            assert css._operator_facts(st, _mem()) == []
        assert st.user_profile.calls == 0, "fell through to the persona-blind list"

    def test_a_graph_exception_serves_nothing_and_logs_error(self, graph, caplog):
        graph.raises = RuntimeError("neo4j down")
        st = _state()
        with caplog.at_level(logging.ERROR):
            assert css._operator_facts(st, _mem()) == []
        assert st.user_profile.calls == 0
        assert any(r.levelno == logging.ERROR for r in caplog.records)

    def test_no_driver_serves_nothing(self, graph):
        graph.driver = None
        st = _state()
        assert css._operator_facts(st, _mem()) == []
        assert st.user_profile.calls == 0

    def test_graph_disabled_serves_nothing(self, graph):
        graph.enabled = False
        st = _state()
        assert css._operator_facts(st, _mem()) == []
        assert st.user_profile.calls == 0

    @pytest.mark.parametrize("uid", ["", None])
    def test_no_user_id_serves_nothing(self, graph, uid):
        st = _state(user_id=uid)
        assert css._operator_facts(st, _mem()) == []
        assert st.user_profile.calls == 0
        assert graph.asked == []

    def test_an_alias_selector_is_canonicalised_before_the_read(self, graph):
        css._operator_facts(_state(persona="E.E.V.A. — The Primarch"), _mem())
        assert graph.asked == [("op", "nephilim_eeva")]

    @pytest.mark.parametrize("sel", ["", None, "no_such_persona"])
    def test_an_unresolvable_persona_fails_closed(self, graph, sel):
        st = _state(persona=sel)
        assert css._operator_facts(st, _mem()) == []
        assert graph.asked == [], "an unresolved persona must not be queried"
        assert st.user_profile.calls == 0


class TestOperatorFactsFlagOff:
    def test_flag_off_is_the_sqlite_path_exactly_as_before(self, graph):
        st = _state()
        assert css._operator_facts(st, _mem(False)) == ["PERSONA-BLIND SQLITE FACT"]
        assert graph.asked == [], "flag off must not touch the graph"


class TestAddFactScopeIsRequiredAndValidated:
    @pytest.fixture(autouse=True)
    def _no_graph(self, monkeypatch):
        self.writes = []
        monkeypatch.setattr(ofr, "write", lambda *a, **k: self.writes.append(k))
        self.repo = ofr.OperatorFactRepository(object())

    def test_scope_is_a_required_keyword(self):
        with pytest.raises(TypeError):
            self.repo.add_fact("op", "x", asserted_by="user")

    @pytest.mark.parametrize("bad", ["", " ", "has space", "1abc", "a/b", None, 3])
    def test_a_malformed_scope_is_refused(self, bad):
        with pytest.raises(ValueError, match="scope"):
            self.repo.add_fact("op", "x", asserted_by="user", scope=bad)
        assert self.writes == []

    def test_a_malformed_learned_by_is_refused(self):
        with pytest.raises(ValueError, match="learned_by"):
            self.repo.add_fact("op", "x", asserted_by="user", scope="gwen",
                               learned_by="not valid!")

    @pytest.mark.parametrize("ok", ["shared", "gwen", "Gojo", "nephilim_eeva",
                                    "gwen_dev"])
    def test_live_key_shapes_are_accepted(self, ok):
        assert self.repo.add_fact("op", "x", asserted_by="user", scope=ok,
                                  learned_by=None if ok == "shared" else ok)
        assert self.writes[-1]["scope"] == ok


class TestBackfillPlan:
    def _plan(self, facts, sessions, labels):
        import importlib.util
        import pathlib

        p = pathlib.Path(__file__).resolve().parents[3] / "scripts/utils/label_fact_scope.py"
        spec = importlib.util.spec_from_file_location("label_fact_scope", p)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        from coordinator.persona_loader import canonical_persona_key
        return m.plan_labels(facts, sessions, labels, canonical_persona_key)

    def test_session_resolves_automatically_with_canonical_key(self):
        todo, left = self._plan(
            [{"fact_id": "f1", "scope": None, "source_session_id": "s1"}],
            {"s1": "E.E.V.A. — The Primarch"}, {})
        assert todo == {"f1": {"learned_by": "nephilim_eeva",
                               "scope": "nephilim_eeva"}}
        assert left == []

    def test_labels_cover_what_sessions_cannot_and_the_rest_is_left(self):
        todo, left = self._plan(
            [{"fact_id": "f1", "scope": None, "source_session_id": None},
             {"fact_id": "f2", "scope": None, "source_session_id": "orphan"},
             {"fact_id": "f3", "scope": None, "source_session_id": None}],
            {}, {"f1": {"learned_by": None, "scope": "shared"}})
        assert todo == {"f1": {"learned_by": None, "scope": "shared"}}
        assert left == ["f2", "f3"]

    def test_a_labelled_fact_is_never_touched(self):
        todo, left = self._plan(
            [{"fact_id": "f1", "scope": "gwen", "source_session_id": "s1"}],
            {"s1": "nephilim_eeva"}, {"f1": {"learned_by": None, "scope": "shared"}})
        assert todo == {} and left == []
