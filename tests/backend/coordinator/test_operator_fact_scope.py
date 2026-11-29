"""`facts_visible_to` against a live graph: the persona scope of operator facts.

🔴 THE DEFECT. `current_facts` had no persona filter, so every persona's prompt
carried every operator fact, including ones curated for gwen alone, and the
writer's dedup was cross-persona, so a fact gwen held could never be learned by
another persona.

POLICY under test: a persona sees `scope = 'shared'` plus `scope = <its key>`.
It FAILS CLOSED: a fact with no `scope` property is visible to nobody.

Isolation: every node lives under `_scratch_operator_fact_scope`; the conftest
`guarded_write` refuses an `operator_id` without the `_` prefix, and the fixture
deletes the scratch operator and its facts afterwards.

⚠️ Graph tests SKIP in a normal run. Run with ./scripts/checks/graph_tests.sh.
"""
from __future__ import annotations

import os

import pytest

from src.coordinator.repositories.operator_fact_repository import (
    OperatorFactRepository,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("NEO4J_BASE_URL"),
    reason="needs NEO4J_BASE_URL — run via scripts/checks/graph_tests.sh",
)

_OP = "_scratch_operator_fact_scope"


@pytest.fixture()
def repo():
    from src.coordinator.graph_driver import build_driver, write

    drv = build_driver(os.environ["NEO4J_BASE_URL"],
                       os.getenv("NEO4J_USER", "neo4j"),
                       os.environ["NEO4J_PASSWORD"])
    r = OperatorFactRepository(drv, os.getenv("NEO4J_DATABASE", "neo4j"))
    r.ensure_schema()
    cleanup = ("MATCH (o:Operator {operator_id: $operator_id}) "
               "OPTIONAL MATCH (o)<-[:ABOUT]-(f:Fact) DETACH DELETE f, o")
    write(drv, cleanup, r._database, operator_id=_OP)
    yield r
    write(drv, cleanup, r._database, operator_id=_OP)
    drv.close()


def _texts(rows):
    return sorted(r["text"] for r in rows)


def _add(repo, text, scope, learned_by=None):
    return repo.add_fact(_OP, text, asserted_by="user", scope=scope,
                         learned_by=learned_by)


class TestVisibility:
    def test_shared_and_own_are_visible(self, repo):
        _add(repo, "shared fact", "shared")
        _add(repo, "gwen private", "gwen", learned_by="gwen")
        assert _texts(repo.facts_visible_to(_OP, "gwen")) == [
            "gwen private", "shared fact"]

    def test_another_personas_private_fact_is_invisible(self, repo):
        _add(repo, "shared fact", "shared")
        _add(repo, "gwen private", "gwen", learned_by="gwen")
        assert _texts(repo.facts_visible_to(_OP, "nephilim_eeva")) == ["shared fact"]

    def test_a_persona_with_no_facts_of_its_own_sees_only_shared(self, repo):
        """gwen_dev sees only the shared facts. INTENDED: it is a test persona."""
        _add(repo, "shared fact", "shared")
        _add(repo, "gwen private", "gwen", learned_by="gwen")
        assert _texts(repo.facts_visible_to(_OP, "gwen_dev")) == ["shared fact"]

    def test_an_unlabelled_fact_fails_closed(self, repo):
        """A fact written WITHOUT a `scope` property at all (old code running
        between a backfill and a deploy). `NULL = 'shared'` is NULL, which WHERE
        treats as false, so it is excluded for every persona. Written with raw
        Cypher because `add_fact` no longer can."""
        from src.coordinator.graph_driver import write

        write(repo._driver, """
            MERGE (o:Operator {operator_id: $operator_id})
            CREATE (f:Fact {fact_id: $fact_id, operator_id: $operator_id,
                            text: 'unlabelled', origin: 'learned',
                            asserted_by: 'user', valid_from: '2026-01-01'})
            CREATE (f)-[:ABOUT]->(o)
            """, repo._database, operator_id=_OP, fact_id="_scratch_unlabelled")
        _add(repo, "shared fact", "shared")
        for who in ("gwen", "nephilim_eeva", "gwen_dev"):
            assert _texts(repo.facts_visible_to(_OP, who)) == ["shared fact"], who
        # ...while the unscoped operator-tooling read still sees it.
        assert "unlabelled" in _texts(repo.current_facts(_OP))

    def test_an_empty_persona_key_sees_nothing(self, repo):
        _add(repo, "shared fact", "shared")
        assert repo.facts_visible_to(_OP, "") == []

    def test_a_retired_fact_is_not_visible(self, repo):
        fid = _add(repo, "old shared", "shared")
        repo.invalidate_fact(fid)
        assert repo.facts_visible_to(_OP, "gwen") == []

    def test_provenance_is_stored(self, repo):
        _add(repo, "gwen private", "gwen", learned_by="gwen")
        _add(repo, "curated", "shared")
        rows = {r["text"]: r for r in repo.facts_visible_to(_OP, "gwen")}
        assert (rows["gwen private"]["learned_by"], rows["gwen private"]["scope"]) \
            == ("gwen", "gwen")
        assert (rows["curated"]["learned_by"], rows["curated"]["scope"]) \
            == (None, "shared")


class TestCrossPersonaDedup:
    def test_eeva_can_learn_a_fact_gwen_privately_holds(self, repo):
        """Dedup runs against what the LEARNER can see. Against all facts, a
        fact gwen holds could never be learned by eeva."""
        from src.coordinator.services.operator_fact_writer import _norm

        _add(repo, "Ben climbs", "gwen", learned_by="gwen")
        seen_by_eeva = {_norm(r["text"])
                        for r in repo.facts_visible_to(_OP, "nephilim_eeva")}
        assert _norm("Ben climbs") not in seen_by_eeva
        seen_by_gwen = {_norm(r["text"]) for r in repo.facts_visible_to(_OP, "gwen")}
        assert _norm("Ben climbs") in seen_by_gwen
        _add(repo, "Ben climbs", "nephilim_eeva", learned_by="nephilim_eeva")
        assert _texts(repo.facts_visible_to(_OP, "nephilim_eeva")) == ["Ben climbs"]
